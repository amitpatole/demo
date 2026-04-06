"""Configuration models and YAML loader with environment variable interpolation."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .exceptions import ConfigurationError

_ENV_VAR_PATTERN = re.compile(r"\$\{(\w+)(?::([^}]*))?\}")


def _interpolate_env(value: Any) -> Any:
    """Replace ${VAR} or ${VAR:default} in string values."""
    if not isinstance(value, str):
        return value

    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        default = match.group(2)
        result = os.environ.get(var_name, default)
        if result is None:
            raise ConfigurationError(
                f"Environment variable '{var_name}' is not set and has no default"
            )
        return result

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _interpolate_recursive(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _interpolate_recursive(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_interpolate_recursive(v) for v in obj]
    return _interpolate_env(obj)


# --- Default ports per engine ---
DEFAULT_PORTS: dict[str, int] = {
    "postgresql": 5432,
    "mysql": 3306,
    "mongodb": 27017,
    "sqlserver": 1433,
    "oracle": 1521,
}


@dataclass
class ConnectionConfig:
    engine: str
    host: str = "localhost"
    port: Optional[int] = None
    database: str = ""
    username: Optional[str] = None
    password: Optional[str] = None
    uri: Optional[str] = None
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.engine = self.engine.lower()
        if self.port is None:
            self.port = DEFAULT_PORTS.get(self.engine)

    def as_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "username": self.username,
            "password": self.password,
            "uri": self.uri,
            **self.options,
        }


@dataclass
class TableMappingConfig:
    source_table: str
    target_table: Optional[str] = None
    column_mappings: dict[str, str] = field(default_factory=dict)
    exclude_columns: list[str] = field(default_factory=list)
    where_filter: Optional[str] = None
    on_conflict: str = "fail"
    conflict_columns: Optional[list[str]] = None

    def effective_target_table(self) -> str:
        return self.target_table or self.source_table


@dataclass
class MigrationConfig:
    source: ConnectionConfig
    target: ConnectionConfig
    tables: Optional[list[TableMappingConfig]] = None
    include_tables: Optional[list[str]] = None
    exclude_tables: Optional[list[str]] = None
    chunk_size: int = 10_000
    max_concurrent_tables: int = 4
    create_tables: bool = True
    drop_existing: bool = False
    create_indexes: bool = True
    create_foreign_keys: bool = True
    state_db_path: str = ".dbmigrator_state.sqlite"
    log_level: str = "INFO"
    on_error: str = "stop"  # "stop" | "skip_table" | "skip_row"

    def get_table_mapping(self, source_table: str) -> Optional[TableMappingConfig]:
        if not self.tables:
            return None
        for tm in self.tables:
            if tm.source_table == source_table:
                return tm
        return None

    @classmethod
    def from_yaml(cls, path: str | Path) -> MigrationConfig:
        path = Path(path)
        if not path.exists():
            raise ConfigurationError(f"Config file not found: {path}")

        with open(path) as f:
            raw = yaml.safe_load(f)

        if not isinstance(raw, dict):
            raise ConfigurationError("Config file must be a YAML mapping")

        raw = _interpolate_recursive(raw)

        try:
            source = ConnectionConfig(**raw.get("source", {}))
            target = ConnectionConfig(**raw.get("target", {}))
        except TypeError as e:
            raise ConfigurationError(f"Invalid connection config: {e}") from e

        tables = None
        if "tables" in raw:
            tables = [
                TableMappingConfig(**t) if isinstance(t, dict) else t
                for t in raw["tables"]
            ]

        return cls(
            source=source,
            target=target,
            tables=tables,
            include_tables=raw.get("include_tables"),
            exclude_tables=raw.get("exclude_tables"),
            chunk_size=raw.get("chunk_size", 10_000),
            max_concurrent_tables=raw.get("max_concurrent_tables", 4),
            create_tables=raw.get("create_tables", True),
            drop_existing=raw.get("drop_existing", False),
            create_indexes=raw.get("create_indexes", True),
            create_foreign_keys=raw.get("create_foreign_keys", True),
            state_db_path=raw.get("state_db_path", ".dbmigrator_state.sqlite"),
            log_level=raw.get("log_level", "INFO"),
            on_error=raw.get("on_error", "stop"),
        )
