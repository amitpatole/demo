"""Schema translation engine.

Converts a DatabaseSchema from source to target by using the canonical
type system as an intermediate representation.
"""

from __future__ import annotations

from typing import Optional

from ..core.config import TableMappingConfig
from ..core.type_map import canonical_to_native, native_to_canonical
from ..core.types import (
    ColumnSchema,
    DatabaseSchema,
    ForeignKeySchema,
    IndexSchema,
    TableSchema,
)


class SchemaTranslator:
    """Translates a full DatabaseSchema from source engine to target engine."""

    def __init__(
        self,
        source_engine: str,
        target_engine: str,
        table_mappings: Optional[list[TableMappingConfig]] = None,
    ) -> None:
        self.source_engine = source_engine.lower()
        self.target_engine = target_engine.lower()
        self._mappings: dict[str, TableMappingConfig] = {}
        if table_mappings:
            for tm in table_mappings:
                self._mappings[tm.source_table] = tm

    def translate(self, schema: DatabaseSchema) -> DatabaseSchema:
        translated_tables = [
            self.translate_table(t) for t in schema.tables
        ]
        return DatabaseSchema(
            tables=translated_tables,
            source_engine=self.target_engine,
        )

    def translate_table(self, table: TableSchema) -> TableSchema:
        mapping = self._mappings.get(table.name)
        target_name = mapping.effective_target_table() if mapping else table.name

        col_renames = mapping.column_mappings if mapping else {}
        exclude_cols = set(mapping.exclude_columns) if mapping else set()

        translated_cols = []
        pk_rename_map: dict[str, str] = {}

        for col in table.columns:
            if col.name in exclude_cols:
                continue

            target_col_name = col_renames.get(col.name, col.name)
            pk_rename_map[col.name] = target_col_name

            # Re-derive canonical type from source native type
            canonical = native_to_canonical(self.source_engine, col.native_type) \
                if col.native_type else col.canonical_type

            # Build new column with target native type
            new_col = ColumnSchema(
                name=target_col_name,
                canonical_type=canonical,
                native_type=canonical_to_native(
                    self.target_engine,
                    ColumnSchema(
                        name=target_col_name,
                        canonical_type=canonical,
                        max_length=col.max_length,
                        precision=col.precision,
                        scale=col.scale,
                        auto_increment=col.auto_increment,
                    ),
                ),
                nullable=col.nullable,
                primary_key=col.primary_key,
                default=col.default,
                max_length=col.max_length,
                precision=col.precision,
                scale=col.scale,
                auto_increment=col.auto_increment,
                enum_values=col.enum_values,
                comment=col.comment,
            )
            translated_cols.append(new_col)

        # Translate PK column names
        translated_pk = [
            pk_rename_map.get(pk, pk)
            for pk in table.primary_key
            if pk not in exclude_cols
        ]

        # Translate index column names
        translated_indexes = [
            IndexSchema(
                name=idx.name,
                columns=[pk_rename_map.get(c, c) for c in idx.columns if c not in exclude_cols],
                unique=idx.unique,
                index_type=idx.index_type,
            )
            for idx in table.indexes
            if any(c not in exclude_cols for c in idx.columns)
        ]

        # Translate FK column names
        translated_fks = [
            ForeignKeySchema(
                name=fk.name,
                columns=[pk_rename_map.get(c, c) for c in fk.columns],
                ref_table=fk.ref_table,
                ref_columns=fk.ref_columns,
                on_delete=fk.on_delete,
                on_update=fk.on_update,
            )
            for fk in table.foreign_keys
            if all(c not in exclude_cols for c in fk.columns)
        ]

        return TableSchema(
            name=target_name,
            schema_name=table.schema_name,
            columns=translated_cols,
            primary_key=translated_pk,
            indexes=translated_indexes,
            foreign_keys=translated_fks,
            comment=table.comment,
        )
