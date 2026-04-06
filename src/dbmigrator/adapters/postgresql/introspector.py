"""PostgreSQL schema introspection via information_schema and pg_catalog."""

from __future__ import annotations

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


class PostgresIntrospector(SchemaIntrospector):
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

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        query = """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """
        rows = await self.pool.fetch(query)
        table_names = [r["table_name"] for r in rows]

        if include_tables:
            table_names = [t for t in table_names if t in include_tables]
        if exclude_tables:
            table_names = [t for t in table_names if t not in exclude_tables]

        tables = [await self.get_table_schema(name) for name in table_names]
        return DatabaseSchema(tables=tables, source_engine="postgresql")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        # Columns
        col_query = """
            SELECT
                c.column_name,
                c.data_type,
                c.udt_name,
                c.is_nullable,
                c.column_default,
                c.character_maximum_length,
                c.numeric_precision,
                c.numeric_scale
            FROM information_schema.columns c
            WHERE c.table_schema = 'public' AND c.table_name = $1
            ORDER BY c.ordinal_position
        """
        col_rows = await self.pool.fetch(col_query, table_name)

        # Primary key columns
        pk_query = """
            SELECT a.attname
            FROM pg_index i
            JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
            WHERE i.indrelid = $1::regclass AND i.indisprimary
        """
        try:
            pk_rows = await self.pool.fetch(pk_query, table_name)
            pk_columns = [r["attname"] for r in pk_rows]
        except Exception:
            pk_columns = []

        columns = []
        for row in col_rows:
            native_type = row["udt_name"] or row["data_type"]
            canonical = self.map_native_to_canonical(native_type)
            is_pk = row["column_name"] in pk_columns

            auto_inc = False
            default_val = row["column_default"]
            if default_val and ("nextval(" in str(default_val)):
                auto_inc = True
                default_val = None

            columns.append(ColumnSchema(
                name=row["column_name"],
                canonical_type=canonical,
                native_type=native_type,
                nullable=row["is_nullable"] == "YES",
                primary_key=is_pk,
                default=str(default_val) if default_val is not None else None,
                max_length=row["character_maximum_length"],
                precision=row["numeric_precision"],
                scale=row["numeric_scale"],
                auto_increment=auto_inc,
            ))

        # Indexes
        indexes = await self._get_indexes(table_name)

        # Foreign keys
        foreign_keys = await self._get_foreign_keys(table_name)

        return TableSchema(
            name=table_name,
            schema_name="public",
            columns=columns,
            primary_key=pk_columns,
            indexes=indexes,
            foreign_keys=foreign_keys,
        )

    async def get_row_count(self, table_name: str) -> int:
        row = await self.pool.fetchrow(f'SELECT COUNT(*) as cnt FROM "{table_name}"')
        return row["cnt"] if row else 0

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("postgresql", native_type)

    async def _get_indexes(self, table_name: str) -> list[IndexSchema]:
        query = """
            SELECT
                i.relname as index_name,
                ix.indisunique as is_unique,
                array_agg(a.attname ORDER BY k.n) as columns
            FROM pg_index ix
            JOIN pg_class i ON i.oid = ix.indexrelid
            JOIN pg_class t ON t.oid = ix.indrelid
            JOIN pg_namespace ns ON ns.oid = t.relnamespace
            CROSS JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS k(attnum, n)
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
            WHERE t.relname = $1
              AND ns.nspname = 'public'
              AND NOT ix.indisprimary
            GROUP BY i.relname, ix.indisunique
        """
        rows = await self.pool.fetch(query, table_name)
        return [
            IndexSchema(
                name=r["index_name"],
                columns=list(r["columns"]),
                unique=r["is_unique"],
            )
            for r in rows
        ]

    async def _get_foreign_keys(self, table_name: str) -> list[ForeignKeySchema]:
        query = """
            SELECT
                tc.constraint_name,
                kcu.column_name,
                ccu.table_name AS ref_table,
                ccu.column_name AS ref_column,
                rc.delete_rule,
                rc.update_rule
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            JOIN information_schema.constraint_column_usage ccu
                ON ccu.constraint_name = tc.constraint_name
            JOIN information_schema.referential_constraints rc
                ON rc.constraint_name = tc.constraint_name
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_name = $1
              AND tc.table_schema = 'public'
        """
        rows = await self.pool.fetch(query, table_name)

        fk_map: dict[str, dict] = {}
        for row in rows:
            name = row["constraint_name"]
            if name not in fk_map:
                fk_map[name] = {
                    "columns": [],
                    "ref_table": row["ref_table"],
                    "ref_columns": [],
                    "on_delete": row["delete_rule"],
                    "on_update": row["update_rule"],
                }
            fk_map[name]["columns"].append(row["column_name"])
            fk_map[name]["ref_columns"].append(row["ref_column"])

        return [
            ForeignKeySchema(
                name=name,
                columns=info["columns"],
                ref_table=info["ref_table"],
                ref_columns=info["ref_columns"],
                on_delete=info["on_delete"],
                on_update=info["on_update"],
            )
            for name, info in fk_map.items()
        ]
