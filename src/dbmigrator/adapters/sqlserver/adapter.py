"""SQL Server adapter — stub for extensibility.

Requires: aioodbc (pip install dbmigrator[sqlserver])
"""

from __future__ import annotations

from ...core.interfaces import (
    DatabaseAdapter,
    DataExtractor,
    DataLoader,
    SchemaIntrospector,
)
from ...core.type_map import canonical_to_native, native_to_canonical
from ...core.types import CanonicalType, ColumnSchema, DatabaseSchema, TableSchema
from ..registry import AdapterRegistry

from typing import Any, AsyncIterator, Optional


class SQLServerIntrospector(SchemaIntrospector):
    """Introspects SQL Server via INFORMATION_SCHEMA and sys.* views."""

    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import aioodbc

        dsn = connection_config.get("uri") or (
            f"DRIVER={{ODBC Driver 18 for SQL Server}};"
            f"SERVER={connection_config.get('host', 'localhost')},{connection_config.get('port', 1433)};"
            f"DATABASE={connection_config.get('database', '')};"
            f"UID={connection_config.get('username', '')};"
            f"PWD={connection_config.get('password', '')}"
        )
        self._conn = await aioodbc.connect(dsn=dsn)

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        cursor = await self._conn.cursor()
        await cursor.execute(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE'"
        )
        rows = await cursor.fetchall()
        names = [r[0] for r in rows]
        if include_tables:
            names = [t for t in names if t in include_tables]
        if exclude_tables:
            names = [t for t in names if t not in exclude_tables]
        tables = [await self.get_table_schema(n) for n in names]
        return DatabaseSchema(tables=tables, source_engine="sqlserver")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        cursor = await self._conn.cursor()
        await cursor.execute(
            "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_DEFAULT, "
            "CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, NUMERIC_SCALE "
            "FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME=? ORDER BY ORDINAL_POSITION",
            (table_name,),
        )
        col_rows = await cursor.fetchall()
        columns = []
        for row in col_rows:
            name, dtype, nullable, default, max_len, prec, scale = row
            columns.append(ColumnSchema(
                name=name,
                canonical_type=self.map_native_to_canonical(dtype),
                native_type=dtype,
                nullable=nullable == "YES",
                default=str(default) if default else None,
                max_length=max_len,
                precision=prec,
                scale=scale,
            ))
        return TableSchema(name=table_name, columns=columns)

    async def get_row_count(self, table_name: str) -> int:
        cursor = await self._conn.cursor()
        await cursor.execute(f"SELECT COUNT(*) FROM [{table_name}]")
        row = await cursor.fetchone()
        return row[0] if row else 0

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("sqlserver", native_type)


class SQLServerExtractor(DataExtractor):
    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import aioodbc

        dsn = connection_config.get("uri") or (
            f"DRIVER={{ODBC Driver 18 for SQL Server}};"
            f"SERVER={connection_config.get('host', 'localhost')},{connection_config.get('port', 1433)};"
            f"DATABASE={connection_config.get('database', '')};"
            f"UID={connection_config.get('username', '')};"
            f"PWD={connection_config.get('password', '')}"
        )
        self._conn = await aioodbc.connect(dsn=dsn)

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
        col_list = ", ".join(f"[{c}]" for c in columns)
        query = f"SELECT {col_list} FROM [{table_name}]"
        if where_clause:
            query += f" WHERE {where_clause}"
        if order_by:
            query += " ORDER BY " + ", ".join(f"[{c}]" for c in order_by)
        else:
            query += " ORDER BY (SELECT NULL)"
        query += f" OFFSET ? ROWS FETCH NEXT {chunk_size} ROWS ONLY"

        current_offset = offset
        cursor = await self._conn.cursor()
        while True:
            await cursor.execute(query, (current_offset,))
            rows = await cursor.fetchall()
            if not rows:
                break
            chunk = [dict(zip(columns, row)) for row in rows]
            yield chunk
            if len(rows) < chunk_size:
                break
            current_offset += chunk_size


class SQLServerLoader(DataLoader):
    def __init__(self) -> None:
        self._conn = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        import aioodbc

        dsn = connection_config.get("uri") or (
            f"DRIVER={{ODBC Driver 18 for SQL Server}};"
            f"SERVER={connection_config.get('host', 'localhost')},{connection_config.get('port', 1433)};"
            f"DATABASE={connection_config.get('database', '')};"
            f"UID={connection_config.get('username', '')};"
            f"PWD={connection_config.get('password', '')}"
        )
        self._conn = await aioodbc.connect(dsn=dsn)

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def create_table(self, table_schema: TableSchema) -> None:
        col_defs = []
        for col in table_schema.columns:
            native = self.map_canonical_to_native(col)
            parts = [f"[{col.name}]", native]
            if not col.nullable:
                parts.append("NOT NULL")
            col_defs.append(" ".join(parts))
        if table_schema.primary_key:
            pk = ", ".join(f"[{c}]" for c in table_schema.primary_key)
            col_defs.append(f"PRIMARY KEY ({pk})")
        ddl = f"CREATE TABLE [{table_schema.name}] ({', '.join(col_defs)})"
        cursor = await self._conn.cursor()
        await cursor.execute(ddl)
        await self._conn.commit()

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        cursor = await self._conn.cursor()
        if if_exists:
            await cursor.execute(
                f"IF OBJECT_ID('{table_name}', 'U') IS NOT NULL DROP TABLE [{table_name}]"
            )
        else:
            await cursor.execute(f"DROP TABLE [{table_name}]")
        await self._conn.commit()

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
        sql = f"INSERT INTO [{table_name}] ({col_list}) VALUES ({placeholders})"
        cursor = await self._conn.cursor()
        for row in rows:
            await cursor.execute(sql, tuple(row.get(c) for c in columns))
        await self._conn.commit()
        return len(rows)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        cursor = await self._conn.cursor()
        for idx in table_schema.indexes:
            unique = "UNIQUE " if idx.unique else ""
            cols = ", ".join(f"[{c}]" for c in idx.columns)
            await cursor.execute(
                f"CREATE {unique}INDEX [{idx.name}] ON [{table_schema.name}] ({cols})"
            )
        await self._conn.commit()

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        cursor = await self._conn.cursor()
        for fk in table_schema.foreign_keys:
            fk_cols = ", ".join(f"[{c}]" for c in fk.columns)
            ref_cols = ", ".join(f"[{c}]" for c in fk.ref_columns)
            await cursor.execute(
                f"ALTER TABLE [{table_schema.name}] ADD CONSTRAINT [{fk.name}] "
                f"FOREIGN KEY ({fk_cols}) REFERENCES [{fk.ref_table}] ({ref_cols})"
            )
        await self._conn.commit()

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("sqlserver", column)


@AdapterRegistry.register("sqlserver")
class SQLServerAdapter(DatabaseAdapter):
    engine_name = "sqlserver"

    def create_introspector(self) -> SchemaIntrospector:
        return SQLServerIntrospector()

    def create_extractor(self) -> DataExtractor:
        return SQLServerExtractor()

    def create_loader(self) -> DataLoader:
        return SQLServerLoader()
