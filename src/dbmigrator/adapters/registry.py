"""Plugin registry for database adapters.

Adapters register via the @AdapterRegistry.register decorator or via
setuptools entry_points (group: "dbmigrator.adapters").
"""

from __future__ import annotations

from typing import Type

from ..core.exceptions import UnknownEngineError
from ..core.interfaces import DatabaseAdapter


class AdapterRegistry:
    _adapters: dict[str, Type[DatabaseAdapter]] = {}

    @classmethod
    def register(cls, engine_name: str):
        """Decorator to register an adapter class.

        Usage:
            @AdapterRegistry.register("postgresql")
            class PostgresAdapter(DatabaseAdapter):
                ...
        """
        def decorator(adapter_cls: Type[DatabaseAdapter]):
            cls._adapters[engine_name.lower()] = adapter_cls
            return adapter_cls
        return decorator

    @classmethod
    def get(cls, engine_name: str) -> DatabaseAdapter:
        key = engine_name.lower()
        if key not in cls._adapters:
            cls._discover_entrypoints()
        if key not in cls._adapters:
            raise UnknownEngineError(
                f"No adapter registered for engine '{engine_name}'. "
                f"Available: {cls.list_engines()}"
            )
        return cls._adapters[key]()

    @classmethod
    def get_class(cls, engine_name: str) -> Type[DatabaseAdapter]:
        key = engine_name.lower()
        if key not in cls._adapters:
            cls._discover_entrypoints()
        if key not in cls._adapters:
            raise UnknownEngineError(
                f"No adapter registered for engine '{engine_name}'. "
                f"Available: {cls.list_engines()}"
            )
        return cls._adapters[key]

    @classmethod
    def _discover_entrypoints(cls) -> None:
        try:
            from importlib.metadata import entry_points

            eps = entry_points(group="dbmigrator.adapters")
            for ep in eps:
                if ep.name not in cls._adapters:
                    try:
                        adapter_cls = ep.load()
                        cls._adapters[ep.name] = adapter_cls
                    except Exception:
                        pass  # optional dependency not installed
        except Exception:
            pass

    @classmethod
    def list_engines(cls) -> list[str]:
        cls._discover_entrypoints()
        return sorted(cls._adapters.keys())

    @classmethod
    def is_registered(cls, engine_name: str) -> bool:
        return engine_name.lower() in cls._adapters
