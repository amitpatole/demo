"""CLI interface for dbmigrator."""

from __future__ import annotations

import asyncio
import json
import sys

import click

from .adapters.registry import AdapterRegistry
from .core.config import MigrationConfig


@click.group()
@click.version_option(package_name="dbmigrator")
def cli() -> None:
    """dbmigrator — Self-migrating database connector for any-to-any DB migration."""


@cli.command()
@click.option("--config", "-c", required=True, type=click.Path(exists=True), help="Migration config YAML")
@click.option("--dry-run", is_flag=True, help="Introspect and translate schema without writing data")
def migrate(config: str, dry_run: bool) -> None:
    """Run a database migration."""
    cfg = MigrationConfig.from_yaml(config)

    if dry_run:
        click.echo("Dry-run mode: introspecting and translating schema only.")
        asyncio.run(_dry_run(cfg))
    else:
        result = asyncio.run(_run_migration(cfg))
        click.echo(f"\nMigration {result.status}")
        click.echo(f"  Run ID:    {result.run_id}")
        click.echo(f"  Tables:    {result.tables_migrated} migrated, {result.tables_failed} failed")
        click.echo(f"  Rows:      {result.total_rows}")
        click.echo(f"  Duration:  {result.duration_seconds:.1f}s")
        if result.errors:
            click.echo(f"  Errors:")
            for err in result.errors:
                click.echo(f"    - {err}")
        sys.exit(0 if result.status == "completed" else 1)


@cli.command()
@click.option("--config", "-c", required=True, type=click.Path(exists=True))
def inspect(config: str) -> None:
    """Introspect source database and print schema as JSON."""
    cfg = MigrationConfig.from_yaml(config)
    schema = asyncio.run(_introspect(cfg))

    output = {
        "source_engine": schema.source_engine,
        "tables": [
            {
                "name": t.name,
                "columns": [
                    {
                        "name": c.name,
                        "type": c.canonical_type.value,
                        "native_type": c.native_type,
                        "nullable": c.nullable,
                        "primary_key": c.primary_key,
                        "auto_increment": c.auto_increment,
                    }
                    for c in t.columns
                ],
                "primary_key": t.primary_key,
                "indexes": [
                    {"name": i.name, "columns": i.columns, "unique": i.unique}
                    for i in t.indexes
                ],
                "foreign_keys": [
                    {
                        "name": fk.name,
                        "columns": fk.columns,
                        "ref_table": fk.ref_table,
                        "ref_columns": fk.ref_columns,
                    }
                    for fk in t.foreign_keys
                ],
            }
            for t in schema.tables
        ],
    }
    click.echo(json.dumps(output, indent=2))


@cli.command("list-engines")
def list_engines() -> None:
    """List all registered database adapters."""
    # Force-import built-in adapters to trigger registration
    _import_builtin_adapters()
    engines = AdapterRegistry.list_engines()
    click.echo("Available database engines:")
    for engine in engines:
        click.echo(f"  - {engine}")


@cli.command()
@click.option("--state-db", default=".dbmigrator_state.sqlite", help="Path to state DB")
def status(state_db: str) -> None:
    """Show migration run status from the state database."""
    asyncio.run(_show_status(state_db))


async def _run_migration(cfg: MigrationConfig):
    _import_builtin_adapters()
    from .runner import MigrationRunner

    runner = MigrationRunner(cfg)
    return await runner.run()


async def _dry_run(cfg: MigrationConfig):
    _import_builtin_adapters()
    schema = await _introspect(cfg)

    from .translation.schema_translator import SchemaTranslator

    translator = SchemaTranslator(
        source_engine=cfg.source.engine,
        target_engine=cfg.target.engine,
        table_mappings=cfg.tables,
    )
    target_schema = translator.translate(schema)

    click.echo(f"\nSource: {cfg.source.engine} ({len(schema.tables)} tables)")
    click.echo(f"Target: {cfg.target.engine}")
    click.echo("\nSchema translation preview:")
    for src, tgt in zip(schema.tables, target_schema.tables):
        click.echo(f"\n  {src.name} → {tgt.name}")
        for sc, tc in zip(src.columns, tgt.columns):
            click.echo(f"    {sc.name} ({sc.native_type}) → {tc.name} ({tc.native_type})")


async def _introspect(cfg: MigrationConfig):
    _import_builtin_adapters()
    adapter = AdapterRegistry.get(cfg.source.engine)
    introspector = adapter.create_introspector()
    await introspector.connect(cfg.source.as_dict())
    try:
        return await introspector.get_database_schema(
            include_tables=cfg.include_tables,
            exclude_tables=cfg.exclude_tables,
        )
    finally:
        await introspector.close()


async def _show_status(state_db_path: str):
    from .state.checkpoint import CheckpointManager

    mgr = CheckpointManager(state_db_path)
    await mgr.open()
    try:
        cursor = await mgr.db.execute(
            "SELECT run_id, source_engine, target_engine, status, started_at, finished_at "
            "FROM migration_runs ORDER BY started_at DESC LIMIT 10"
        )
        runs = await cursor.fetchall()
        if not runs:
            click.echo("No migration runs found.")
            return

        for run in runs:
            run_id, src, tgt, status, started, finished = run
            click.echo(f"\nRun {run_id}: {src} → {tgt}  [{status}]")
            click.echo(f"  Started: {started}")
            if finished:
                click.echo(f"  Finished: {finished}")

            summary = await mgr.get_run_summary(run_id)
            for t in summary["tables"]:
                tname, tstatus, migrated, total, error = t
                pct = f"{migrated}/{total}" if total else f"{migrated}/?"
                line = f"    {tname}: {tstatus} ({pct} rows)"
                if error:
                    line += f" ERROR: {error}"
                click.echo(line)
    finally:
        await mgr.close()


def _import_builtin_adapters():
    """Import built-in adapters to trigger @AdapterRegistry.register."""
    try:
        import dbmigrator.adapters.sqlite.adapter  # noqa: F401
    except ImportError:
        pass
    try:
        import dbmigrator.adapters.postgresql.adapter  # noqa: F401
    except ImportError:
        pass
    try:
        import dbmigrator.adapters.mysql.adapter  # noqa: F401
    except ImportError:
        pass
    try:
        import dbmigrator.adapters.mongodb.adapter  # noqa: F401
    except ImportError:
        pass
    try:
        import dbmigrator.adapters.sqlserver.adapter  # noqa: F401
    except ImportError:
        pass
    try:
        import dbmigrator.adapters.oracle.adapter  # noqa: F401
    except ImportError:
        pass
