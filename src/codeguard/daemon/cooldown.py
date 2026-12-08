# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path


class CooldownStore:
    def __init__(self, db_path: str | Path = ".codeguard/state.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incident_cooldowns (
                    fingerprint TEXT PRIMARY KEY,
                    agent_name TEXT NOT NULL,
                    last_triggered_at TEXT NOT NULL,
                    occurrences INTEGER NOT NULL DEFAULT 1
                )
                """
            )

    def should_process(self, fingerprint: str, agent_name: str, cooldown_minutes: int) -> bool:
        now = datetime.now(UTC)
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                (
                    "SELECT last_triggered_at, occurrences "
                    "FROM incident_cooldowns WHERE fingerprint = ?"
                ),
                (fingerprint,),
            ).fetchone()

            if row is not None:
                last_seen = datetime.fromisoformat(row[0])
                conn.execute(
                    "UPDATE incident_cooldowns SET occurrences = ? WHERE fingerprint = ?",
                    (row[1] + 1, fingerprint),
                )
                if now - last_seen < timedelta(minutes=cooldown_minutes):
                    return False

            conn.execute(
                """
                INSERT INTO incident_cooldowns (
                    fingerprint, agent_name, last_triggered_at, occurrences
                )
                VALUES (?, ?, ?, 1)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    last_triggered_at = excluded.last_triggered_at
                """,
                (fingerprint, agent_name, now.isoformat()),
            )
            return True
