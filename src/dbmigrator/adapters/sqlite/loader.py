"""SQLite data loader — batch inserts with conflict handling."""

from __future__ import annotations

from typing import Any, Optional

import aiosqlite

from ...core.interfaces import DataLoader
from ...core.type_map import canonical_to_native
from ...core.types import ColumnSchema, TableSchema


class SQLiteLoader(DataLoader):
    def __init__(self) -> None:
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        db_path = connection_config.get("database", ":memory:")
        self._db = await aiosqlite.connect(db_path)
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA foreign_keys=ON")

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None
        return self._db

    async def create_table(self, table_schema: TableSchema) -> None:
        col_defs = []
        for col in table_schema.columns:
            native = self.map_canonical_to_native(col)
            parts = [f"[{col.name}]", native]
            if not col.nullable:
                parts.append("NOT NULL")
            if col.default is not None:
                parts.append(f"DEFAULT {col.default}")
            col_defs.append(" ".join(parts))

        # Primary key
        if table_schema.primary_key:
            pk_cols = ", ".join(f"[{c}]" for c in table_schema.primary_key)
            col_defs.append(f"PRIMARY KEY ({pk_cols})")

        # Foreign keys
        for fk in table_schema.foreign_keys:
            fk_cols = ", ".join(f"[{c}]" for c in fk.columns)
            ref_cols = ", ".join(f"[{c}]" for c in fk.ref_columns)
            col_defs.append(
                f"FOREIGN KEY ({fk_cols}) REFERENCES [{fk.ref_table}] ({ref_cols})"
                f" ON DELETE {fk.on_delete} ON UPDATE {fk.on_update}"
            )

        ddl = f"CREATE TABLE IF NOT EXISTS [{table_schema.name}] (\n"
        ddl += ",\n".join(f"  {d}" for d in col_defs)
        ddl += "\n)"

        await self.db.execute(ddl)
        await self.db.commit()

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        clause = "IF EXISTS " if if_exists else ""
        await self.db.execute(f"DROP TABLE {clause}[{table_name}]")
        await self.db.commit()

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
        col_list = ", ".join(f"[{c}]" for c in columns)
        placeholders = ", ".join("?" for _ in columns)

        if on_conflict == "skip":
            sql = f"INSERT OR IGNORE INTO [{table_name}] ({col_list}) VALUES ({placeholders})"
        elif on_conflict == "upsert":
            sql = f"INSERT OR REPLACE INTO [{table_name}] ({col_list}) VALUES ({placeholders})"
        else:
            sql = f"INSERT INTO [{table_name}] ({col_list}) VALUES ({placeholders})"

        values = [tuple(row.get(c) for c in columns) for row in rows]
        await self.db.executemany(sql, values)
        await self.db.commit()
        return len(rows)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        for idx in table_schema.indexes:
            unique = "UNIQUE " if idx.unique else ""
            cols = ", ".join(f"[{c}]" for c in idx.columns)
            sql = f"CREATE {unique}INDEX IF NOT EXISTS [{idx.name}] ON [{table_schema.name}] ({cols})"
            await self.db.execute(sql)
        await self.db.commit()

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        # SQLite foreign keys are defined at table creation time,
        # so this is a no-op. They were already added in create_table.
        pass

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("sqlite", column)
