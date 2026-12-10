from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import ArbitrationDecision, AuditLogEntry, Guardrail


class DatabaseStore:
    """SQLite persistence layer for CONDUCTOR events, configurations, and simulation runs."""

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
                CREATE TABLE IF NOT EXISTS engine_state (
                    state_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    iso_time TEXT NOT NULL,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    source TEXT NOT NULL,
                    asset TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_category ON audit_logs(category);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_severity ON audit_logs(severity);"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS arbitration_decisions (
                    decision_id TEXT PRIMARY KEY,
                    decided_at REAL NOT NULL,
                    bot_id TEXT NOT NULL,
                    asset TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS guardrails (
                    guardrail_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_runs (
                    run_id TEXT PRIMARY KEY,
                    run_type TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def save_state_blob(self, key: str, payload: dict[str, Any], updated_at: float) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO engine_state (state_key, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at;
                """,
                (key, json.dumps(payload), updated_at),
            )
            self._conn.commit()

    def load_state_blob(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM engine_state WHERE state_key = ?;",
                (key,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["payload_json"])

    def insert_audit_log(
        self,
        timestamp: float,
        iso_time: str,
        category: str,
        severity: str,
        source: str,
        asset: str,
        summary: str,
        reason: str,
        metadata: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        meta = metadata or {}
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO audit_logs (
                    timestamp, iso_time, category, severity, source, asset,
                    summary, reason, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    timestamp,
                    iso_time,
                    category,
                    severity,
                    source,
                    asset,
                    summary,
                    reason,
                    json.dumps(meta),
                ),
            )
            self._conn.commit()
            log_id = int(cur.lastrowid)
        return AuditLogEntry(
            log_id=log_id,
            timestamp=timestamp,
            iso_time=iso_time,
            category=category,
            severity=severity,  # type: ignore[arg-type]
            source=source,
            asset=asset,
            summary=summary,
            reason=reason,
            metadata=meta,
        )

    def query_audit_logs(
        self,
        limit: int = 200,
        category: str | None = None,
        severity: str | None = None,
        source: str | None = None,
        asset: str | None = None,
        search: str | None = None,
    ) -> list[AuditLogEntry]:
        clauses: list[str] = []
        params: list[Any] = []
        if category and category != "ALL":
            clauses.append("category = ?")
            params.append(category)
        if severity and severity != "ALL":
            clauses.append("severity = ?")
            params.append(severity)
        if source and source != "ALL":
            clauses.append("source = ?")
            params.append(source)
        if asset and asset != "ALL":
            clauses.append("asset = ?")
            params.append(asset)
        if search:
            clauses.append("(summary LIKE ? OR reason LIKE ? OR source LIKE ?)")
            term = f"%{search}%"
            params.extend([term, term, term])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT log_id, timestamp, iso_time, category, severity, source, asset,
                   summary, reason, metadata_json
            FROM audit_logs
            {where_sql}
            ORDER BY log_id DESC
            LIMIT ?;
        """
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            AuditLogEntry(
                log_id=row["log_id"],
                timestamp=row["timestamp"],
                iso_time=row["iso_time"],
                category=row["category"],
                severity=row["severity"],
                source=row["source"],
                asset=row["asset"],
                summary=row["summary"],
                reason=row["reason"],
                metadata=json.loads(row["metadata_json"]),
            )
            for row in rows
        ]

    def save_decision(self, decision: ArbitrationDecision) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO arbitration_decisions (
                    decision_id, decided_at, bot_id, asset, outcome, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    decision.decision_id,
                    decision.decided_at,
                    decision.signal.bot_id,
                    decision.signal.asset,
                    decision.outcome.value,
                    decision.model_dump_json(),
                ),
            )
            self._conn.commit()

    def load_recent_decisions(self, limit: int = 80) -> list[ArbitrationDecision]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT payload_json FROM arbitration_decisions
                ORDER BY decided_at DESC
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()
        return [ArbitrationDecision.model_validate_json(r["payload_json"]) for r in rows]

    def save_guardrail(self, guardrail: Guardrail) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO guardrails (
                    guardrail_id, status, created_at, payload_json
                ) VALUES (?, ?, ?, ?);
                """,
                (
                    guardrail.guardrail_id,
                    guardrail.status.value,
                    guardrail.created_at,
                    guardrail.model_dump_json(),
                ),
            )
            self._conn.commit()

    def load_guardrails(self) -> list[Guardrail]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM guardrails ORDER BY created_at DESC;"
            ).fetchall()
        return [Guardrail.model_validate_json(r["payload_json"]) for r in rows]

    def save_simulation_run(
        self, run_id: str, run_type: str, created_at: float, payload: dict[str, Any]
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO simulation_runs (run_id, run_type, created_at, payload_json)
                VALUES (?, ?, ?, ?);
                """,
                (run_id, run_type, created_at, json.dumps(payload)),
            )
            self._conn.commit()

    def clear_all_for_reset(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM engine_state;")
            self._conn.execute("DELETE FROM arbitration_decisions;")
            self._conn.execute("DELETE FROM guardrails;")
            self._conn.execute("DELETE FROM simulation_runs;")
            self._conn.execute("DELETE FROM audit_logs;")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
