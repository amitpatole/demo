"""MongoDB data extractor — streams documents as dicts."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Optional

from bson import ObjectId

from ...core.interfaces import DataExtractor


def _serialize_doc(doc: dict) -> dict[str, Any]:
    """Convert MongoDB-specific types to JSON-safe Python types."""
    result = {}
    for key, value in doc.items():
        if isinstance(value, ObjectId):
            result[key] = str(value)
        elif isinstance(value, dict):
            result[key] = json.dumps(_serialize_doc(value), default=str)
        elif isinstance(value, list):
            result[key] = json.dumps(value, default=str)
        elif isinstance(value, bytes):
            result[key] = value
        else:
            result[key] = value
    return result


class MongoExtractor(DataExtractor):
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

    async def extract_table(
        self,
        table_name: str,
        columns: list[str],
        chunk_size: int = 10_000,
        offset: int = 0,
        order_by: Optional[list[str]] = None,
        where_clause: Optional[str] = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        collection = self._db[table_name]

        # Projection: only fetch requested columns
        projection = {col: 1 for col in columns}
        if "_id" not in columns:
            projection["_id"] = 0

        # Build filter
        query_filter = {}
        if where_clause:
            # Expect JSON filter string for MongoDB
            try:
                query_filter = json.loads(where_clause)
            except (json.JSONDecodeError, ValueError):
                pass

        # Sort
        sort_spec = None
        if order_by:
            sort_spec = [(col, 1) for col in order_by]
        else:
            sort_spec = [("_id", 1)]

        cursor = collection.find(query_filter, projection)
        if sort_spec:
            cursor = cursor.sort(sort_spec)
        cursor = cursor.skip(offset)

        chunk: list[dict[str, Any]] = []
        async for doc in cursor:
            chunk.append(_serialize_doc(doc))
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []

        if chunk:
            yield chunk
