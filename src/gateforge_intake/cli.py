"""Stdlib argparse CLI for gateforge-intake."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .config import ConfigError, load_project_config
from .engine import poll_project
from .store import IntakeStore

logger = logging.getLogger("gateforge_intake")


def default_state_root() -> Path:
    override = os.environ.get("GATEFORGE_INTAKE_STATE_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "state" / "gateforge-intake"


def _gh_auth_token() -> str:
    """Best-effort fallback to ``gh auth token`` when no env token is set."""
    try:
        completed = subprocess.run(
            ["gh", "auth", "token"],
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


class GitHubRESTClient:
    """Minimal stdlib GitHub REST client used by the default poll command."""

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not self.token:
            self.token = _gh_auth_token()
        self.api_base = (
            api_base or os.environ.get("GITHUB_API_URL") or "https://api.github.com"
        ).rstrip("/")
        self.timeout = timeout

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self.api_base}{path}"
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"gateforge-intake/{__version__}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else None

    def list_open_issues(
        self, *, owner: str, repo: str, limit: int = 3
    ) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {"state": "open", "per_page": max(int(limit), 1), "sort": "created", "direction": "desc"}
        )
        issues = self._request("GET", f"/repos/{owner}/{repo}/issues?{query}")
        return list(issues or [])

    def post_comment(
        self, *, owner: str, repo: str, issue_number: int, body: str
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/repos/{owner}/{repo}/issues/{int(issue_number)}/comments",
            {"body": body},
        )

    def list_issue_events(
        self, *, owner: str, repo: str, issue_number: int
    ) -> list[dict[str, Any]]:
        result = self._request(
            "GET",
            f"/repos/{owner}/{repo}/issues/{int(issue_number)}/events?per_page=100",
        )
        return list(result or [])

    def list_issue_timeline(
        self, *, owner: str, repo: str, issue_number: int
    ) -> list[dict[str, Any]]:
        result = self._request(
            "GET",
            f"/repos/{owner}/{repo}/issues/{int(issue_number)}/timeline?per_page=100",
        )
        return list(result or [])

    def list_issue_comments(
        self, *, owner: str, repo: str, issue_number: int
    ) -> list[dict[str, Any]]:
        result = self._request(
            "GET",
            f"/repos/{owner}/{repo}/issues/{int(issue_number)}/comments?per_page=100",
        )
        return list(result or [])


def _default_scout_fn(
    prompt: str,
    *,
    timeout_seconds: Any = 120,
    command: Any = None,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Read-only triage backend.

    If a scout command is configured via the project config (``command``) or
    ``GATEFORGE_INTAKE_SCOUT_CMD``, run it with the wrapped untrusted prompt on
    stdin and parse a JSON summary from stdout. Otherwise return a conservative
    no-model summary so triage comments remain safe.
    """
    configured: Any = command
    if not configured:
        configured = os.environ.get("GATEFORGE_INTAKE_SCOUT_CMD", "").strip()
    if not configured:
        return {
            "summary": (
                "Automated read-only triage is not configured for this environment. "
                "Maintainer review is required."
            ),
            "security_issue": False,
        }
    if isinstance(configured, str):
        argv = shlex.split(configured)
    elif isinstance(configured, (list, tuple)):
        argv = [str(part) for part in configured]
    else:
        argv = shlex.split(str(configured))
    try:
        timeout = float(timeout_seconds)
    except (TypeError, ValueError):
        timeout = 120.0
    run_cwd: str | None = None
    if cwd:
        run_cwd = os.path.expanduser(str(cwd))
    completed = subprocess.run(
        argv,
        input=prompt,
        text=True,
        capture_output=True,
        timeout=timeout,
        cwd=run_cwd,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"scout command failed with exit code {completed.returncode}: "
            f"{completed.stderr.strip()}"
        )
    output = completed.stdout.strip()
    if not output:
        return {"summary": "Scout returned no output.", "security_issue": False}
    try:
        parsed = json.loads(output)
    except json.JSONDecodeError:
        return {"summary": output, "security_issue": False}
    if isinstance(parsed, dict):
        return parsed
    return {"summary": str(parsed), "security_issue": False}


def _make_scout_fn(config: dict[str, Any]) -> Callable[..., dict[str, Any]]:
    configured_cmd = config.get("scout_cmd") or ""
    configured_cwd = config.get("scout_cwd") or None

    def scout_fn(prompt: str, *, timeout_seconds: Any = 120) -> dict[str, Any]:
        return _default_scout_fn(
            prompt,
            timeout_seconds=timeout_seconds,
            command=configured_cmd,
            cwd=configured_cwd,
        )

    return scout_fn


def _default_trigger_fn(
    *,
    project: str,
    repo: str,
    goal: str,
    issue_number: int,
    approved_by: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Wrap ``gateforge run`` for maintainer-approved delivery triggers."""
    binary = os.environ.get("GATEFORGE_BIN", "gateforge")
    command = [
        binary,
        "run",
        "--project",
        project,
        "--repo",
        repo,
        "--goal",
        goal,
        "--dry-run" if dry_run else "--execute",
    ]
    completed = subprocess.run(
        command, text=True, capture_output=True, check=False
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"gateforge run failed with exit code {completed.returncode}: "
            f"{completed.stderr.strip()}"
        )
    output = completed.stdout.strip()
    run_id = None
    if output:
        try:
            parsed = json.loads(output)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            run_id = parsed.get("run_id") or parsed.get("id")
    return {"run_id": run_id, "stdout": output}


def _make_notify_fn(config: dict) -> Callable[..., Any] | None:
    notifications = config.get("notifications") or {}
    channel = str(notifications.get("slack_notify_channel") or "").strip()
    if not channel:
        return None
    token = os.environ.get("SLACK_BOT_TOKEN", "").strip()

    def notify(**payload: Any) -> None:
        message = str(payload.get("message") or "")
        if not message:
            return
        if not token:
            logger.info("notification (no SLACK_BOT_TOKEN): %s", message)
            return
        body = json.dumps({"channel": channel, "text": message}).encode("utf-8")
        request = urllib.request.Request(
            "https://slack.com/api/chat.postMessage",
            data=body,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                response.read()
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("notification_failed: %s", exc)

    return notify


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gateforge-intake",
        description=(
            "Read-only GitHub issue triage and maintainer-authorized "
            "GateForge delivery triggers."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"gateforge-intake {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    doctor = subparsers.add_parser(
        "doctor", help="Validate a project configuration and local state setup."
    )
    doctor.add_argument("--project", required=True, help="Project config name.")
    doctor.add_argument("--config-dir", default=None, help=argparse.SUPPRESS)
    doctor.add_argument("--state-root", default=None, help=argparse.SUPPRESS)

    poll = subparsers.add_parser(
        "poll", help="Run one intake poll for a project."
    )
    poll.add_argument("--project", required=True, help="Project config name.")
    poll.add_argument(
        "--dry-run",
        action="store_true",
        help="Pass dry_run=True to the delivery trigger without executing it.",
    )
    poll.add_argument("--config-dir", default=None, help=argparse.SUPPRESS)
    poll.add_argument("--state-root", default=None, help=argparse.SUPPRESS)
    return parser


def _doctor(args: argparse.Namespace) -> int:
    try:
        config = load_project_config(
            args.project,
            config_dir=Path(args.config_dir) if args.config_dir else None,
        )
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    state_root = (
        Path(args.state_root).expanduser() if args.state_root else default_state_root()
    )
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        store = IntakeStore(state_root)
        with closing(store):
            db_path = str(store.db_path)
    except Exception as exc:
        print(f"state error: {exc}", file=sys.stderr)
        return 2

    github_source = config["sources"]["github_issues"]
    if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
        github_auth_source = "env"
    elif _gh_auth_token().strip():
        github_auth_source = "gh_cli"
    else:
        github_auth_source = "none"
    report = {
        "ok": True,
        "project": args.project,
        "project_id": config["project_id"],
        "schema_version": config["schema_version"],
        "github_source": f"{github_source['owner']}/{github_source['repo']}",
        "github_enabled": github_source["enabled"],
        "approval_label": config["approval_label"],
        "trusted_maintainers": config["trusted_maintainers"],
        "state_db": db_path,
        "github_token_present": github_auth_source != "none",
        "github_auth_source": github_auth_source,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _poll(args: argparse.Namespace) -> int:
    try:
        config = load_project_config(
            args.project,
            config_dir=Path(args.config_dir) if args.config_dir else None,
        )
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    state_root = (
        Path(args.state_root).expanduser() if args.state_root else default_state_root()
    )
    result = poll_project(
        config=config,
        state_root=state_root,
        github_client=GitHubRESTClient(),
        scout_fn=_make_scout_fn(config),
        trigger_fn=_default_trigger_fn,
        notify_fn=_make_notify_fn(config),
        dry_run=bool(args.dry_run),
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "poll":
        return _poll(args)
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
