"""MySQL adapter facade."""

from __future__ import annotations

from ...core.interfaces import DatabaseAdapter, DataExtractor, DataLoader, SchemaIntrospector
from ..registry import AdapterRegistry
from .extractor import MySQLExtractor
from .introspector import MySQLIntrospector
from .loader import MySQLLoader


@AdapterRegistry.register("mysql")
class MySQLAdapter(DatabaseAdapter):
    engine_name = "mysql"

    def create_introspector(self) -> SchemaIntrospector:
        return MySQLIntrospector()

    def create_extractor(self) -> DataExtractor:
        return MySQLExtractor()

    def create_loader(self) -> DataLoader:
        return MySQLLoader()
