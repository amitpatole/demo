"""Loading coordinator — manages batch inserts into the target DB."""

from __future__ import annotations

from typing import Any, AsyncIterator, Awaitable, Callable, Optional

import structlog

from ..core.config import MigrationConfig, TableMappingConfig
from ..core.interfaces import DataLoader
from ..core.types import ColumnSchema, TableSchema
from ..translation.type_coercer import TypeCoercer

log = structlog.get_logger(__name__)


class LoadCoordinator:
    """Manages batch loading of data into the target database."""

    def __init__(
        self,
        loader: DataLoader,
        config: MigrationConfig,
    ) -> None:
        self._loader = loader
        self._config = config

    async def load_table(
        self,
        table_schema: TableSchema,
        row_iterator: AsyncIterator[list[dict[str, Any]]],
        type_coercer: TypeCoercer,
        checkpoint_callback: Callable[[str, int, int, int, int], Awaitable[None]],
        start_offset: int = 0,
        table_mapping: Optional[TableMappingConfig] = None,
    ) -> int:
        """Load data from an async chunk iterator into the target table.

        checkpoint_callback(table_name, chunk_index, rows, offset_start, offset_end)
        is called after each successful batch for resumability.
        """
        total_loaded = 0
        chunk_index = 0
        current_offset = start_offset

        on_conflict = "fail"
        conflict_columns = None
        if table_mapping:
            on_conflict = table_mapping.on_conflict
            conflict_columns = table_mapping.conflict_columns

        target_columns = table_schema.columns

        async for chunk in row_iterator:
            if not chunk:
                continue

            # Apply column renames if mapping exists
            if table_mapping and table_mapping.column_mappings:
                renamed_chunk = []
                for row in chunk:
                    renamed = {}
                    for k, v in row.items():
                        new_key = table_mapping.column_mappings.get(k, k)
                        renamed[new_key] = v
                    renamed_chunk.append(renamed)
                chunk = renamed_chunk

            # Coerce types
            coerced_chunk = [
                type_coercer.coerce_row(row, target_columns, table_schema.name)
                for row in chunk
            ]

            rows_written = await self._loader.insert_batch(
                table_name=table_schema.name,
                rows=coerced_chunk,
                on_conflict=on_conflict,
                conflict_columns=conflict_columns,
            )

            total_loaded += rows_written
            offset_end = current_offset + len(chunk)

            await checkpoint_callback(
                table_schema.name,
                chunk_index,
                rows_written,
                current_offset,
                offset_end,
            )

            current_offset = offset_end
            chunk_index += 1

            log.info(
                "chunk_loaded",
                table=table_schema.name,
                chunk=chunk_index,
                rows=rows_written,
                total=total_loaded,
            )

        return total_loaded
