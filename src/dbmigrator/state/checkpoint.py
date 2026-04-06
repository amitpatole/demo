"""Checkpoint manager — persists migration state to a local SQLite DB.

Enables resumability: if a migration fails mid-way, re-running with the same
config picks up from the last committed chunk.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

import aiosqlite

from ..core.exceptions import CheckpointError
from .models import ALL_DDL


class CheckpointManager:
    def __init__(self, state_db_path: str) -> None:
        self._path = state_db_path
        self._db: Optional[aiosqlite.Connection] = None

    async def open(self) -> None:
        self._db = await aiosqlite.connect(self._path)
        await self._db.execute("PRAGMA journal_mode=WAL")
        for ddl in ALL_DDL:
            await self._db.execute(ddl)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise CheckpointError("CheckpointManager not opened")
        return self._db

    @staticmethod
    def compute_config_hash(config_dict: dict) -> str:
        raw = json.dumps(config_dict, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    async def create_or_resume_run(
        self,
        config_hash: str,
        source_engine: str,
        target_engine: str,
    ) -> str:
        """Return an existing resumable run_id or create a new one."""
        cursor = await self.db.execute(
            """SELECT run_id FROM migration_runs
               WHERE config_hash = ? AND status IN ('failed', 'paused', 'running')
               ORDER BY started_at DESC LIMIT 1""",
            (config_hash,),
        )
        row = await cursor.fetchone()
        if row:
            run_id = row[0]
            await self.db.execute(
                "UPDATE migration_runs SET status = 'running' WHERE run_id = ?",
                (run_id,),
            )
            await self.db.commit()
            return run_id

        run_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """INSERT INTO migration_runs
               (run_id, config_hash, source_engine, target_engine, started_at, status)
               VALUES (?, ?, ?, ?, ?, 'running')""",
            (run_id, config_hash, source_engine, target_engine, now),
        )
        await self.db.commit()
        return run_id

    async def init_table(
        self, run_id: str, table_name: str, total_rows: int
    ) -> None:
        """Register a table for migration (idempotent)."""
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """INSERT OR IGNORE INTO table_progress
               (run_id, table_name, total_rows, status, started_at)
               VALUES (?, ?, ?, 'pending', ?)""",
            (run_id, table_name, total_rows, now),
        )
        await self.db.commit()

    async def get_table_offset(self, run_id: str, table_name: str) -> int:
        cursor = await self.db.execute(
            """SELECT last_checkpoint_offset FROM table_progress
               WHERE run_id = ? AND table_name = ?""",
            (run_id, table_name),
        )
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def record_chunk(
        self,
        run_id: str,
        table_name: str,
        chunk_index: int,
        rows_in_chunk: int,
        offset_start: int,
        offset_end: int,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """INSERT OR REPLACE INTO chunk_log
               (run_id, table_name, chunk_index, rows_in_chunk,
                offset_start, offset_end, committed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (run_id, table_name, chunk_index, rows_in_chunk,
             offset_start, offset_end, now),
        )
        await self.db.execute(
            """UPDATE table_progress
               SET migrated_rows = migrated_rows + ?,
                   last_checkpoint_offset = ?,
                   status = 'in_progress'
               WHERE run_id = ? AND table_name = ?""",
            (rows_in_chunk, offset_end, run_id, table_name),
        )
        await self.db.commit()

    async def mark_table_complete(self, run_id: str, table_name: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """UPDATE table_progress
               SET status = 'completed', finished_at = ?
               WHERE run_id = ? AND table_name = ?""",
            (now, run_id, table_name),
        )
        await self.db.commit()

    async def mark_table_failed(
        self, run_id: str, table_name: str, error: str
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """UPDATE table_progress
               SET status = 'failed', error_message = ?, finished_at = ?
               WHERE run_id = ? AND table_name = ?""",
            (error, now, run_id, table_name),
        )
        await self.db.commit()

    async def mark_run_complete(self, run_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            "UPDATE migration_runs SET status = 'completed', finished_at = ? WHERE run_id = ?",
            (now, run_id),
        )
        await self.db.commit()

    async def mark_run_failed(self, run_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            "UPDATE migration_runs SET status = 'failed', finished_at = ? WHERE run_id = ?",
            (now, run_id),
        )
        await self.db.commit()

    async def get_pending_tables(self, run_id: str) -> list[str]:
        cursor = await self.db.execute(
            """SELECT table_name FROM table_progress
               WHERE run_id = ? AND status IN ('pending', 'in_progress', 'failed')""",
            (run_id,),
        )
        rows = await cursor.fetchall()
        return [r[0] for r in rows]

    async def get_run_summary(self, run_id: str) -> dict:
        cursor = await self.db.execute(
            "SELECT * FROM migration_runs WHERE run_id = ?", (run_id,)
        )
        run = await cursor.fetchone()
        cursor = await self.db.execute(
            """SELECT table_name, status, migrated_rows, total_rows, error_message
               FROM table_progress WHERE run_id = ?""",
            (run_id,),
        )
        tables = await cursor.fetchall()
        return {
            "run": run,
            "tables": tables,
        }
