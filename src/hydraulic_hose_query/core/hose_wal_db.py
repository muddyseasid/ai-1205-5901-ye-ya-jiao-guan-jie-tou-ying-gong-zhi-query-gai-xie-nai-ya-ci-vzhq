"""SQLite WAL persistence with BEGIN IMMEDIATE optimistic locking and atomic JSON snapshots."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


class RevisionConflictError(RuntimeError):
    """Raised when an optimistic-lock dictionary deploy or rollback sees a stale revision."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_canonical_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def atomic_write_json(target_path: str | Path, payload: Any) -> Path:
    """Write JSON atomically via same-directory temp file, fsync, and os.replace."""
    path = Path(target_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return path


class HoseWalDatabase:
    """Thread-safe SQLite WAL database manager for hose dictionary editions and rewrite audits."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def immediate_tx(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            if conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        conn = self.connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hose_dict_state (
                    slot_name TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    active_edition_id TEXT NOT NULL,
                    config_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hose_dict_editions (
                    edition_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    config_hash TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hose_deploy_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    edition_id TEXT NOT NULL,
                    from_revision INTEGER NOT NULL,
                    to_revision INTEGER NOT NULL,
                    config_hash TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hose_rewrite_audit (
                    audit_id TEXT PRIMARY KEY,
                    query_id TEXT NOT NULL,
                    raw_query TEXT NOT NULL,
                    zone_id TEXT NOT NULL,
                    edition_id TEXT NOT NULL,
                    config_hash TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
        finally:
            conn.close()

    def fetch_active_state(self) -> dict[str, Any] | None:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT slot_name, revision, active_edition_id, config_hash, updated_at "
                "FROM hose_dict_state WHERE slot_name = 'primary'"
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def fetch_edition(self, edition_id: str) -> dict[str, Any] | None:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT edition_id, revision, config_hash, operator, payload_json, created_at "
                "FROM hose_dict_editions WHERE edition_id = ?",
                (edition_id,),
            ).fetchone()
            if row is None:
                return None
            record = dict(row)
            record["payload"] = json.loads(record.pop("payload_json"))
            return record
        finally:
            conn.close()

    def seed_initial_edition(
        self,
        edition_id: str,
        payload: dict[str, Any],
        operator: str = "system-seed",
    ) -> dict[str, Any]:
        config_hash = compute_canonical_hash(payload)
        now = utc_now_iso()
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self.immediate_tx() as conn:
            existing = conn.execute(
                "SELECT revision, active_edition_id, config_hash FROM hose_dict_state WHERE slot_name = 'primary'"
            ).fetchone()
            if existing is not None:
                return dict(existing)
            conn.execute(
                "INSERT INTO hose_dict_editions "
                "(edition_id, revision, config_hash, operator, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (edition_id, 1, config_hash, operator, serialized, now),
            )
            conn.execute(
                "INSERT INTO hose_dict_state "
                "(slot_name, revision, active_edition_id, config_hash, updated_at) "
                "VALUES ('primary', 1, ?, ?, ?)",
                (edition_id, config_hash, now),
            )
            conn.execute(
                "INSERT INTO hose_deploy_events "
                "(action, edition_id, from_revision, to_revision, config_hash, operator, reason, created_at) "
                "VALUES ('SEED', ?, 0, 1, ?, ?, 'initial dictionary seed', ?)",
                (edition_id, config_hash, operator, now),
            )
            return {
                "revision": 1,
                "active_edition_id": edition_id,
                "config_hash": config_hash,
                "updated_at": now,
            }

    def commit_edition_cas(
        self,
        expected_revision: int,
        edition_id: str,
        payload: dict[str, Any],
        operator: str,
        action: str = "DEPLOY",
        reason: str = "dictionary edition update",
    ) -> dict[str, Any]:
        config_hash = compute_canonical_hash(payload)
        now = utc_now_iso()
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        next_revision = expected_revision + 1
        with self.immediate_tx() as conn:
            cursor = conn.execute(
                "UPDATE hose_dict_state "
                "SET revision = ?, active_edition_id = ?, config_hash = ?, updated_at = ? "
                "WHERE slot_name = 'primary' AND revision = ?",
                (next_revision, edition_id, config_hash, now, expected_revision),
            )
            if cursor.rowcount != 1:
                current = conn.execute(
                    "SELECT revision, active_edition_id FROM hose_dict_state WHERE slot_name = 'primary'"
                ).fetchone()
                actual_rev = current["revision"] if current else None
                raise RevisionConflictError(
                    f"Optimistic lock mismatch: expected revision {expected_revision}, actual revision {actual_rev}"
                )
            conn.execute(
                "INSERT OR REPLACE INTO hose_dict_editions "
                "(edition_id, revision, config_hash, operator, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (edition_id, next_revision, config_hash, operator, serialized, now),
            )
            conn.execute(
                "INSERT INTO hose_deploy_events "
                "(action, edition_id, from_revision, to_revision, config_hash, operator, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (action, edition_id, expected_revision, next_revision, config_hash, operator, reason, now),
            )
        return {
            "revision": next_revision,
            "active_edition_id": edition_id,
            "config_hash": config_hash,
            "updated_at": now,
        }

    def insert_audit_record(
        self,
        audit_id: str,
        query_id: str,
        raw_query: str,
        zone_id: str,
        edition_id: str,
        config_hash: str,
        decision: str,
        payload: dict[str, Any],
    ) -> None:
        now = utc_now_iso()
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self.immediate_tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO hose_rewrite_audit "
                "(audit_id, query_id, raw_query, zone_id, edition_id, config_hash, decision, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (audit_id, query_id, raw_query, zone_id, edition_id, config_hash, decision, serialized, now),
            )

    def fetch_recent_audits(self, limit: int = 20) -> list[dict[str, Any]]:
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT audit_id, query_id, raw_query, zone_id, edition_id, config_hash, decision, payload_json, created_at "
                "FROM hose_rewrite_audit ORDER BY created_at DESC, audit_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["payload"] = json.loads(item.pop("payload_json"))
                result.append(item)
            return result
        finally:
            conn.close()

    def fetch_deploy_history(self, limit: int = 20) -> list[dict[str, Any]]:
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT event_id, action, edition_id, from_revision, to_revision, config_hash, operator, reason, created_at "
                "FROM hose_deploy_events ORDER BY event_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
