"""Exception hierarchy for dbmigrator."""

from __future__ import annotations

from typing import Any, Optional


class DbMigratorError(Exception):
    """Base exception for all dbmigrator errors."""


class ConfigurationError(DbMigratorError):
    """Invalid or missing configuration."""


class ConnectionError(DbMigratorError):
    """Failed to connect to a database."""


class SchemaIntrospectionError(DbMigratorError):
    """Failed to read schema from source database."""


class SchemaTranslationError(DbMigratorError):
    """Failed to translate schema between engines."""


class TypeCoercionError(DbMigratorError):
    """Failed to coerce a value between types."""

    def __init__(
        self,
        message: str,
        *,
        table: str = "",
        column: str = "",
        value: Any = None,
        source_type: str = "",
        target_type: str = "",
    ):
        super().__init__(message)
        self.table = table
        self.column = column
        self.value = value
        self.source_type = source_type
        self.target_type = target_type


class DataExtractionError(DbMigratorError):
    """Failed to extract data from source."""


class DataLoadingError(DbMigratorError):
    """Failed to load data into target."""


class CheckpointError(DbMigratorError):
    """Failed to read/write migration state."""


class UnknownEngineError(DbMigratorError):
    """No adapter registered for the requested engine."""
