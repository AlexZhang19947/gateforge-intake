"""SQLite state store for gateforge-intake."""

from __future__ import annotations

import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PHASES = ("triaged", "needs_info", "approved_triggered", "skipped")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_issues (
    repo_key TEXT NOT NULL,
    issue_number INTEGER NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('triaged', 'needs_info', 'approved_triggered', 'skipped')),
    approved_by TEXT,
    gateforge_run_id TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (repo_key, issue_number)
);

CREATE TABLE IF NOT EXISTS poll_watermarks (
    repo_key TEXT PRIMARY KEY,
    last_since_iso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS poll_locks (
    lock_key TEXT PRIMARY KEY,
    owner_token TEXT NOT NULL,
    acquired_monotonic REAL NOT NULL,
    ttl_seconds REAL NOT NULL,
    expires_monotonic REAL NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class IntakeStore:
    """SQLite-backed state for processed issues, watermarks, and poll locks.

    Callers should always close the store explicitly, typically with
    ``contextlib.closing(IntakeStore(state_root))``.
    """

    def __init__(self, state_root: Path | str, *, db_name: str = "state.db") -> None:
        self.state_root = Path(state_root)
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_root / db_name
        # isolation_level=None lets us manage explicit BEGIN IMMEDIATE transactions.
        self._conn = sqlite3.connect(
            str(self.db_path), timeout=5.0, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(_SCHEMA)
        self._lock_tokens: dict[str, str] = {}
        self._closed = False

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._conn.close()

    def __enter__(self) -> "IntakeStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # -- processed_issues -------------------------------------------------
    def get_processed_issue(self, repo_key: str, issue_number: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT repo_key, issue_number, phase, approved_by, gateforge_run_id, updated_at "
            "FROM processed_issues WHERE repo_key = ? AND issue_number = ?",
            (repo_key, int(issue_number)),
        ).fetchone()
        return dict(row) if row is not None else None

    def upsert_processed_issue(
        self,
        repo_key: str,
        issue_number: int,
        phase: str,
        *,
        approved_by: str | None = None,
        gateforge_run_id: str | None = None,
        updated_at: str | None = None,
    ) -> None:
        if phase not in PHASES:
            raise ValueError(f"invalid phase: {phase!r}")
        timestamp = updated_at or utc_now_iso()
        self._conn.execute(
            "INSERT INTO processed_issues "
            "(repo_key, issue_number, phase, approved_by, gateforge_run_id, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(repo_key, issue_number) DO UPDATE SET "
            "phase = excluded.phase, "
            "approved_by = excluded.approved_by, "
            "gateforge_run_id = excluded.gateforge_run_id, "
            "updated_at = excluded.updated_at",
            (
                repo_key,
                int(issue_number),
                phase,
                approved_by,
                gateforge_run_id,
                timestamp,
            ),
        )

    # -- poll_watermarks --------------------------------------------------
    def get_watermark(self, repo_key: str) -> str | None:
        row = self._conn.execute(
            "SELECT last_since_iso FROM poll_watermarks WHERE repo_key = ?",
            (repo_key,),
        ).fetchone()
        return str(row["last_since_iso"]) if row is not None else None

    def set_watermark(self, repo_key: str, last_since_iso: str) -> None:
        self._conn.execute(
            "INSERT INTO poll_watermarks (repo_key, last_since_iso) VALUES (?, ?) "
            "ON CONFLICT(repo_key) DO UPDATE SET last_since_iso = excluded.last_since_iso",
            (repo_key, last_since_iso),
        )

    # -- poll_locks -------------------------------------------------------
    def acquire_poll_lock(
        self,
        lock_key: str,
        ttl_seconds: float,
        *,
        now: float | None = None,
    ) -> bool:
        """Acquire a non-reentrant single-instance lock with a monotonic TTL.

        Returns False if an unexpired lock already exists (including one held by
        this same connection). Expired locks are reclaimed atomically.
        """
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        current = time.monotonic() if now is None else now
        token = secrets.token_hex(16)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return False
        try:
            row = self._conn.execute(
                "SELECT expires_monotonic FROM poll_locks WHERE lock_key = ?",
                (lock_key,),
            ).fetchone()
            if row is not None and float(row["expires_monotonic"]) > current:
                self._conn.execute("ROLLBACK")
                return False
            self._conn.execute(
                "INSERT INTO poll_locks "
                "(lock_key, owner_token, acquired_monotonic, ttl_seconds, expires_monotonic) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(lock_key) DO UPDATE SET "
                "owner_token = excluded.owner_token, "
                "acquired_monotonic = excluded.acquired_monotonic, "
                "ttl_seconds = excluded.ttl_seconds, "
                "expires_monotonic = excluded.expires_monotonic",
                (lock_key, token, current, float(ttl_seconds), current + float(ttl_seconds)),
            )
            self._conn.execute("COMMIT")
        except Exception:
            try:
                self._conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        self._lock_tokens[lock_key] = token
        return True

    def release_poll_lock(self, lock_key: str) -> None:
        token = self._lock_tokens.pop(lock_key, None)
        try:
            if token is None:
                self._conn.execute(
                    "DELETE FROM poll_locks WHERE lock_key = ?", (lock_key,)
                )
            else:
                self._conn.execute(
                    "DELETE FROM poll_locks WHERE lock_key = ? AND owner_token = ?",
                    (lock_key, token),
                )
        except sqlite3.Error:
            # Closing/expired store should not mask the original poll result.
            pass

    def get_poll_lock(self, lock_key: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM poll_locks WHERE lock_key = ?", (lock_key,)
        ).fetchone()
        return dict(row) if row is not None else None
