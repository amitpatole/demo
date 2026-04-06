"""PostgreSQL data extractor — server-side cursor for memory efficiency."""

from __future__ import annotations

from typing import Any, AsyncIterator, Optional


from ...core.interfaces import DataExtractor


class PostgresExtractor(DataExtractor):
    def __init__(self) -> None:
        self._pool = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import asyncpg

        uri = connection_config.get("uri")
        if uri:
            self._pool = await asyncpg.create_pool(uri)
        else:
            self._pool = await asyncpg.create_pool(
                host=connection_config.get("host", "localhost"),
                port=connection_config.get("port", 5432),
                database=connection_config.get("database"),
                user=connection_config.get("username"),
                password=connection_config.get("password"),
            )

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self):
        assert self._pool is not None
        return self._pool

    async def extract_table(
        self,
        table_name: str,
        columns: list[str],
        chunk_size: int = 10_000,
        offset: int = 0,
        order_by: Optional[list[str]] = None,
        where_clause: Optional[str] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        col_list = ", ".join(f'"{c}"' for c in columns)
        query = f'SELECT {col_list} FROM "{table_name}"'

        if where_clause:
            query += f" WHERE {where_clause}"

        if order_by:
            order_cols = ", ".join(f'"{c}"' for c in order_by)
            query += f" ORDER BY {order_cols}"

        query += f" LIMIT {chunk_size} OFFSET $1"

        current_offset = offset
        async with self.pool.acquire() as conn:
            while True:
                rows = await conn.fetch(query, current_offset)
                if not rows:
                    break

                chunk = [dict(r) for r in rows]
                yield chunk

                if len(rows) < chunk_size:
                    break

                current_offset += chunk_size
