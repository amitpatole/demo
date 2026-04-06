"""SQLite schema introspection via PRAGMA commands."""

from __future__ import annotations

import re
from typing import Any, Optional

import aiosqlite

from ...core.interfaces import SchemaIntrospector
from ...core.type_map import native_to_canonical
from ...core.types import (
    CanonicalType,
    ColumnSchema,
    DatabaseSchema,
    ForeignKeySchema,
    IndexSchema,
    TableSchema,
)


class SQLiteIntrospector(SchemaIntrospector):
    def __init__(self) -> None:
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        db_path = connection_config.get("database", ":memory:")
        self._db = await aiosqlite.connect(db_path)

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None
        return self._db

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        cursor = await self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
        rows = await cursor.fetchall()
        table_names = [r[0] for r in rows]

        if include_tables:
            table_names = [t for t in table_names if t in include_tables]
        if exclude_tables:
            table_names = [t for t in table_names if t not in exclude_tables]

        tables = [await self.get_table_schema(name) for name in table_names]
        return DatabaseSchema(tables=tables, source_engine="sqlite")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        # Columns
        cursor = await self.db.execute(f"PRAGMA table_info('{table_name}')")
        col_rows = await cursor.fetchall()
        # col_rows: (cid, name, type, notnull, dflt_value, pk)

        columns = []
        primary_key = []
        has_autoincrement = await self._check_autoincrement(table_name)

        for row in col_rows:
            cid, name, col_type, notnull, default, pk = row
            canonical = self.map_native_to_canonical(col_type)
            is_pk = pk > 0
            if is_pk:
                primary_key.append(name)

            auto_inc = is_pk and has_autoincrement and canonical in (
                CanonicalType.INT32, CanonicalType.INT64
            )

            columns.append(ColumnSchema(
                name=name,
                canonical_type=canonical,
                native_type=col_type,
                nullable=not notnull,
                primary_key=is_pk,
                default=str(default) if default is not None else None,
                max_length=self._extract_length(col_type),
                auto_increment=auto_inc,
            ))

        # Indexes
        indexes = await self._get_indexes(table_name)

        # Foreign keys
        foreign_keys = await self._get_foreign_keys(table_name)

        return TableSchema(
            name=table_name,
            columns=columns,
            primary_key=primary_key,
            indexes=indexes,
            foreign_keys=foreign_keys,
        )

    async def get_row_count(self, table_name: str) -> int:
        cursor = await self.db.execute(f"SELECT COUNT(*) FROM [{table_name}]")
        row = await cursor.fetchone()
        return row[0] if row else 0

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("sqlite", native_type)

    async def _check_autoincrement(self, table_name: str) -> bool:
        cursor = await self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        )
        row = await cursor.fetchone()
        if row and row[0]:
            return "AUTOINCREMENT" in row[0].upper()
        return False

    async def _get_indexes(self, table_name: str) -> list[IndexSchema]:
        cursor = await self.db.execute(f"PRAGMA index_list('{table_name}')")
        idx_rows = await cursor.fetchall()

        indexes = []
        for idx_row in idx_rows:
            idx_name = idx_row[1]
            unique = bool(idx_row[2])

            cursor2 = await self.db.execute(f"PRAGMA index_info('{idx_name}')")
            info_rows = await cursor2.fetchall()
            columns = [r[2] for r in info_rows]

            indexes.append(IndexSchema(
                name=idx_name,
                columns=columns,
                unique=unique,
            ))
        return indexes

    async def _get_foreign_keys(self, table_name: str) -> list[ForeignKeySchema]:
        cursor = await self.db.execute(f"PRAGMA foreign_key_list('{table_name}')")
        fk_rows = await cursor.fetchall()

        # Group by id
        fk_map: dict[int, dict] = {}
        for row in fk_rows:
            fk_id, seq, ref_table, from_col, to_col, on_update, on_delete, match_ = row
            if fk_id not in fk_map:
                fk_map[fk_id] = {
                    "ref_table": ref_table,
                    "columns": [],
                    "ref_columns": [],
                    "on_update": on_update,
                    "on_delete": on_delete,
                }
            fk_map[fk_id]["columns"].append(from_col)
            fk_map[fk_id]["ref_columns"].append(to_col)

        return [
            ForeignKeySchema(
                name=f"fk_{table_name}_{fk_id}",
                columns=info["columns"],
                ref_table=info["ref_table"],
                ref_columns=info["ref_columns"],
                on_delete=info["on_delete"] or "NO ACTION",
                on_update=info["on_update"] or "NO ACTION",
            )
            for fk_id, info in fk_map.items()
        ]

    @staticmethod
    def _extract_length(type_str: str) -> Optional[int]:
        match = re.search(r"\((\d+)\)", type_str)
        return int(match.group(1)) if match else None
