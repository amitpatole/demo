"""Canonical type system and universal schema models.

Every database-specific type maps to/from CanonicalType, reducing N-to-N
mappings to N-to-1 + 1-to-N.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class CanonicalType(Enum):
    """Database-agnostic type system."""

    BOOLEAN = "boolean"
    INT16 = "int16"
    INT32 = "int32"
    INT64 = "int64"
    FLOAT32 = "float32"
    FLOAT64 = "float64"
    DECIMAL = "decimal"
    STRING = "string"
    FIXED_STRING = "fixed_string"
    TEXT = "text"
    BINARY = "binary"
    DATE = "date"
    TIME = "time"
    DATETIME = "datetime"
    TIMESTAMP = "timestamp"
    UUID = "uuid"
    JSON = "json"
    ARRAY = "array"
    ENUM = "enum"


@dataclass(frozen=True)
class ColumnSchema:
    name: str
    canonical_type: CanonicalType
    native_type: str = ""
    nullable: bool = True
    primary_key: bool = False
    default: Optional[str] = None
    max_length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None
    auto_increment: bool = False
    enum_values: Optional[list[str]] = None
    comment: Optional[str] = None


@dataclass(frozen=True)
class IndexSchema:
    name: str
    columns: list[str]
    unique: bool = False
    index_type: str = "btree"


@dataclass(frozen=True)
class ForeignKeySchema:
    name: str
    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"


@dataclass(frozen=True)
class TableSchema:
    name: str
    columns: list[ColumnSchema]
    schema_name: Optional[str] = None
    primary_key: list[str] = field(default_factory=list)
    indexes: list[IndexSchema] = field(default_factory=list)
    foreign_keys: list[ForeignKeySchema] = field(default_factory=list)
    comment: Optional[str] = None


@dataclass(frozen=True)
class DatabaseSchema:
    tables: list[TableSchema]
    source_engine: str


@dataclass
class MigrationResult:
    """Summary returned after a migration run."""

    run_id: str
    status: str  # "completed" | "failed" | "partial"
    tables_migrated: int = 0
    tables_failed: int = 0
    total_rows: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


@dataclass
class TableMigrationResult:
    table_name: str
    status: str
    rows_migrated: int = 0
    duration_seconds: float = 0.0
    error: Optional[str] = None
