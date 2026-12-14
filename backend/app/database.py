from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from .models import AuditRecord


class DatabaseStore:
    """SQLite persistence layer for NEMESIS live risk evaluations, positions, and audit logs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS nemesis_state (
                    state_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS nemesis_audit (
                    seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_id TEXT NOT NULL,
                    iso_time TEXT NOT NULL,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_cat ON nemesis_audit(category);")
            self._conn.commit()

    def save_state(self, key: str, payload: dict[str, Any], updated_at: float) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO nemesis_state (state_key, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at;
                """,
                (key, json.dumps(payload), updated_at),
            )
            self._conn.commit()

    def load_state(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM nemesis_state WHERE state_key = ?;",
                (key,),
            ).fetchone()
            return json.loads(row["payload_json"]) if row else None

    def append_audit(
        self,
        iso_time: str,
        category: str,
        severity: str,
        symbol: str,
        summary: str,
        detail: str,
        metadata: dict[str, Any] | None = None,
    ) -> AuditRecord:
        rec = AuditRecord(
            record_id=f"aud_{uuid.uuid4().hex[:8]}",
            iso_time=iso_time,
            category=category,
            severity=severity if severity in ("INFO", "WARN", "CRITICAL") else "INFO",  # type: ignore[arg-type]
            symbol=symbol,
            summary=summary,
            detail=detail,
            metadata=metadata or {},
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO nemesis_audit (record_id, iso_time, category, severity, symbol, summary, detail, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    rec.record_id,
                    rec.iso_time,
                    rec.category,
                    rec.severity,
                    rec.symbol,
                    rec.summary,
                    rec.detail,
                    json.dumps(rec.metadata),
                ),
            )
            self._conn.commit()
        return rec

    def recent_audits(self, limit: int = 80, category: str | None = None) -> list[AuditRecord]:
        with self._lock:
            if category and category != "ALL":
                rows = self._conn.execute(
                    """
                    SELECT record_id, iso_time, category, severity, symbol, summary, detail, metadata_json
                    FROM nemesis_audit WHERE category = ?
                    ORDER BY seq_id DESC LIMIT ?;
                    """,
                    (category, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT record_id, iso_time, category, severity, symbol, summary, detail, metadata_json
                    FROM nemesis_audit ORDER BY seq_id DESC LIMIT ?;
                    """,
                    (limit,),
                ).fetchall()
            return [
                AuditRecord(
                    record_id=r["record_id"],
                    iso_time=r["iso_time"],
                    category=r["category"],
                    severity=r["severity"],
                    symbol=r["symbol"],
                    summary=r["summary"],
                    detail=r["detail"],
                    metadata=json.loads(r["metadata_json"]),
                )
                for r in rows
            ]

    def clear_all(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM nemesis_state;")
            self._conn.execute("DELETE FROM nemesis_audit;")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
