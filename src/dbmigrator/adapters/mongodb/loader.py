"""MongoDB data loader — bulk inserts with upsert support."""

from __future__ import annotations

import json
from typing import Any, Optional

from ...core.interfaces import DataLoader
from ...core.type_map import canonical_to_native
from ...core.types import ColumnSchema, TableSchema


class MongoLoader(DataLoader):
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

        self._db = self._client[connection_config.get("database", "test")]

    async def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
            self._db = None

    async def create_table(self, table_schema: TableSchema) -> None:
        """In MongoDB, collections are created implicitly on first insert.
        We create indexes for the primary key here."""
        collection = self._db[table_schema.name]
        if table_schema.primary_key and table_schema.primary_key != ["_id"]:
            index_fields = [(col, 1) for col in table_schema.primary_key]
            await collection.create_index(index_fields, unique=True)

    async def drop_table(self, table_name: str, if_exists: bool = True) -> None:
        await self._db.drop_collection(table_name)

    async def insert_batch(
        self,
        table_name: str,
        rows: list[dict[str, Any]],
        on_conflict: str = "fail",
        conflict_columns: Optional[list[str]] = None,
    ) -> int:
        if not rows:
            return 0

        collection = self._db[table_name]

        # Try to parse JSON strings back into objects for MongoDB storage
        processed = []
        for row in rows:
            doc = {}
            for k, v in row.items():
                if isinstance(v, str) and v.startswith(("{", "[")):
                    try:
                        doc[k] = json.loads(v)
                    except (json.JSONDecodeError, ValueError):
                        doc[k] = v
                else:
                    doc[k] = v
            processed.append(doc)

        if on_conflict == "upsert" and conflict_columns:
            from pymongo import UpdateOne

            ops = []
            for doc in processed:
                filter_doc = {c: doc[c] for c in conflict_columns if c in doc}
                ops.append(UpdateOne(filter_doc, {"$set": doc}, upsert=True))
            result = await collection.bulk_write(ops, ordered=False)
            return result.upserted_count + result.modified_count
        elif on_conflict == "skip":
            from pymongo import InsertOne

            ops = [InsertOne(doc) for doc in processed]
            try:
                result = await collection.bulk_write(ops, ordered=False)
                return result.inserted_count
            except Exception:
                # Some duplicates skipped
                return len(processed)
        else:
            result = await collection.insert_many(processed, ordered=False)
            return len(result.inserted_ids)

    async def create_indexes(self, table_schema: TableSchema) -> None:
        collection = self._db[table_schema.name]
        for idx in table_schema.indexes:
            index_fields = [(col, 1) for col in idx.columns]
            await collection.create_index(
                index_fields, unique=idx.unique, name=idx.name
            )

    async def create_foreign_keys(self, table_schema: TableSchema) -> None:
        # MongoDB doesn't support foreign key constraints
        pass

    def map_canonical_to_native(self, column: ColumnSchema) -> str:
        return canonical_to_native("mongodb", column)
