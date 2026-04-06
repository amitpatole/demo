"""Oracle adapter — stub for extensibility.

Requires: oracledb (pip install dbmigrator[oracle])
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Optional

from ...core.interfaces import (
    DatabaseAdapter,
    DataExtractor,
    DataLoader,
    SchemaIntrospector,
)
from ...core.type_map import canonical_to_native, native_to_canonical
from ...core.types import CanonicalType, ColumnSchema, DatabaseSchema, TableSchema
from ..registry import AdapterRegistry


class OracleIntrospector(SchemaIntrospector):
    """Introspects Oracle via ALL_TAB_COLUMNS / ALL_INDEXES."""

    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import oracledb

        dsn = connection_config.get("uri") or oracledb.makedsn(
            connection_config.get("host", "localhost"),
            connection_config.get("port", 1521),
            service_name=connection_config.get("database", ""),
        )
        self._conn = await oracledb.connect_async(
            user=connection_config.get("username", ""),
            password=connection_config.get("password", ""),
            dsn=dsn,
        )

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        cursor = self._conn.cursor()
        await cursor.execute(
            "SELECT table_name FROM user_tables ORDER BY table_name"
        )
        rows = await cursor.fetchall()
        names = [r[0] for r in rows]
        if include_tables:
            names = [t for t in names if t in include_tables]
        if exclude_tables:
            names = [t for t in names if t not in exclude_tables]
        tables = [await self.get_table_schema(n) for n in names]
        return DatabaseSchema(tables=tables, source_engine="oracle")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        cursor = self._conn.cursor()
        await cursor.execute(
            "SELECT column_name, data_type, nullable, data_default, "
            "data_length, data_precision, data_scale "
            "FROM all_tab_columns WHERE table_name = :1 ORDER BY column_id",
            (table_name.upper(),),
        )
        col_rows = await cursor.fetchall()
        columns = []
        for row in col_rows:
            name, dtype, nullable, default, max_len, prec, scale = row
            columns.append(ColumnSchema(
                name=name,
                canonical_type=self.map_native_to_canonical(dtype),
                native_type=dtype,
                nullable=nullable == "Y",
                default=str(default).strip() if default else None,
                max_length=max_len,
                precision=prec,
                scale=scale,
            ))
        return TableSchema(name=table_name, columns=columns)

    async def get_row_count(self, table_name: str) -> int:
        cursor = self._conn.cursor()
        await cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        row = await cursor.fetchone()
        return row[0] if row else 0

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("oracle", native_type)


class OracleExtractor(DataExtractor):
    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import oracledb

        dsn = connection_config.get("uri") or oracledb.makedsn(
            connection_config.get("host", "localhost"),
            connection_config.get("port", 1521),
            service_name=connection_config.get("database", ""),
        )
        self._conn = await oracledb.connect_async(
            user=connection_config.get("username", ""),
            password=connection_config.get("password", ""),
            dsn=dsn,
        )

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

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
            query += " ORDER BY " + ", ".join(f'"{c}"' for c in order_by)
        query += " OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY"

        current_offset = offset
        cursor = self._conn.cursor()
        while True:
            await cursor.execute(query, offset=current_offset, limit=chunk_size)
            rows = await cursor.fetchall()
            if not rows:
                break
            chunk = [dict(zip(columns, row)) for row in rows]
            yield chunk
            if len(rows) < chunk_size:
                break
            current_offset += chunk_size


class OracleLoader(DataLoader):
    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import oracledb

        dsn = connection_config.get("uri") or oracledb.makedsn(
            connection_config.get("host", "localhost"),
            connection_config.get("port", 1521),
            service_name=connection_config.get("database", ""),
        )
        self._conn = await oracledb.connect_async(
            user=connection_config.get("username", ""),
            password=connection_config.get("password", ""),
            dsn=dsn,
        )

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def create_table(self, table_schema: TableSchema) -> None:
        col_defs = []
        for col in table_schema.columns:
            native = self.map_canonical_to_native(col)
            parts = [f'"{col.name}"', native]
            if not col.nullable:
                parts.append("NOT NULL")
            col_defs.append(" ".join(parts))
        if table_schema.primary_key:
            pk = ", ".join(f'"{c}"' for c in table_schema.primary_key)
            col_defs.append(f"PRIMARY KEY ({pk})")
        ddl = f'CREATE TABLE "{table_schema.name}" ({", ".join(col_defs)})'
        cursor = self._conn.cursor()
        await cursor.execute(ddl)

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        cursor = self._conn.cursor()
        if if_exists:
            try:
                await cursor.execute(f'DROP TABLE "{table_name}" CASCADE CONSTRAINTS')
            except Exception:
                pass
        else:
            await cursor.execute(f'DROP TABLE "{table_name}" CASCADE CONSTRAINTS')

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
        placeholders = ", ".join(f":{i+1}" for i in range(len(columns)))
        sql = f'INSERT INTO "{table_name}" ({col_list}) VALUES ({placeholders})'
        cursor = self._conn.cursor()
        values = [tuple(row.get(c) for c in columns) for row in rows]
        await cursor.executemany(sql, values)
        await self._conn.commit()
        return len(rows)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        cursor = self._conn.cursor()
        for idx in table_schema.indexes:
            unique = "UNIQUE " if idx.unique else ""
            cols = ", ".join(f'"{c}"' for c in idx.columns)
            await cursor.execute(
                f'CREATE {unique}INDEX "{idx.name}" ON "{table_schema.name}" ({cols})'
            )

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        cursor = self._conn.cursor()
        for fk in table_schema.foreign_keys:
            fk_cols = ", ".join(f'"{c}"' for c in fk.columns)
            ref_cols = ", ".join(f'"{c}"' for c in fk.ref_columns)
            await cursor.execute(
                f'ALTER TABLE "{table_schema.name}" ADD CONSTRAINT "{fk.name}" '
                f'FOREIGN KEY ({fk_cols}) REFERENCES "{fk.ref_table}" ({ref_cols})'
            )

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("oracle", column)


@AdapterRegistry.register("oracle")
class OracleAdapter(DatabaseAdapter):
    engine_name = "oracle"

    def create_introspector(self) -> SchemaIntrospector:
        return OracleIntrospector()

    def create_extractor(self) -> DataExtractor:
        return OracleExtractor()

    def create_loader(self) -> DataLoader:
        return OracleLoader()
