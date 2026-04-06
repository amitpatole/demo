"""SQLite data extractor — chunked reads via LIMIT/OFFSET."""

from __future__ import annotations

from typing import Any, AsyncIterator, Optional

import aiosqlite

from ...core.interfaces import DataExtractor


class SQLiteExtractor(DataExtractor):
    def __init__(self) -> None:
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        db_path = connection_config.get("database", ":memory:")
        self._db = await aiosqlite.connect(db_path)
        self._db.row_factory = aiosqlite.Row

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None
        return self._db

    async def extract_table(
        self,
        table_name: str,
        columns: list[str],
        chunk_size: int = 10_000,
        offset: int = 0,
        order_by: Optional[list[str]] = None,
        where_clause: Optional[str] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        col_list = ", ".join(f"[{c}]" for c in columns)
        query = f"SELECT {col_list} FROM [{table_name}]"

        if where_clause:
            query += f" WHERE {where_clause}"

        if order_by:
            order_cols = ", ".join(f"[{c}]" for c in order_by)
            query += f" ORDER BY {order_cols}"

        query += " LIMIT ? OFFSET ?"

        current_offset = offset
        while True:
            cursor = await self.db.execute(query, (chunk_size, current_offset))
            rows = await cursor.fetchall()

            if not rows:
                break

            chunk = [dict(row) for row in rows]
            yield chunk

            if len(rows) < chunk_size:
                break

            current_offset += chunk_size
