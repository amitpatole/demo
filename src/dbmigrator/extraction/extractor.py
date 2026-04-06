"""Extraction coordinator — manages chunked streaming from source DB."""

from __future__ import annotations

from typing import Any, AsyncIterator, Optional

import structlog

from ..core.config import MigrationConfig, TableMappingConfig
from ..core.interfaces import DataExtractor
from ..core.types import TableSchema

log = structlog.get_logger(__name__)


class ExtractionCoordinator:
    """Orchestrates data extraction from the source database."""

    def __init__(
        self,
        extractor: DataExtractor,
        config: MigrationConfig,
    ) -> None:
        self._extractor = extractor
        self._config = config

    async def extract_table_chunks(
        self,
        table: TableSchema,
        offset: int = 0,
        table_mapping: Optional[TableMappingConfig] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield chunks of rows from a source table.

        Uses ORDER BY primary key for stable pagination when possible,
        falling back to LIMIT/OFFSET.
        """
        columns = [c.name for c in table.columns]
        if table_mapping and table_mapping.exclude_columns:
            columns = [c for c in columns if c not in table_mapping.exclude_columns]

        order_by = table.primary_key if table.primary_key else None
        where_clause = table_mapping.where_filter if table_mapping else None

        log.info(
            "extracting_table",
            table=table.name,
            columns=len(columns),
            offset=offset,
            chunk_size=self._config.chunk_size,
        )

        async for chunk in self._extractor.extract_table(
            table_name=table.name,
            columns=columns,
            chunk_size=self._config.chunk_size,
            offset=offset,
            order_by=order_by,
            where_clause=where_clause,
        ):
            yield chunk
