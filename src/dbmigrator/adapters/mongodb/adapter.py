"""MongoDB adapter facade."""

from __future__ import annotations

from ...core.interfaces import DatabaseAdapter, DataExtractor, DataLoader, SchemaIntrospector
from ..registry import AdapterRegistry
from .extractor import MongoExtractor
from .introspector import MongoIntrospector
from .loader import MongoLoader


@AdapterRegistry.register("mongodb")
class MongoAdapter(DatabaseAdapter):
    engine_name = "mongodb"

    def create_introspector(self) -> SchemaIntrospector:
        return MongoIntrospector()

    def create_extractor(self) -> DataExtractor:
        return MongoExtractor()

    def create_loader(self) -> DataLoader:
        return MongoLoader()
