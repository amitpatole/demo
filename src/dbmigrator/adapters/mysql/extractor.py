"""MySQL data extractor — chunked reads via server-side cursor."""

from __future__ import annotations

from typing import Any, AsyncIterator, Optional

from ...core.interfaces import DataExtractor


class MySQLExtractor(DataExtractor):
    def __init__(self) -> None:
        self._pool = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import aiomysql

        self._pool = await aiomysql.create_pool(
            host=connection_config.get("host", "localhost"),
            port=connection_config.get("port", 3306),
            db=connection_config.get("database", ""),
            user=connection_config.get("username", "root"),
            password=connection_config.get("password", ""),
            autocommit=True,
        )

    async def close(self) -> None:
        if self._pool:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None

    async def extract_table(
        self,
        table_name: str,
        columns: list[str],
        chunk_size: int = 10_000,
        offset: int = 0,
        order_by: Optional[list[str]] = None,
        where_clause: Optional[str] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        import aiomysql

        col_list = ", ".join(f"`{c}`" for c in columns)
        query = f"SELECT {col_list} FROM `{table_name}`"

        if where_clause:
            query += f" WHERE {where_clause}"
        if order_by:
            order_cols = ", ".join(f"`{c}`" for c in order_by)
            query += f" ORDER BY {order_cols}"

        query += " LIMIT %s OFFSET %s"

        current_offset = offset
        async with self._pool.acquire() as conn:
            while True:
                async with conn.cursor(aiomysql.DictCursor) as cur:
                    await cur.execute(query, (chunk_size, current_offset))
                    rows = await cur.fetchall()

                if not rows:
                    break

                yield list(rows)

                if len(rows) < chunk_size:
                    break

                current_offset += chunk_size
