"""SQLite adapter — bundles introspector, extractor, and loader."""

from __future__ import annotations

from ...core.interfaces import DatabaseAdapter, DataExtractor, DataLoader, SchemaIntrospector
from ..registry import AdapterRegistry
from .extractor import SQLiteExtractor
from .introspector import SQLiteIntrospector
from .loader import SQLiteLoader


@AdapterRegistry.register("sqlite")
class SQLiteAdapter(DatabaseAdapter):
    engine_name = "sqlite"

    def create_introspector(self) -> SchemaIntrospector:
        return SQLiteIntrospector()

    def create_extractor(self) -> DataExtractor:
        return SQLiteExtractor()

    def create_loader(self) -> DataLoader:
        return SQLiteLoader()
