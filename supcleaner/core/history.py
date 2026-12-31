"""(28) Historique des nettoyages dans une base SQLite."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from supcleaner.core.models import CleanReport
from supcleaner.core.paths import data_dir

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    module TEXT NOT NULL,
    simulated INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    files INTEGER NOT NULL,
    items INTEGER NOT NULL,
    errors INTEGER NOT NULL,
    duration REAL NOT NULL,
    details TEXT
);
"""


class History:
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or (data_dir() / "history.db")
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def add(self, report: CleanReport, module: str = "cleaner") -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO runs (ts, module, simulated, bytes, files, items, errors, duration, details)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now().isoformat(timespec="seconds"), module, int(report.simulated),
                    report.bytes_freed, report.files_deleted, report.items_deleted,
                    len(report.errors), report.duration_s,
                    json.dumps({"per_rule": report.per_rule, "per_rule_time": report.per_rule_time,
                                "errors": report.errors[:200]},
                               ensure_ascii=False),
                ),
            )

    def all(self, simulations: bool = False) -> list[dict]:
        """Passages, du plus récent au plus ancien. Les simulations (anciennes versions) ne servent qu'au diagnostic."""
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            rows = c.execute("SELECT * FROM runs WHERE simulated=0 OR ? ORDER BY id DESC", (simulations,)).fetchall()
        return [dict(r) for r in rows]

    def total_freed(self) -> int:
        with self._conn() as c:
            (n,) = c.execute("SELECT COALESCE(SUM(bytes),0) FROM runs WHERE simulated=0").fetchone()
        return n

    def clear(self) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM runs")
