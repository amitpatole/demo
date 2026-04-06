"""Value-level type coercion between source and target engines.

Handles the actual data transformation: converting Python values from
source-engine representation to target-engine representation.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from ..core.exceptions import TypeCoercionError
from ..core.types import CanonicalType, ColumnSchema


class TypeCoercer:
    """Converts cell values between source and target representations."""

    def __init__(self, source_engine: str, target_engine: str) -> None:
        self.source_engine = source_engine.lower()
        self.target_engine = target_engine.lower()

    def coerce_row(
        self,
        row: dict[str, Any],
        columns: list[ColumnSchema],
        table_name: str = "",
    ) -> dict[str, Any]:
        result = {}
        for col in columns:
            if col.name not in row:
                continue
            value = row[col.name]
            if value is None:
                result[col.name] = None
                continue
            try:
                result[col.name] = self.coerce_value(
                    value, col.canonical_type
                )
            except Exception as e:
                raise TypeCoercionError(
                    f"Failed to coerce {col.name}: {e}",
                    table=table_name,
                    column=col.name,
                    value=value,
                    source_type=self.source_engine,
                    target_type=self.target_engine,
                ) from e
        return result

    def coerce_value(self, value: Any, canonical_type: CanonicalType) -> Any:
        if value is None:
            return None

        coercion = _COERCIONS.get(canonical_type)
        if coercion:
            return coercion(value, self.target_engine)
        return value


def _coerce_boolean(value: Any, target_engine: str) -> Any:
    if isinstance(value, bool):
        b = value
    elif isinstance(value, (int, float)):
        b = bool(value)
    elif isinstance(value, str):
        b = value.lower() in ("true", "1", "yes", "t")
    else:
        b = bool(value)

    if target_engine == "mysql":
        return 1 if b else 0
    if target_engine == "sqlite":
        return 1 if b else 0
    if target_engine == "oracle":
        return 1 if b else 0
    return b


def _coerce_int(value: Any, target_engine: str) -> int:
    if isinstance(value, bool):
        return int(value)
    return int(value)


def _coerce_float(value: Any, target_engine: str) -> float:
    return float(value)


def _coerce_decimal(value: Any, target_engine: str) -> Any:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _coerce_string(value: Any, target_engine: str) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


def _coerce_text(value: Any, target_engine: str) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


def _coerce_date(value: Any, target_engine: str) -> Any:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    return value


def _coerce_time(value: Any, target_engine: str) -> Any:
    if isinstance(value, time):
        return value
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, str):
        return time.fromisoformat(value)
    return value


def _coerce_datetime(value: Any, target_engine: str) -> Any:
    if isinstance(value, datetime):
        if target_engine == "mysql":
            return value.replace(tzinfo=None)  # MySQL DATETIME is naive
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


def _coerce_timestamp(value: Any, target_engine: str) -> Any:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


def _coerce_uuid(value: Any, target_engine: str) -> Any:
    if target_engine in ("mysql", "sqlite", "oracle"):
        return str(value)  # store as CHAR(36)/TEXT
    if isinstance(value, str):
        return value
    if isinstance(value, UUID):
        return str(value)
    return str(value)


def _coerce_json(value: Any, target_engine: str) -> Any:
    if target_engine in ("sqlite", "sqlserver", "oracle"):
        if isinstance(value, str):
            return value
        return json.dumps(value, default=str)
    if target_engine == "mongodb":
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, ValueError):
                return value
        return value
    # PostgreSQL, MySQL — native JSON support
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str)


def _coerce_binary(value: Any, target_engine: str) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


_COERCIONS: dict[CanonicalType, Any] = {
    CanonicalType.BOOLEAN: _coerce_boolean,
    CanonicalType.INT16: _coerce_int,
    CanonicalType.INT32: _coerce_int,
    CanonicalType.INT64: _coerce_int,
    CanonicalType.FLOAT32: _coerce_float,
    CanonicalType.FLOAT64: _coerce_float,
    CanonicalType.DECIMAL: _coerce_decimal,
    CanonicalType.STRING: _coerce_string,
    CanonicalType.FIXED_STRING: _coerce_string,
    CanonicalType.TEXT: _coerce_text,
    CanonicalType.BINARY: _coerce_binary,
    CanonicalType.DATE: _coerce_date,
    CanonicalType.TIME: _coerce_time,
    CanonicalType.DATETIME: _coerce_datetime,
    CanonicalType.TIMESTAMP: _coerce_timestamp,
    CanonicalType.UUID: _coerce_uuid,
    CanonicalType.JSON: _coerce_json,
    CanonicalType.ARRAY: _coerce_json,
    CanonicalType.ENUM: _coerce_string,
}
