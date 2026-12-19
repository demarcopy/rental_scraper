"""Contrato base que debe implementar cada conector de portal."""

from __future__ import annotations

from abc import ABC, abstractmethod

from rentals.core.http import AsyncHttpClient
from rentals.core.models import ListingRecord, ListingSummary, SearchQuery, Vertical


class SourceAdapter(ABC):
    """Interfaz común para extraer publicaciones desde cualquier fuente."""

    name: str
    supported_verticals: frozenset[Vertical]

    def supports(self, vertical: Vertical) -> bool:
        return vertical in self.supported_verticals

    @abstractmethod
    async def fetch_summaries(
        self,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> list[ListingSummary]:
        """Obtiene la lista de avisos candidatos desde el listado o API de búsqueda."""

    @abstractmethod
    async def fetch_detail(
        self,
        summary: ListingSummary,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> ListingRecord:
        """Descarga y normaliza la ficha completa de un aviso individual."""
