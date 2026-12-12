"""UX-01 장기 기억 및 사실 관리 & UX-18 출처 기반 판단 및 정보 검증."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class MemoryRecord:
    fact_key: str
    value: str
    source: str
    status: str  # "fact" | "unverified" | "superseded"
    data_origin: str  # "real" | "simulation"
    recorded_at: str
    version: int


class MemoryStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL,
                fact_key TEXT NOT NULL,
                value TEXT NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('fact', 'unverified', 'superseded')),
                data_origin TEXT NOT NULL CHECK(data_origin IN ('real', 'simulation')),
                recorded_at TEXT NOT NULL,
                version INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL,
                fact_key TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT NOT NULL,
                source TEXT NOT NULL,
                reason TEXT NOT NULL,
                changed_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def upsert(
        self,
        *,
        scope: str,
        fact_key: str,
        value: str,
        source: str,
        verified: bool,
        data_origin: str = "real",
        reason: str = "upsert",
        recorded_at: str | None = None,
    ) -> MemoryRecord:
        if not source.strip():
            raise ValueError("UX-18: source is required for important facts")
        if data_origin not in ("real", "simulation"):
            raise ValueError("data_origin must be 'real' or 'simulation'")
        ts = recorded_at or utc_now_iso()
        status = "fact" if verified else "unverified"
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            next_ver = self.conn.execute(
                """
                SELECT COALESCE(MAX(version), 0) + 1 FROM memories
                WHERE scope = ? AND fact_key = ?
                """,
                (scope, fact_key),
            ).fetchone()[0]
            # A verified write replaces the current fact even if a candidate is newer.
            prev = self.conn.execute(
                """
                SELECT value FROM memories
                WHERE scope = ? AND fact_key = ? AND status != 'superseded'
                ORDER BY (? AND status = 'fact') DESC, version DESC, id DESC LIMIT 1
                """,
                (scope, fact_key, verified),
            ).fetchone()
            self.conn.execute(
                """
                UPDATE memories SET status = 'superseded'
                WHERE scope = ? AND fact_key = ?
                    AND (status = 'unverified' OR (? AND status = 'fact'))
                """,
                (scope, fact_key, verified),
            )
            self.conn.execute(
                """
                INSERT INTO memories(scope, fact_key, value, source, status, data_origin, recorded_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (scope, fact_key, value, source, status, data_origin, ts, next_ver),
            )
            self.conn.execute(
                """
                INSERT INTO memory_history(scope, fact_key, old_value, new_value, source, reason, changed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (scope, fact_key, prev["value"] if prev else None, value, source, reason, ts),
            )
        return MemoryRecord(fact_key, value, source, status, data_origin, ts, next_ver)

    def apply_user_correction(self, *, scope: str, fact_key: str, new_value: str) -> MemoryRecord:
        return self.upsert(
            scope=scope,
            fact_key=fact_key,
            value=new_value,
            source="user_explicit_correction",
            verified=True,
            data_origin="real",
            reason="user_correction",
        )

    def detect_conflicts(self, *, scope: str, fact_key: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT value, source, status, data_origin, recorded_at, version
            FROM memories WHERE scope = ? AND fact_key = ?
            ORDER BY version ASC
            """,
            (scope, fact_key),
        ).fetchall()
        distinct_vals = {r["value"] for r in rows}
        if len(distinct_vals) <= 1:
            return []
        return [dict(r) for r in rows]

    def restore_context(self, *, scope: str, include_unverified: bool = False) -> list[MemoryRecord]:
        sql = """
            SELECT fact_key, value, source, status, data_origin, recorded_at, version
            FROM memories
            WHERE scope = ? AND status != 'superseded'
        """
        params: list[Any] = [scope]
        if not include_unverified:
            sql += " AND status = 'fact'"
        sql += " ORDER BY recorded_at DESC, version DESC"
        rows = self.conn.execute(sql, params).fetchall()
        return [MemoryRecord(**dict(r)) for r in rows]

    def assert_completion_claim(self, *, executed: bool, evidence_ref: str | None) -> None:
        if not executed or not evidence_ref:
            raise PermissionError("UX-18: unexecuted or unverified completion claim blocked")
