"""Project configuration loading and validation for gateforge-intake."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "intake_project.v1"

DEFAULT_APPROVAL_LABEL = "gateforge:approved"
DEFAULT_POLL_INTERVAL_MINUTES = 30
DEFAULT_MAX_ISSUES_PER_POLL = 3
DEFAULT_MIN_BODY_CHARS = 15
DEFAULT_SCOUT_TIMEOUT_SECONDS = 120
DEFAULT_SCOUT_CMD = ""
DEFAULT_SCOUT_CWD = ""
DEFAULT_BOT_LOGIN = "gateforge-intake-bot"
DEFAULT_SKIP_ASSIGNED_ISSUES = True
DEFAULT_IN_PROGRESS_LABELS = ["in-progress", "wip", "claimed", "pipe:修中"]
DEFAULT_EXTERNAL_CLAIM_MARKERS = ["<!-- issue-sync-linkback -->"]


class ConfigError(ValueError):
    """Raised when an intake project configuration is missing or invalid."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_non_empty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty string")
    return value.strip()


def _positive_int(value: Any, field: str) -> int:
    if not _is_int(value) or value <= 0:
        raise ConfigError(f"{field} must be a positive integer")
    return value


def _positive_number(value: Any, field: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError(f"{field} must be a positive number")
    return value


def _bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{field} must be a boolean")
    return value


def _string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{field} must be a list of strings")
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise ConfigError(f"{field}[{index}] must be a string")
        items.append(item)
    return items


def _normalize_scout_cmd(raw: Any) -> str | list[str]:
    if raw is None:
        return DEFAULT_SCOUT_CMD
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        if not raw:
            raise ConfigError("scout_cmd must be a non-empty string or a non-empty list of strings")
        command: list[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, str) or not item.strip():
                raise ConfigError(f"scout_cmd[{index}] must be a non-empty string")
            command.append(item)
        return command
    raise ConfigError("scout_cmd must be a string or a list of strings")


def _normalize_scout_cwd(raw: Any) -> str:
    if raw is None:
        return DEFAULT_SCOUT_CWD
    if not isinstance(raw, str):
        raise ConfigError("scout_cwd must be a string path")
    return raw.strip()


def _normalize_sources(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("sources must be an object")

    github_raw = raw.get("github_issues")
    if github_raw is None:
        github_raw = {}
    if not isinstance(github_raw, dict):
        raise ConfigError("sources.github_issues must be an object")

    slack_raw = raw.get("slack_feedback")
    if slack_raw is None:
        slack_raw = {"enabled": False, "channel_id": ""}
    if not isinstance(slack_raw, dict):
        raise ConfigError("sources.slack_feedback must be an object")

    github_enabled = _bool(github_raw.get("enabled", True), "sources.github_issues.enabled")
    owner = github_raw.get("owner", "")
    repo = github_raw.get("repo", "")
    if not isinstance(owner, str) or not isinstance(repo, str):
        raise ConfigError("sources.github_issues.owner and repo must be strings")
    owner = owner.strip()
    repo = repo.strip()
    if github_enabled and (not owner or not repo):
        raise ConfigError(
            "sources.github_issues.owner and repo are required when github_issues is enabled"
        )

    slack_enabled = _bool(
        slack_raw.get("enabled", False), "sources.slack_feedback.enabled"
    )
    channel_id = slack_raw.get("channel_id", "")
    if not isinstance(channel_id, str):
        raise ConfigError("sources.slack_feedback.channel_id must be a string")

    return {
        "github_issues": {
            "enabled": github_enabled,
            "owner": owner,
            "repo": repo,
        },
        "slack_feedback": {
            "enabled": slack_enabled,
            "channel_id": channel_id.strip(),
        },
    }


def _normalize_notifications(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("notifications must be an object")

    channel = raw.get("slack_notify_channel", "")
    if not isinstance(channel, str):
        raise ConfigError("notifications.slack_notify_channel must be a string")

    return {
        "slack_notify_channel": channel.strip(),
        "notify_on_security_issue": _bool(
            raw.get("notify_on_security_issue", True),
            "notifications.notify_on_security_issue",
        ),
        "notify_on_delivery_ready": _bool(
            raw.get("notify_on_delivery_ready", True),
            "notifications.notify_on_delivery_ready",
        ),
    }


def validate_config(raw: Any, *, project: str | None = None) -> dict[str, Any]:
    """Validate a raw project config and return a normalized copy with defaults."""
    if not isinstance(raw, dict):
        raise ConfigError("project configuration must be a JSON object")

    schema_version = raw.get("schema_version")
    if schema_version != SCHEMA_VERSION:
        raise ConfigError(
            f"schema_version must be {SCHEMA_VERSION!r}, got {schema_version!r}"
        )

    maintainers_raw = raw.get("trusted_maintainers")
    if not isinstance(maintainers_raw, list) or not maintainers_raw:
        raise ConfigError("trusted_maintainers must be a non-empty list")
    maintainers: list[str] = []
    for index, login in enumerate(maintainers_raw):
        if not isinstance(login, str) or not login.strip():
            raise ConfigError(
                f"trusted_maintainers[{index}] must be a non-empty string"
            )
        maintainers.append(login.strip())

    approval_label = raw.get("approval_label", DEFAULT_APPROVAL_LABEL)
    approval_label = _require_non_empty_string(approval_label, "approval_label")

    poll_interval = _positive_int(
        raw.get("poll_interval_minutes", DEFAULT_POLL_INTERVAL_MINUTES),
        "poll_interval_minutes",
    )
    max_issues = _positive_int(
        raw.get("max_issues_per_poll", DEFAULT_MAX_ISSUES_PER_POLL),
        "max_issues_per_poll",
    )
    min_body_chars = raw.get("min_body_chars", DEFAULT_MIN_BODY_CHARS)
    if not _is_int(min_body_chars) or min_body_chars < 0:
        raise ConfigError("min_body_chars must be a non-negative integer")
    scout_timeout = _positive_number(
        raw.get("scout_timeout_seconds", DEFAULT_SCOUT_TIMEOUT_SECONDS),
        "scout_timeout_seconds",
    )
    scout_cmd = _normalize_scout_cmd(raw.get("scout_cmd", DEFAULT_SCOUT_CMD))
    scout_cwd = _normalize_scout_cwd(raw.get("scout_cwd", DEFAULT_SCOUT_CWD))

    project_id = raw.get("project_id", project or "")
    project_id = _require_non_empty_string(project_id, "project_id")
    gateforge_project = _require_non_empty_string(
        raw.get("gateforge_project", project_id), "gateforge_project"
    )
    gateforge_repo = _require_non_empty_string(
        raw.get("gateforge_repo", "main"), "gateforge_repo"
    )
    bot_login = _require_non_empty_string(
        raw.get("bot_login", DEFAULT_BOT_LOGIN), "bot_login"
    )

    skip_assigned_issues = _bool(
        raw.get("skip_assigned_issues", DEFAULT_SKIP_ASSIGNED_ISSUES),
        "skip_assigned_issues",
    )
    in_progress_labels = _string_list(
        raw.get("in_progress_labels", DEFAULT_IN_PROGRESS_LABELS),
        "in_progress_labels",
    )
    external_claim_markers = _string_list(
        raw.get("external_claim_markers", DEFAULT_EXTERNAL_CLAIM_MARKERS),
        "external_claim_markers",
    )

    normalized: dict[str, Any] = copy.deepcopy(raw)
    normalized.update(
        {
            "schema_version": SCHEMA_VERSION,
            "project_id": project_id,
            "gateforge_project": gateforge_project,
            "gateforge_repo": gateforge_repo,
            "bot_login": bot_login,
            "trusted_maintainers": maintainers,
            "approval_label": approval_label,
            "poll_interval_minutes": poll_interval,
            "max_issues_per_poll": max_issues,
            "min_body_chars": min_body_chars,
            "scout_timeout_seconds": scout_timeout,
            "scout_cmd": scout_cmd,
            "scout_cwd": scout_cwd,
            "skip_assigned_issues": skip_assigned_issues,
            "in_progress_labels": in_progress_labels,
            "external_claim_markers": external_claim_markers,
            "sources": _normalize_sources(raw.get("sources")),
            "notifications": _normalize_notifications(raw.get("notifications")),
        }
    )
    return normalized


def default_projects_dir() -> Path:
    return Path.home() / ".config" / "gateforge-intake" / "projects"


def project_config_path(project: str, *, config_dir: Path | None = None) -> Path:
    if not isinstance(project, str) or not project.strip():
        raise ConfigError("project name must be a non-empty string")
    name = project.strip()
    if "/" in name or "\\" in name or name in {".", ".."}:
        raise ConfigError("project name must not contain path separators")
    base = Path(config_dir).expanduser() if config_dir is not None else default_projects_dir()
    return base / f"{name}.json"


def load_project_config(project: str, *, config_dir: Path | None = None) -> dict[str, Any]:
    """Load and validate ``~/.config/gateforge-intake/projects/<project>.json``."""
    path = project_config_path(project, config_dir=config_dir)
    if not path.is_file():
        raise ConfigError(f"project config not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"unable to read {path}: {exc}") from exc
    return validate_config(raw, project=project)


# Convenience aliases used by callers/tests.
load_config = load_project_config
validate_project_config = validate_config
