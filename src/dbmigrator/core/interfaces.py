"""Abstract base classes defining the adapter contract.

Every database adapter implements these interfaces. The canonical type system
in types.py serves as the bridge between heterogeneous databases.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Optional

from .types import CanonicalType, ColumnSchema, DatabaseSchema, TableSchema


class SchemaIntrospector(ABC):
    """Reads schema metadata from a live database."""

    @abstractmethod
    async def connect(self, connection_config: dict[str, Any]) -> None:
        ...

    @abstractmethod
    async def close(self) -> None:
        ...

    @abstractmethod
    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        ...

    @abstractmethod
    async def get_table_schema(self, table_name: str) -> TableSchema:
        ...

    @abstractmethod
    async def get_row_count(self, table_name: str) -> int:
        ...

    @abstractmethod
    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        ...


class DataExtractor(ABC):
    """Streams rows out of a source database in chunks."""

    @abstractmethod
    async def connect(self, connection_config: dict[str, Any]) -> None:
        ...

    @abstractmethod
    async def close(self) -> None:
        ...

    @abstractmethod
    async def extract_table(
        self,
        table_name: str,
        columns: list[str],
        chunk_size: int = 10_000,
        offset: int = 0,
        order_by: Optional[list[str]] = None,
        where_clause: Optional[str] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        ...


class DataLoader(ABC):
    """Writes rows into a target database in batches."""

    @abstractmethod
    async def connect(self, connection_config: dict[str, Any]) -> None:
        ...

    @abstractmethod
    async def close(self) -> None:
        ...

    @abstractmethod
    async def create_table(self, table_schema: TableSchema) -> None:
        ...

    @abstractmethod
    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        ...

    @abstractmethod
    async def insert_batch(
        self,
        table_name: str,
        rows: list[dict[str, Any]],
        on_conflict: str = "fail",
        conflict_columns: Optional[list[str]] = None,
    ) -> int:
        """Insert rows and return count of rows written."""
        ...

    @abstractmethod
    async def create_indexes(self, table_schema: TableSchema) -> None:
        ...

    @abstractmethod
    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        ...

    @abstractmethod
    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        ...


class DatabaseAdapter(ABC):
    """Facade bundling introspector + extractor + loader for one engine.

    This is what the plugin registry stores. Each adapter self-registers
    via @AdapterRegistry.register("engine_name").
    """

    engine_name: str

    @abstractmethod
    def create_introspector(self) -> SchemaIntrospector:
        ...

    @abstractmethod
    def create_extractor(self) -> DataExtractor:
        ...

    @abstractmethod
    def create_loader(self) -> DataLoader:
        ...
