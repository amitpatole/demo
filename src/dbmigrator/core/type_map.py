"""Cross-database type mapping registry.

Maps native DB types to/from CanonicalType. Each engine registers its
mappings here. The canonical type acts as a universal intermediate.
"""

from __future__ import annotations

import re
from typing import Optional

from .types import CanonicalType, ColumnSchema

# ──────────────────────────────────────────────────────────
#  Native → Canonical  (per engine)
# ──────────────────────────────────────────────────────────

_NATIVE_TO_CANONICAL: dict[str, dict[str, CanonicalType]] = {
    "postgresql": {
        "boolean": CanonicalType.BOOLEAN,
        "bool": CanonicalType.BOOLEAN,
        "smallint": CanonicalType.INT16,
        "int2": CanonicalType.INT16,
        "integer": CanonicalType.INT32,
        "int": CanonicalType.INT32,
        "int4": CanonicalType.INT32,
        "bigint": CanonicalType.INT64,
        "int8": CanonicalType.INT64,
        "serial": CanonicalType.INT32,
        "bigserial": CanonicalType.INT64,
        "real": CanonicalType.FLOAT32,
        "float4": CanonicalType.FLOAT32,
        "double precision": CanonicalType.FLOAT64,
        "float8": CanonicalType.FLOAT64,
        "numeric": CanonicalType.DECIMAL,
        "decimal": CanonicalType.DECIMAL,
        "money": CanonicalType.DECIMAL,
        "character varying": CanonicalType.STRING,
        "varchar": CanonicalType.STRING,
        "character": CanonicalType.FIXED_STRING,
        "char": CanonicalType.FIXED_STRING,
        "text": CanonicalType.TEXT,
        "bytea": CanonicalType.BINARY,
        "date": CanonicalType.DATE,
        "time": CanonicalType.TIME,
        "time without time zone": CanonicalType.TIME,
        "timestamp": CanonicalType.DATETIME,
        "timestamp without time zone": CanonicalType.DATETIME,
        "timestamp with time zone": CanonicalType.TIMESTAMP,
        "timestamptz": CanonicalType.TIMESTAMP,
        "uuid": CanonicalType.UUID,
        "json": CanonicalType.JSON,
        "jsonb": CanonicalType.JSON,
        "array": CanonicalType.ARRAY,
    },
    "mysql": {
        "tinyint": CanonicalType.BOOLEAN,  # tinyint(1) = bool
        "smallint": CanonicalType.INT16,
        "mediumint": CanonicalType.INT32,
        "int": CanonicalType.INT32,
        "integer": CanonicalType.INT32,
        "bigint": CanonicalType.INT64,
        "float": CanonicalType.FLOAT32,
        "double": CanonicalType.FLOAT64,
        "decimal": CanonicalType.DECIMAL,
        "numeric": CanonicalType.DECIMAL,
        "char": CanonicalType.FIXED_STRING,
        "varchar": CanonicalType.STRING,
        "tinytext": CanonicalType.TEXT,
        "text": CanonicalType.TEXT,
        "mediumtext": CanonicalType.TEXT,
        "longtext": CanonicalType.TEXT,
        "tinyblob": CanonicalType.BINARY,
        "blob": CanonicalType.BINARY,
        "mediumblob": CanonicalType.BINARY,
        "longblob": CanonicalType.BINARY,
        "binary": CanonicalType.BINARY,
        "varbinary": CanonicalType.BINARY,
        "date": CanonicalType.DATE,
        "time": CanonicalType.TIME,
        "datetime": CanonicalType.DATETIME,
        "timestamp": CanonicalType.TIMESTAMP,
        "year": CanonicalType.INT16,
        "json": CanonicalType.JSON,
        "enum": CanonicalType.ENUM,
        "set": CanonicalType.STRING,
    },
    "sqlite": {
        "integer": CanonicalType.INT64,
        "int": CanonicalType.INT32,
        "tinyint": CanonicalType.BOOLEAN,
        "smallint": CanonicalType.INT16,
        "mediumint": CanonicalType.INT32,
        "bigint": CanonicalType.INT64,
        "real": CanonicalType.FLOAT64,
        "float": CanonicalType.FLOAT64,
        "double": CanonicalType.FLOAT64,
        "numeric": CanonicalType.DECIMAL,
        "decimal": CanonicalType.DECIMAL,
        "text": CanonicalType.TEXT,
        "varchar": CanonicalType.STRING,
        "char": CanonicalType.FIXED_STRING,
        "blob": CanonicalType.BINARY,
        "boolean": CanonicalType.BOOLEAN,
        "date": CanonicalType.DATE,
        "datetime": CanonicalType.DATETIME,
        "timestamp": CanonicalType.TIMESTAMP,
    },
    "mongodb": {
        "objectId": CanonicalType.STRING,
        "string": CanonicalType.TEXT,
        "int": CanonicalType.INT32,
        "long": CanonicalType.INT64,
        "double": CanonicalType.FLOAT64,
        "decimal": CanonicalType.DECIMAL,
        "bool": CanonicalType.BOOLEAN,
        "date": CanonicalType.TIMESTAMP,
        "timestamp": CanonicalType.TIMESTAMP,
        "binData": CanonicalType.BINARY,
        "object": CanonicalType.JSON,
        "array": CanonicalType.JSON,
        "null": CanonicalType.TEXT,
        "regex": CanonicalType.STRING,
    },
    "sqlserver": {
        "bit": CanonicalType.BOOLEAN,
        "tinyint": CanonicalType.INT16,
        "smallint": CanonicalType.INT16,
        "int": CanonicalType.INT32,
        "bigint": CanonicalType.INT64,
        "real": CanonicalType.FLOAT32,
        "float": CanonicalType.FLOAT64,
        "decimal": CanonicalType.DECIMAL,
        "numeric": CanonicalType.DECIMAL,
        "money": CanonicalType.DECIMAL,
        "smallmoney": CanonicalType.DECIMAL,
        "char": CanonicalType.FIXED_STRING,
        "varchar": CanonicalType.STRING,
        "nchar": CanonicalType.FIXED_STRING,
        "nvarchar": CanonicalType.STRING,
        "text": CanonicalType.TEXT,
        "ntext": CanonicalType.TEXT,
        "binary": CanonicalType.BINARY,
        "varbinary": CanonicalType.BINARY,
        "image": CanonicalType.BINARY,
        "date": CanonicalType.DATE,
        "time": CanonicalType.TIME,
        "datetime": CanonicalType.DATETIME,
        "datetime2": CanonicalType.DATETIME,
        "smalldatetime": CanonicalType.DATETIME,
        "datetimeoffset": CanonicalType.TIMESTAMP,
        "uniqueidentifier": CanonicalType.UUID,
        "xml": CanonicalType.TEXT,
    },
    "oracle": {
        "number": CanonicalType.DECIMAL,
        "float": CanonicalType.FLOAT64,
        "binary_float": CanonicalType.FLOAT32,
        "binary_double": CanonicalType.FLOAT64,
        "char": CanonicalType.FIXED_STRING,
        "nchar": CanonicalType.FIXED_STRING,
        "varchar2": CanonicalType.STRING,
        "nvarchar2": CanonicalType.STRING,
        "clob": CanonicalType.TEXT,
        "nclob": CanonicalType.TEXT,
        "blob": CanonicalType.BINARY,
        "raw": CanonicalType.BINARY,
        "long raw": CanonicalType.BINARY,
        "date": CanonicalType.DATETIME,
        "timestamp": CanonicalType.DATETIME,
        "timestamp with time zone": CanonicalType.TIMESTAMP,
        "timestamp with local time zone": CanonicalType.TIMESTAMP,
        "xmltype": CanonicalType.TEXT,
    },
}

# ──────────────────────────────────────────────────────────
#  Canonical → Native  (per engine)
# ──────────────────────────────────────────────────────────

_CANONICAL_TO_NATIVE: dict[str, dict[CanonicalType, str]] = {
    "postgresql": {
        CanonicalType.BOOLEAN: "BOOLEAN",
        CanonicalType.INT16: "SMALLINT",
        CanonicalType.INT32: "INTEGER",
        CanonicalType.INT64: "BIGINT",
        CanonicalType.FLOAT32: "REAL",
        CanonicalType.FLOAT64: "DOUBLE PRECISION",
        CanonicalType.DECIMAL: "NUMERIC({precision},{scale})",
        CanonicalType.STRING: "VARCHAR({length})",
        CanonicalType.FIXED_STRING: "CHAR({length})",
        CanonicalType.TEXT: "TEXT",
        CanonicalType.BINARY: "BYTEA",
        CanonicalType.DATE: "DATE",
        CanonicalType.TIME: "TIME",
        CanonicalType.DATETIME: "TIMESTAMP",
        CanonicalType.TIMESTAMP: "TIMESTAMPTZ",
        CanonicalType.UUID: "UUID",
        CanonicalType.JSON: "JSONB",
        CanonicalType.ARRAY: "JSONB",
        CanonicalType.ENUM: "VARCHAR(255)",
    },
    "mysql": {
        CanonicalType.BOOLEAN: "TINYINT(1)",
        CanonicalType.INT16: "SMALLINT",
        CanonicalType.INT32: "INT",
        CanonicalType.INT64: "BIGINT",
        CanonicalType.FLOAT32: "FLOAT",
        CanonicalType.FLOAT64: "DOUBLE",
        CanonicalType.DECIMAL: "DECIMAL({precision},{scale})",
        CanonicalType.STRING: "VARCHAR({length})",
        CanonicalType.FIXED_STRING: "CHAR({length})",
        CanonicalType.TEXT: "TEXT",
        CanonicalType.BINARY: "LONGBLOB",
        CanonicalType.DATE: "DATE",
        CanonicalType.TIME: "TIME",
        CanonicalType.DATETIME: "DATETIME",
        CanonicalType.TIMESTAMP: "TIMESTAMP",
        CanonicalType.UUID: "CHAR(36)",
        CanonicalType.JSON: "JSON",
        CanonicalType.ARRAY: "JSON",
        CanonicalType.ENUM: "VARCHAR(255)",
    },
    "sqlite": {
        CanonicalType.BOOLEAN: "INTEGER",
        CanonicalType.INT16: "INTEGER",
        CanonicalType.INT32: "INTEGER",
        CanonicalType.INT64: "INTEGER",
        CanonicalType.FLOAT32: "REAL",
        CanonicalType.FLOAT64: "REAL",
        CanonicalType.DECIMAL: "REAL",
        CanonicalType.STRING: "TEXT",
        CanonicalType.FIXED_STRING: "TEXT",
        CanonicalType.TEXT: "TEXT",
        CanonicalType.BINARY: "BLOB",
        CanonicalType.DATE: "TEXT",
        CanonicalType.TIME: "TEXT",
        CanonicalType.DATETIME: "TEXT",
        CanonicalType.TIMESTAMP: "TEXT",
        CanonicalType.UUID: "TEXT",
        CanonicalType.JSON: "TEXT",
        CanonicalType.ARRAY: "TEXT",
        CanonicalType.ENUM: "TEXT",
    },
    "mongodb": {
        CanonicalType.BOOLEAN: "bool",
        CanonicalType.INT16: "int",
        CanonicalType.INT32: "int",
        CanonicalType.INT64: "long",
        CanonicalType.FLOAT32: "double",
        CanonicalType.FLOAT64: "double",
        CanonicalType.DECIMAL: "decimal",
        CanonicalType.STRING: "string",
        CanonicalType.FIXED_STRING: "string",
        CanonicalType.TEXT: "string",
        CanonicalType.BINARY: "binData",
        CanonicalType.DATE: "date",
        CanonicalType.TIME: "string",
        CanonicalType.DATETIME: "date",
        CanonicalType.TIMESTAMP: "date",
        CanonicalType.UUID: "string",
        CanonicalType.JSON: "object",
        CanonicalType.ARRAY: "array",
        CanonicalType.ENUM: "string",
    },
    "sqlserver": {
        CanonicalType.BOOLEAN: "BIT",
        CanonicalType.INT16: "SMALLINT",
        CanonicalType.INT32: "INT",
        CanonicalType.INT64: "BIGINT",
        CanonicalType.FLOAT32: "REAL",
        CanonicalType.FLOAT64: "FLOAT",
        CanonicalType.DECIMAL: "DECIMAL({precision},{scale})",
        CanonicalType.STRING: "NVARCHAR({length})",
        CanonicalType.FIXED_STRING: "NCHAR({length})",
        CanonicalType.TEXT: "NVARCHAR(MAX)",
        CanonicalType.BINARY: "VARBINARY(MAX)",
        CanonicalType.DATE: "DATE",
        CanonicalType.TIME: "TIME",
        CanonicalType.DATETIME: "DATETIME2",
        CanonicalType.TIMESTAMP: "DATETIMEOFFSET",
        CanonicalType.UUID: "UNIQUEIDENTIFIER",
        CanonicalType.JSON: "NVARCHAR(MAX)",
        CanonicalType.ARRAY: "NVARCHAR(MAX)",
        CanonicalType.ENUM: "NVARCHAR(255)",
    },
    "oracle": {
        CanonicalType.BOOLEAN: "NUMBER(1)",
        CanonicalType.INT16: "NUMBER(5)",
        CanonicalType.INT32: "NUMBER(10)",
        CanonicalType.INT64: "NUMBER(19)",
        CanonicalType.FLOAT32: "BINARY_FLOAT",
        CanonicalType.FLOAT64: "BINARY_DOUBLE",
        CanonicalType.DECIMAL: "NUMBER({precision},{scale})",
        CanonicalType.STRING: "VARCHAR2({length})",
        CanonicalType.FIXED_STRING: "CHAR({length})",
        CanonicalType.TEXT: "CLOB",
        CanonicalType.BINARY: "BLOB",
        CanonicalType.DATE: "DATE",
        CanonicalType.TIME: "TIMESTAMP",
        CanonicalType.DATETIME: "TIMESTAMP",
        CanonicalType.TIMESTAMP: "TIMESTAMP WITH TIME ZONE",
        CanonicalType.UUID: "VARCHAR2(36)",
        CanonicalType.JSON: "CLOB",
        CanonicalType.ARRAY: "CLOB",
        CanonicalType.ENUM: "VARCHAR2(255)",
    },
}


def _normalize_type_name(native_type: str) -> str:
    """Strip length/precision suffixes: 'varchar(255)' → 'varchar'."""
    return re.sub(r"\(.*\)", "", native_type).strip().lower()


def native_to_canonical(engine: str, native_type: str) -> CanonicalType:
    """Map a native type string to its canonical equivalent."""
    engine = engine.lower()
    mapping = _NATIVE_TO_CANONICAL.get(engine, {})
    normalized = _normalize_type_name(native_type)

    if normalized in mapping:
        return mapping[normalized]

    # Try prefix match (e.g., "character varying" for "character varying(100)")
    for key, ct in mapping.items():
        if normalized.startswith(key):
            return ct

    return CanonicalType.TEXT  # safe fallback


def canonical_to_native(engine: str, column: ColumnSchema) -> str:
    """Map a canonical type to the native type string for the target engine."""
    engine = engine.lower()
    mapping = _CANONICAL_TO_NATIVE.get(engine, {})
    template = mapping.get(column.canonical_type, "TEXT")

    length = column.max_length or 255
    precision = column.precision or 10
    scale = column.scale or 2

    result = template.format(length=length, precision=precision, scale=scale)

    if column.auto_increment:
        auto_map = {
            "postgresql": "SERIAL" if column.canonical_type == CanonicalType.INT32 else "BIGSERIAL",
            "mysql": f"{result} AUTO_INCREMENT",
            "sqlite": f"{result}",  # handled via INTEGER PRIMARY KEY
            "sqlserver": f"{result} IDENTITY(1,1)",
            "oracle": result,  # use sequence/trigger
        }
        result = auto_map.get(engine, result)

    return result
