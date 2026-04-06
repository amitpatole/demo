"""SQLite DDL for migration state tracking."""

MIGRATION_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS migration_runs (
    run_id TEXT PRIMARY KEY,
    config_hash TEXT NOT NULL,
    source_engine TEXT NOT NULL,
    target_engine TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'running'
);
"""

TABLE_PROGRESS_DDL = """
CREATE TABLE IF NOT EXISTS table_progress (
    run_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    total_rows INTEGER,
    migrated_rows INTEGER DEFAULT 0,
    last_checkpoint_offset INTEGER DEFAULT 0,
    last_checkpoint_pk TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT,
    started_at TEXT,
    finished_at TEXT,
    PRIMARY KEY (run_id, table_name),
    FOREIGN KEY (run_id) REFERENCES migration_runs(run_id)
);
"""

CHUNK_LOG_DDL = """
CREATE TABLE IF NOT EXISTS chunk_log (
    run_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    rows_in_chunk INTEGER NOT NULL,
    offset_start INTEGER NOT NULL,
    offset_end INTEGER NOT NULL,
    committed_at TEXT NOT NULL,
    PRIMARY KEY (run_id, table_name, chunk_index)
);
"""

ALL_DDL = [MIGRATION_RUNS_DDL, TABLE_PROGRESS_DDL, CHUNK_LOG_DDL]
