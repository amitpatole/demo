"""MySQL data loader — batch inserts with ON DUPLICATE KEY support."""

from __future__ import annotations

from typing import Any, Optional

from ...core.interfaces import DataLoader
from ...core.type_map import canonical_to_native
from ...core.types import ColumnSchema, TableSchema


class MySQLLoader(DataLoader):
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
            autocommit=False,
        )

    async def close(self) -> None:
        if self._pool:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None

    async def create_table(self, table_schema: TableSchema) -> None:
        col_defs = []
        for col in table_schema.columns:
            native = self.map_canonical_to_native(col)
            parts = [f"`{col.name}`", native]
            if not col.nullable and not col.auto_increment:
                parts.append("NOT NULL")
            if col.default is not None:
                parts.append(f"DEFAULT {col.default}")
            col_defs.append(" ".join(parts))

        if table_schema.primary_key:
            pk_cols = ", ".join(f"`{c}`" for c in table_schema.primary_key)
            col_defs.append(f"PRIMARY KEY ({pk_cols})")

        ddl = f"CREATE TABLE IF NOT EXISTS `{table_schema.name}` (\n"
        ddl += ",\n".join(f"  {d}" for d in col_defs)
        ddl += "\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"

        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(ddl)
            await conn.commit()

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        clause = "IF EXISTS " if if_exists else ""
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(f"DROP TABLE {clause}`{table_name}`")
            await conn.commit()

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
        col_list = ", ".join(f"`{c}`" for c in columns)
        placeholders = ", ".join("%s" for _ in columns)

        sql = f"INSERT INTO `{table_name}` ({col_list}) VALUES ({placeholders})"

        if on_conflict == "skip":
            sql = f"INSERT IGNORE INTO `{table_name}` ({col_list}) VALUES ({placeholders})"
        elif on_conflict == "upsert":
            update_cols = ", ".join(
                f"`{c}` = VALUES(`{c}`)"
                for c in columns
                if not conflict_columns or c not in conflict_columns
            )
            sql += f" ON DUPLICATE KEY UPDATE {update_cols}"

        values = [tuple(row.get(c) for c in columns) for row in rows]

        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(sql, values)
            await conn.commit()

        return len(rows)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                for idx in table_schema.indexes:
                    unique = "UNIQUE " if idx.unique else ""
                    cols = ", ".join(f"`{c}`" for c in idx.columns)
                    sql = f"CREATE {unique}INDEX `{idx.name}` ON `{table_schema.name}` ({cols})"
                    await cur.execute(sql)
            await conn.commit()

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                for fk in table_schema.foreign_keys:
                    fk_cols = ", ".join(f"`{c}`" for c in fk.columns)
                    ref_cols = ", ".join(f"`{c}`" for c in fk.ref_columns)
                    sql = (
                        f"ALTER TABLE `{table_schema.name}` "
                        f"ADD CONSTRAINT `{fk.name}` "
                        f"FOREIGN KEY ({fk_cols}) REFERENCES `{fk.ref_table}` ({ref_cols}) "
                        f"ON DELETE {fk.on_delete} ON UPDATE {fk.on_update}"
                    )
                    await cur.execute(sql)
            await conn.commit()

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("mysql", column)
