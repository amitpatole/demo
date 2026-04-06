"""Migration orchestrator — the central coordinator.

Wires together: adapter registry → introspection → schema translation →
extraction → type coercion → loading, with checkpoint-based resumability.
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional

import structlog

from .adapters.registry import AdapterRegistry
from .core.config import MigrationConfig, TableMappingConfig
from .core.exceptions import DbMigratorError
from .core.types import DatabaseSchema, MigrationResult, TableMigrationResult, TableSchema
from .extraction.extractor import ExtractionCoordinator
from .loading.loader import LoadCoordinator
from .state.checkpoint import CheckpointManager
from .translation.schema_translator import SchemaTranslator
from .translation.type_coercer import TypeCoercer
from .utils.logging import setup_logging

log = structlog.get_logger(__name__)


class MigrationRunner:
    """Runs the full migration pipeline with resumability."""

    def __init__(self, config: MigrationConfig) -> None:
        self.config = config
        self._checkpoint: Optional[CheckpointManager] = None

    async def run(self) -> MigrationResult:
        """Execute the full migration pipeline.

        Pipeline phases:
        1. Resolve adapters from registry
        2. Connect to source and target
        3. Initialize checkpoint (create or resume run)
        4. Introspect source schema
        5. Translate schema for target engine
        6. Create tables in target (if configured)
        7. Migrate data table-by-table with checkpointing
        8. Create indexes and foreign keys
        9. Finalize and return summary
        """
        setup_logging(self.config.log_level)
        start_time = time.monotonic()

        # 1. Resolve adapters
        source_adapter = AdapterRegistry.get(self.config.source.engine)
        target_adapter = AdapterRegistry.get(self.config.target.engine)

        # Create components
        introspector = source_adapter.create_introspector()
        extractor = source_adapter.create_extractor()
        loader = target_adapter.create_loader()

        # 2. Connect
        source_cfg = self.config.source.as_dict()
        target_cfg = self.config.target.as_dict()

        log.info("connecting", source=self.config.source.engine, target=self.config.target.engine)
        await introspector.connect(source_cfg)
        await extractor.connect(source_cfg)
        await loader.connect(target_cfg)

        # 3. Initialize checkpoint
        self._checkpoint = CheckpointManager(self.config.state_db_path)
        await self._checkpoint.open()

        config_hash = CheckpointManager.compute_config_hash(source_cfg)
        run_id = await self._checkpoint.create_or_resume_run(
            config_hash=config_hash,
            source_engine=self.config.source.engine,
            target_engine=self.config.target.engine,
        )
        log.info("migration_run", run_id=run_id)

        result = MigrationResult(run_id=run_id, status="running")

        try:
            # 4. Introspect source schema
            log.info("introspecting_source")
            source_schema = await introspector.get_database_schema(
                include_tables=self.config.include_tables,
                exclude_tables=self.config.exclude_tables,
            )
            log.info("schema_introspected", tables=len(source_schema.tables))

            # Filter to only tables specified in config
            if self.config.tables:
                specified = {tm.source_table for tm in self.config.tables}
                source_schema = DatabaseSchema(
                    tables=[t for t in source_schema.tables if t.name in specified],
                    source_engine=source_schema.source_engine,
                )

            # 5. Translate schema
            translator = SchemaTranslator(
                source_engine=self.config.source.engine,
                target_engine=self.config.target.engine,
                table_mappings=self.config.tables,
            )
            target_schema = translator.translate(source_schema)
            log.info("schema_translated", tables=len(target_schema.tables))

            # 6. Create tables
            if self.config.create_tables:
                for table in target_schema.tables:
                    if self.config.drop_existing:
                        log.info("dropping_table", table=table.name)
                        await loader.drop_table(table.name, if_exists=True)
                    log.info("creating_table", table=table.name)
                    await loader.create_table(table)

            # Register tables in checkpoint
            for src_table, tgt_table in zip(source_schema.tables, target_schema.tables):
                row_count = await introspector.get_row_count(src_table.name)
                await self._checkpoint.init_table(run_id, tgt_table.name, row_count)

            # 7. Migrate data
            pending_tables = await self._checkpoint.get_pending_tables(run_id)
            log.info("migrating_data", pending_tables=len(pending_tables))

            type_coercer = TypeCoercer(
                source_engine=self.config.source.engine,
                target_engine=self.config.target.engine,
            )
            extraction_coord = ExtractionCoordinator(extractor, self.config)
            load_coord = LoadCoordinator(loader, self.config)

            # Build lookup maps
            src_table_map = {t.name: t for t in source_schema.tables}
            tgt_table_map = {t.name: t for t in target_schema.tables}

            # Map target table name → source table name
            tgt_to_src: dict[str, str] = {}
            for src, tgt in zip(source_schema.tables, target_schema.tables):
                tgt_to_src[tgt.name] = src.name

            # Migrate tables (respecting concurrency limit)
            semaphore = asyncio.Semaphore(self.config.max_concurrent_tables)

            async def migrate_one(tgt_table_name: str) -> TableMigrationResult:
                async with semaphore:
                    return await self._migrate_table(
                        run_id=run_id,
                        src_table_name=tgt_to_src.get(tgt_table_name, tgt_table_name),
                        tgt_table_name=tgt_table_name,
                        src_table_map=src_table_map,
                        tgt_table_map=tgt_table_map,
                        extraction_coord=extraction_coord,
                        load_coord=load_coord,
                        type_coercer=type_coercer,
                    )

            tasks = [migrate_one(t) for t in pending_tables]
            table_results = await asyncio.gather(*tasks, return_exceptions=True)

            for tr in table_results:
                if isinstance(tr, Exception):
                    result.tables_failed += 1
                    result.errors.append(str(tr))
                    if self.config.on_error == "stop":
                        break
                elif isinstance(tr, TableMigrationResult):
                    if tr.status == "completed":
                        result.tables_migrated += 1
                        result.total_rows += tr.rows_migrated
                    else:
                        result.tables_failed += 1
                        if tr.error:
                            result.errors.append(tr.error)

            # 8. Create indexes and foreign keys
            if self.config.create_indexes:
                log.info("creating_indexes")
                for table in target_schema.tables:
                    if table.indexes:
                        await loader.create_indexes(table)

            if self.config.create_foreign_keys:
                log.info("creating_foreign_keys")
                for table in target_schema.tables:
                    if table.foreign_keys:
                        await loader.create_foreign_keys(table)

            # 9. Finalize
            if result.tables_failed == 0:
                result.status = "completed"
                await self._checkpoint.mark_run_complete(run_id)
            else:
                result.status = "partial" if result.tables_migrated > 0 else "failed"
                await self._checkpoint.mark_run_failed(run_id)

        except Exception as e:
            result.status = "failed"
            result.errors.append(str(e))
            log.error("migration_failed", error=str(e))
            if self._checkpoint:
                await self._checkpoint.mark_run_failed(run_id)
        finally:
            # Cleanup
            await introspector.close()
            await extractor.close()
            await loader.close()
            if self._checkpoint:
                await self._checkpoint.close()

        result.duration_seconds = time.monotonic() - start_time
        log.info(
            "migration_complete",
            status=result.status,
            tables=result.tables_migrated,
            rows=result.total_rows,
            duration=f"{result.duration_seconds:.1f}s",
        )
        return result

    async def _migrate_table(
        self,
        run_id: str,
        src_table_name: str,
        tgt_table_name: str,
        src_table_map: dict[str, TableSchema],
        tgt_table_map: dict[str, TableSchema],
        extraction_coord: ExtractionCoordinator,
        load_coord: LoadCoordinator,
        type_coercer: TypeCoercer,
    ) -> TableMigrationResult:
        start = time.monotonic()
        tlog = log.bind(table=tgt_table_name)

        src_table = src_table_map.get(src_table_name)
        tgt_table = tgt_table_map.get(tgt_table_name)

        if not src_table or not tgt_table:
            return TableMigrationResult(
                table_name=tgt_table_name,
                status="failed",
                error=f"Table schema not found for {src_table_name}/{tgt_table_name}",
            )

        table_mapping = self.config.get_table_mapping(src_table_name)
        offset = await self._checkpoint.get_table_offset(run_id, tgt_table_name)

        tlog.info("migrating_table", offset=offset)

        try:
            # Extract chunks
            chunks = extraction_coord.extract_table_chunks(
                table=src_table,
                offset=offset,
                table_mapping=table_mapping,
            )

            # Checkpoint callback
            async def on_chunk(
                table_name: str,
                chunk_index: int,
                rows: int,
                offset_start: int,
                offset_end: int,
            ) -> None:
                await self._checkpoint.record_chunk(
                    run_id, table_name, chunk_index, rows, offset_start, offset_end
                )

            # Load
            total = await load_coord.load_table(
                table_schema=tgt_table,
                row_iterator=chunks,
                type_coercer=type_coercer,
                checkpoint_callback=on_chunk,
                start_offset=offset,
                table_mapping=table_mapping,
            )

            await self._checkpoint.mark_table_complete(run_id, tgt_table_name)
            tlog.info("table_complete", rows=total)

            return TableMigrationResult(
                table_name=tgt_table_name,
                status="completed",
                rows_migrated=total,
                duration_seconds=time.monotonic() - start,
            )

        except Exception as e:
            error_msg = f"{type(e).__name__}: {e}"
            tlog.error("table_failed", error=error_msg)
            await self._checkpoint.mark_table_failed(run_id, tgt_table_name, error_msg)
            return TableMigrationResult(
                table_name=tgt_table_name,
                status="failed",
                error=error_msg,
                duration_seconds=time.monotonic() - start,
            )
