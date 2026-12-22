"""Registro centralizado de conectores disponibles."""

from __future__ import annotations

from rentals.sources.base import SourceAdapter
from rentals.sources.casasweb import CasasWebAdapter
from rentals.sources.gallito import GallitoAdapter
from rentals.sources.infocasas import InfoCasasAdapter


class SourceRegistry:
    """Administra el alta y consulta de conectores por nombre."""

    def __init__(self) -> None:
        self._adapters: dict[str, SourceAdapter] = {}

    def register(self, adapter: SourceAdapter) -> None:
        key = adapter.name.strip().lower()
        if not key:
            raise ValueError("El nombre del conector no puede estar vacío")
        self._adapters[key] = adapter

    def get(self, name: str) -> SourceAdapter:
        key = name.strip().lower()
        if key not in self._adapters:
            available = ", ".join(sorted(self._adapters)) or "ninguno"
            raise KeyError(f"Conector '{name}' no registrado. Disponibles: {available}")
        return self._adapters[key]

    def list_sources(self) -> list[SourceAdapter]:
        return [self._adapters[k] for k in sorted(self._adapters)]


def build_default_registry() -> SourceRegistry:
    """Construye el registro con todos los conectores activos del proyecto."""
    registry = SourceRegistry()
    registry.register(InfoCasasAdapter())
    registry.register(GallitoAdapter())
    registry.register(CasasWebAdapter())
    return registry
