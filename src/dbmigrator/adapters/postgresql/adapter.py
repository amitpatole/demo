"""PostgreSQL adapter facade."""

from __future__ import annotations

from ...core.interfaces import DatabaseAdapter, DataExtractor, DataLoader, SchemaIntrospector
from ..registry import AdapterRegistry
from .extractor import PostgresExtractor
from .introspector import PostgresIntrospector
from .loader import PostgresLoader


@AdapterRegistry.register("postgresql")
class PostgresAdapter(DatabaseAdapter):
    engine_name = "postgresql"

    def create_introspector(self) -> SchemaIntrospector:
        return PostgresIntrospector()

    def create_extractor(self) -> DataExtractor:
        return PostgresExtractor()

    def create_loader(self) -> DataLoader:
        return PostgresLoader()
