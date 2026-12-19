"""Registry of discovery source adapters.

Adapters register under a unique ``adapter_id`` and map to a seeded source
name (``Source.name``). The registry drives the source catalog returned by the
API and lets the discovery engine resolve selected sources by name.
"""

from __future__ import annotations

from dataclasses import replace

from app.core.config import Settings
from app.discovery.apr import APRAdapter
from app.discovery.base import AdapterMetadata, SourceAdapter
from app.discovery.directory import BusinessDirectoryAdapter
from app.discovery.fixture import FixtureAdapter
from app.discovery.osm import OverpassAdapter


class AdapterRegistry:
    """Ordered collection of source adapters keyed by adapter id."""

    def __init__(self) -> None:
        self._adapters: dict[str, SourceAdapter] = {}

    def register(self, adapter: SourceAdapter, *, replace: bool = False) -> None:
        existing = self._adapters.get(adapter.adapter_id)
        if existing is not None and not replace:
            raise ValueError(f"Adapter '{adapter.adapter_id}' is already registered")
        for other in self._adapters.values():
            if (
                other.adapter_id != adapter.adapter_id
                and other.source_name == adapter.source_name
            ):
                raise ValueError(
                    f"Source name '{adapter.source_name}' is already used by adapter "
                    f"'{other.adapter_id}'"
                )
        self._adapters[adapter.adapter_id] = adapter

    def unregister(self, adapter_id: str) -> SourceAdapter | None:
        return self._adapters.pop(adapter_id, None)

    def get(self, adapter_id: str | None) -> SourceAdapter | None:
        if not adapter_id:
            return None
        return self._adapters.get(adapter_id)

    def get_by_source_name(self, source_name: str | None) -> SourceAdapter | None:
        if not source_name:
            return None
        for adapter in self._adapters.values():
            if adapter.source_name == source_name:
                return adapter
        return None

    def id_for_source_name(self, source_name: str | None) -> str | None:
        adapter = self.get_by_source_name(source_name)
        return adapter.adapter_id if adapter is not None else None

    def adapters(self) -> list[SourceAdapter]:
        return list(self._adapters.values())

    def clear(self) -> None:
        self._adapters.clear()

    def metadata(self, settings: Settings) -> list[AdapterMetadata]:
        items: list[AdapterMetadata] = []
        for adapter in self._adapters.values():
            meta = adapter.metadata(settings)
            available = adapter.is_available(settings)
            note = None if available else (adapter.availability_note(settings) or meta.availability_note)
            items.append(replace(meta, is_available=available, availability_note=note))
        return items


def build_default_registry() -> AdapterRegistry:
    registry = AdapterRegistry()
    registry.register(OverpassAdapter())
    registry.register(APRAdapter())
    registry.register(BusinessDirectoryAdapter())
    registry.register(FixtureAdapter())
    return registry


registry = build_default_registry()

__all__ = ["AdapterRegistry", "build_default_registry", "registry"]
