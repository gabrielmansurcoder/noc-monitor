"""Histórico em SQLite: estado dos hosts, varreduras e tendência.

Fica na pasta de dados do usuário (%LOCALAPPDATA%\\NOC Monitor no Windows),
não ao lado do executável. Reiniciar o programa não apaga quedas do dia,
última verificação nem o gráfico de tendência.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Optional

from .models import Host, HostStatus, Metrics
from .scanner import ScanResult


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class HistoryStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    completed INTEGER NOT NULL,
                    cancelled INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    online INTEGER, unstable INTEGER,
                    offline INTEGER, unknown INTEGER,
                    availability_pct REAL,
                    latency_median_ms REAL, latency_p95_ms REAL,
                    latency_max_ms REAL
                );
                CREATE TABLE IF NOT EXISTS host_state (
                    host_key TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    latency_ms REAL,
                    consecutive_fails INTEGER NOT NULL DEFAULT 0,
                    drops_today INTEGER NOT NULL DEFAULT 0,
                    drops_date TEXT,
                    last_checked TEXT,
                    last_success TEXT,
                    offline_since TEXT
                );
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                """
            )

    # -- estado dos hosts -------------------------------------------------
    def load_into(self, hosts: Iterable[Host]) -> None:
        rows = {
            row["host_key"]: row
            for row in self._conn.execute("SELECT * FROM host_state")
        }
        for host in hosts:
            row = rows.get(host.key)
            if row is None:
                continue
            try:
                host.status = HostStatus(row["status"])
            except ValueError:
                host.status = HostStatus.UNKNOWN
            host.latency_ms = row["latency_ms"]
            host.consecutive_fails = row["consecutive_fails"] or 0
            host.drops_today = row["drops_today"] or 0
            if row["drops_date"]:
                try:
                    host.drops_date = date.fromisoformat(row["drops_date"])
                except ValueError:
                    host.drops_date = None
            host.last_checked = _parse_dt(row["last_checked"])
            host.last_success = _parse_dt(row["last_success"])
            host.offline_since = _parse_dt(row["offline_since"])

    def save_hosts(self, hosts: Iterable[Host]) -> None:
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO host_state VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(host_key) DO UPDATE SET
                    status=excluded.status, latency_ms=excluded.latency_ms,
                    consecutive_fails=excluded.consecutive_fails,
                    drops_today=excluded.drops_today,
                    drops_date=excluded.drops_date,
                    last_checked=excluded.last_checked,
                    last_success=excluded.last_success,
                    offline_since=excluded.offline_since
                """,
                [
                    (
                        host.key,
                        host.status.value,
                        host.latency_ms,
                        host.consecutive_fails,
                        host.drops_today,
                        host.drops_date.isoformat() if host.drops_date else None,
                        _iso(host.last_checked),
                        _iso(host.last_success),
                        _iso(host.offline_since),
                    )
                    for host in hosts
                ],
            )

    # -- varreduras -------------------------------------------------------
    def record_scan(self, result: ScanResult, metrics: Metrics) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO scans (
                    scope, total, completed, cancelled, started_at, finished_at,
                    online, unstable, offline, unknown, availability_pct,
                    latency_median_ms, latency_p95_ms, latency_max_ms
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    result.scope,
                    result.total,
                    result.completed,
                    int(result.cancelled),
                    _iso(result.started_at),
                    _iso(result.finished_at),
                    metrics.online,
                    0,
                    metrics.offline,
                    metrics.unknown,
                    metrics.availability_pct,
                    metrics.latency_avg_ms,
                    None,
                    metrics.latency_max_ms,
                ),
            )

    def recent_global_scans(self, limit: int = 30) -> list[sqlite3.Row]:
        rows = self._conn.execute(
            """
            SELECT * FROM scans
            WHERE scope = 'global' AND cancelled = 0
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return list(reversed(rows))

    # -- metadados (ex.: último dia do relatório agendado) ----------------
    def get_meta(self, key: str) -> Optional[str]:
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO meta VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def close(self) -> None:
        self._conn.close()
