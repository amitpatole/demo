"""MongoDB schema introspection via document sampling.

MongoDB is schema-less, so we infer schema by sampling documents and
analyzing the most common types per field.
"""

from __future__ import annotations

from typing import Any, Optional

from ...core.interfaces import SchemaIntrospector
from ...core.type_map import native_to_canonical
from ...core.types import (
    CanonicalType,
    ColumnSchema,
    DatabaseSchema,
    TableSchema,
)

# MongoDB $type values → our type names
_BSON_TYPE_MAP = {
    "objectId": "objectId",
    "string": "string",
    "int": "int",
    "long": "long",
    "double": "double",
    "decimal": "decimal",
    "bool": "bool",
    "date": "date",
    "timestamp": "timestamp",
    "binData": "binData",
    "object": "object",
    "array": "array",
    "null": "null",
    "regex": "regex",
}

SAMPLE_SIZE = 1000


class MongoIntrospector(SchemaIntrospector):
    def __init__(self) -> None:
        self._client = None
        self._db = None

    async def connect(self, connection_config: dict[str, Any]) -> None:
        from motor.motor_asyncio import AsyncIOMotorClient

        uri = connection_config.get("uri")
        if uri:
            self._client = AsyncIOMotorClient(uri)
        else:
            host = connection_config.get("host", "localhost")
            port = connection_config.get("port", 27017)
            self._client = AsyncIOMotorClient(host, port)

        db_name = connection_config.get("database", "test")
        self._db = self._client[db_name]

    async def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
            self._db = None

    @property
    def db(self):
        assert self._db is not None
        return self._db

    async def get_database_schema(
        self,
        include_tables: Optional[list[str]] = None,
        exclude_tables: Optional[list[str]] = None,
    ) -> DatabaseSchema:
        collection_names = await self.db.list_collection_names()

        # Filter out system collections
        collection_names = [
            c for c in collection_names if not c.startswith("system.")
        ]

        if include_tables:
            collection_names = [c for c in collection_names if c in include_tables]
        if exclude_tables:
            collection_names = [c for c in collection_names if c not in exclude_tables]

        tables = [
            await self.get_table_schema(name) for name in collection_names
        ]
        return DatabaseSchema(tables=tables, source_engine="mongodb")

    async def get_table_schema(self, table_name: str) -> TableSchema:
        """Infer schema by sampling documents from the collection."""
        collection = self.db[table_name]

        # Sample documents
        pipeline = [{"$sample": {"size": SAMPLE_SIZE}}]
        docs = []
        async for doc in collection.aggregate(pipeline):
            docs.append(doc)

        if not docs:
            return TableSchema(
                name=table_name,
                columns=[
                    ColumnSchema(
                        name="_id",
                        canonical_type=CanonicalType.STRING,
                        native_type="objectId",
                        nullable=False,
                        primary_key=True,
                    )
                ],
                primary_key=["_id"],
            )

        # Analyze field types across all sampled documents
        field_types: dict[str, dict[str, int]] = {}
        field_count: dict[str, int] = {}
        total_docs = len(docs)

        for doc in docs:
            self._analyze_document(doc, field_types, field_count, prefix="")

        # Build columns from analysis
        columns = []
        for field_name, type_counts in sorted(field_types.items()):
            # Skip nested fields (they become JSON)
            if "." in field_name:
                continue

            # Most common type wins
            dominant_type = max(type_counts, key=type_counts.get)
            canonical = self.map_native_to_canonical(dominant_type)

            # Nullable if field is missing in some documents
            appears_in = field_count.get(field_name, 0)
            nullable = appears_in < total_docs

            is_pk = field_name == "_id"

            columns.append(ColumnSchema(
                name=field_name,
                canonical_type=canonical,
                native_type=dominant_type,
                nullable=nullable and not is_pk,
                primary_key=is_pk,
            ))

        pk = ["_id"] if any(c.name == "_id" for c in columns) else []

        return TableSchema(
            name=table_name,
            columns=columns,
            primary_key=pk,
        )

    async def get_row_count(self, table_name: str) -> int:
        return await self.db[table_name].estimated_document_count()

    def map_native_to_canonical(self, native_type: str) -> CanonicalType:
        return native_to_canonical("mongodb", native_type)

    def _analyze_document(
        self,
        doc: dict,
        field_types: dict[str, dict[str, int]],
        field_count: dict[str, int],
        prefix: str,
    ) -> None:
        for key, value in doc.items():
            full_key = f"{prefix}{key}" if not prefix else f"{prefix}.{key}"
            field_count[full_key] = field_count.get(full_key, 0) + 1

            bson_type = self._infer_bson_type(value)
            if full_key not in field_types:
                field_types[full_key] = {}
            field_types[full_key][bson_type] = (
                field_types[full_key].get(bson_type, 0) + 1
            )

            # Recurse into nested documents
            if isinstance(value, dict) and key != "_id":
                self._analyze_document(value, field_types, field_count, full_key)

    @staticmethod
    def _infer_bson_type(value: Any) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int" if -2**31 <= value <= 2**31 - 1 else "long"
        if isinstance(value, float):
            return "double"
        if isinstance(value, str):
            return "string"
        if isinstance(value, bytes):
            return "binData"
        if isinstance(value, list):
            return "array"
        if isinstance(value, dict):
            return "object"
        # datetime, ObjectId, etc.
        type_name = type(value).__name__
        if type_name == "ObjectId":
            return "objectId"
        if type_name in ("datetime", "date"):
            return "date"
        return "string"
