"""MySQL schema introspection via information_schema."""

from __future__ import annotations

import re
from typing import Any, Optional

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


class MySQLIntrospector(SchemaIntrospector):
    def __init__(self) -> None:
        self._pool = None
        self._database: str = ""

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import aiomysql

        self._database = connection_config.get("database", "")
        self._pool = await aiomysql.create_pool(
            host=connection_config.get("host", "localhost"),
            port=connection_config.get("port", 3306),
            db=self._database,
            user=connection_config.get("username", "root"),
            password=connection_config.get("password", ""),
            autocommit=True,
        )

    async def close(self) -> None:
        if self._pool:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = %s AND table_type = 'BASE TABLE'",
                    (self._database,),
                )
                rows = await cur.fetchall()

        table_names = [r[0] for r in rows]
        if include_tables:
            table_names = [t for t in table_names if t in include_tables]
        if exclude_tables:
            table_names = [t for t in table_names if t not in exclude_tables]

        tables = [await self.get_table_schema(name) for name in table_names]
        return DatabaseSchema(tables=tables, source_engine="mysql")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                # Columns
                await cur.execute(
                    """SELECT column_name, data_type, column_type, is_nullable,
                              column_default, character_maximum_length,
                              numeric_precision, numeric_scale, column_key, extra
                       FROM information_schema.columns
                       WHERE table_schema = %s AND table_name = %s
                       ORDER BY ordinal_position""",
                    (self._database, table_name),
                )
                col_rows = await cur.fetchall()

                columns = []
                pk_columns = []
                for row in col_rows:
                    (col_name, data_type, col_type, nullable, default,
                     max_len, precision, scale, col_key, extra) = row

                    canonical = self.map_native_to_canonical(data_type)
                    is_pk = col_key == "PRI"
                    if is_pk:
                        pk_columns.append(col_name)
                    auto_inc = "auto_increment" in (extra or "").lower()

                    # Extract enum values
                    enum_values = None
                    if data_type == "enum":
                        match = re.search(r"enum\((.+)\)", col_type or "")
                        if match:
                            enum_values = [
                                v.strip("'") for v in match.group(1).split(",")
                            ]

                    columns.append(ColumnSchema(
                        name=col_name,
                        canonical_type=canonical,
                        native_type=data_type,
                        nullable=nullable == "YES",
                        primary_key=is_pk,
                        default=str(default) if default is not None else None,
                        max_length=max_len,
                        precision=precision,
                        scale=scale,
                        auto_increment=auto_inc,
                        enum_values=enum_values,
                    ))

                # Indexes
                await cur.execute(
                    """SELECT index_name, column_name, non_unique
                       FROM information_schema.statistics
                       WHERE table_schema = %s AND table_name = %s
                         AND index_name != 'PRIMARY'
                       ORDER BY index_name, seq_in_index""",
                    (self._database, table_name),
                )
                idx_rows = await cur.fetchall()

                idx_map: dict[str, dict] = {}
                for idx_name, col_name, non_unique in idx_rows:
                    if idx_name not in idx_map:
                        idx_map[idx_name] = {"columns": [], "unique": not non_unique}
                    idx_map[idx_name]["columns"].append(col_name)

                indexes = [
                    IndexSchema(name=name, columns=info["columns"], unique=info["unique"])
                    for name, info in idx_map.items()
                ]

                # Foreign keys
                await cur.execute(
                    """SELECT constraint_name, column_name,
                              referenced_table_name, referenced_column_name
                       FROM information_schema.key_column_usage
                       WHERE table_schema = %s AND table_name = %s
                         AND referenced_table_name IS NOT NULL
                       ORDER BY constraint_name, ordinal_position""",
                    (self._database, table_name),
                )
                fk_rows = await cur.fetchall()

                fk_map: dict[str, dict] = {}
                for fk_name, col, ref_table, ref_col in fk_rows:
                    if fk_name not in fk_map:
                        fk_map[fk_name] = {
                            "columns": [], "ref_table": ref_table,
                            "ref_columns": [],
                        }
                    fk_map[fk_name]["columns"].append(col)
                    fk_map[fk_name]["ref_columns"].append(ref_col)

                foreign_keys = [
                    ForeignKeySchema(
                        name=name,
                        columns=info["columns"],
                        ref_table=info["ref_table"],
                        ref_columns=info["ref_columns"],
                    )
                    for name, info in fk_map.items()
                ]

        return TableSchema(
            name=table_name,
            columns=columns,
            primary_key=pk_columns,
            indexes=indexes,
            foreign_keys=foreign_keys,
        )

    async def get_row_count(self, table_name: str) -> int:
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(f"SELECT COUNT(*) FROM `{table_name}`")
                row = await cur.fetchone()
                return row[0] if row else 0

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("mysql", native_type)
