"""PostgreSQL data loader — batch inserts with ON CONFLICT support."""

from __future__ import annotations

from typing import Any, Optional

from ...core.interfaces import DataLoader
from ...core.type_map import canonical_to_native
from ...core.types import ColumnSchema, TableSchema


class PostgresLoader(DataLoader):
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

    async def create_table(self, table_schema: TableSchema) -> None:
        col_defs = []
        for col in table_schema.columns:
            native = self.map_canonical_to_native(col)
            parts = [f'"{col.name}"', native]
            if not col.nullable and not col.auto_increment:
                parts.append("NOT NULL")
            if col.default is not None:
                parts.append(f"DEFAULT {col.default}")
            col_defs.append(" ".join(parts))

        if table_schema.primary_key:
            pk_cols = ", ".join(f'"{c}"' for c in table_schema.primary_key)
            col_defs.append(f"PRIMARY KEY ({pk_cols})")

        ddl = f'CREATE TABLE IF NOT EXISTS "{table_schema.name}" (\n'
        ddl += ",\n".join(f"  {d}" for d in col_defs)
        ddl += "\n)"

        async with self.pool.acquire() as conn:
            await conn.execute(ddl)

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        clause = "IF EXISTS " if if_exists else ""
        async with self.pool.acquire() as conn:
            await conn.execute(f'DROP TABLE {clause}"{table_name}" CASCADE')

    async def insert_batch(
        self,
        table_name: str,
        rows: list[dict[str, Any]],
        on_conflict: str = "fail",
        conflict_columns: Optional[list[str]] = None,
    ) -> int:
        if not rows:
            return 0

        columns = list(rows[0].keys())
        col_list = ", ".join(f'"{c}"' for c in columns)
        placeholders = ", ".join(f"${i+1}" for i in range(len(columns)))

        sql = f'INSERT INTO "{table_name}" ({col_list}) VALUES ({placeholders})'

        if on_conflict == "skip":
            sql += " ON CONFLICT DO NOTHING"
        elif on_conflict == "upsert" and conflict_columns:
            conflict_cols = ", ".join(f'"{c}"' for c in conflict_columns)
            update_cols = ", ".join(
                f'"{c}" = EXCLUDED."{c}"'
                for c in columns
                if c not in conflict_columns
            )
            sql += f" ON CONFLICT ({conflict_cols}) DO UPDATE SET {update_cols}"

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for row in rows:
                    values = [row.get(c) for c in columns]
                    await conn.execute(sql, *values)

        return len(rows)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        async with self.pool.acquire() as conn:
            for idx in table_schema.indexes:
                unique = "UNIQUE " if idx.unique else ""
                cols = ", ".join(f'"{c}"' for c in idx.columns)
                sql = f'CREATE {unique}INDEX IF NOT EXISTS "{idx.name}" ON "{table_schema.name}" ({cols})'
                await conn.execute(sql)

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        async with self.pool.acquire() as conn:
            for fk in table_schema.foreign_keys:
                fk_cols = ", ".join(f'"{c}"' for c in fk.columns)
                ref_cols = ", ".join(f'"{c}"' for c in fk.ref_columns)
                sql = (
                    f'ALTER TABLE "{table_schema.name}" '
                    f'ADD CONSTRAINT "{fk.name}" '
                    f'FOREIGN KEY ({fk_cols}) REFERENCES "{fk.ref_table}" ({ref_cols}) '
                    f"ON DELETE {fk.on_delete} ON UPDATE {fk.on_update}"
                )
                await conn.execute(sql)

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("postgresql", column)
