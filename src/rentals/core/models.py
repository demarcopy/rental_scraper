"""Modelos canónicos compartidos para vivienda permanente y alquiler vacacional."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class Vertical(str, Enum):
    """Segmento de negocio del alquiler."""

    PERMANENT = "permanent"
    VACATION = "vacation"


_CURRENCY_ALIASES = {
    "$": "UYU",
    "$U": "UYU",
    "UYU": "UYU",
    "PESOS": "UYU",
    "U$S": "USD",
    "US$": "USD",
    "U$D": "USD",
    "USD": "USD",
    "DOLARES": "USD",
    "DÓLARES": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "ARS": "ARS",
    "BRL": "BRL",
    "R$": "BRL",
}


def utc_now_iso() -> str:
    """Devuelve timestamp UTC actual en formato ISO-8601."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_currency(value: str | None) -> str | None:
    """Normaliza símbolos y alias frecuentes a códigos ISO cuando es posible."""
    if value is None:
        return None
    cleaned = value.strip().upper()
    if not cleaned:
        return None
    return _CURRENCY_ALIASES.get(cleaned, cleaned)


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(str(value).split())
    return cleaned or None


def _clean_non_negative_float(value: float | int | None, *, allow_zero: bool = True) -> float | None:
    if value is None:
        return None
    number = float(value)
    if number < 0:
        raise ValueError(f"El valor numérico no puede ser negativo: {value}")
    if not allow_zero and number == 0:
        return None
    return number


def _stable_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


@dataclass(slots=True)
class SearchQuery:
    """Definición de una búsqueda ejecutable contra un conector."""

    name: str
    vertical: Vertical
    source: str
    params: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def __post_init__(self) -> None:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("SearchQuery.name no puede estar vacío")
        self.vertical = Vertical(self.vertical)
        self.source = self.source.strip().lower()
        if not self.source:
            raise ValueError("SearchQuery.source no puede estar vacío")

    @property
    def check_in(self) -> str | None:
        return _clean_optional_str(self.params.get("check_in"))

    @property
    def check_out(self) -> str | None:
        return _clean_optional_str(self.params.get("check_out"))

    @property
    def guests(self) -> int | None:
        raw = self.params.get("guests")
        return int(raw) if raw is not None else None


@dataclass(slots=True)
class PermanentDetails:
    """Campos específicos del alquiler para vivienda permanente."""

    common_expenses_amount: float | None = None
    common_expenses_currency: str | None = None
    guarantees: list[str] = field(default_factory=list)
    min_contract_months: int | None = None

    def __post_init__(self) -> None:
        self.common_expenses_amount = _clean_non_negative_float(self.common_expenses_amount)
        self.common_expenses_currency = normalize_currency(self.common_expenses_currency)
        self.guarantees = [g.strip() for g in self.guarantees if g and g.strip()]
        if self.min_contract_months is not None and self.min_contract_months < 0:
            raise ValueError("min_contract_months no puede ser negativo")


@dataclass(slots=True)
class VacationDetails:
    """Campos específicos del alquiler vacacional o temporal."""

    check_in: str | None = None
    check_out: str | None = None
    guests: int | None = None
    nightly_price: float | None = None
    cleaning_fee: float | None = None
    service_fee: float | None = None
    total_stay_price: float | None = None
    min_nights: int | None = None
    rating: float | None = None
    reviews_count: int | None = None
    cancellation_policy: str | None = None

    def __post_init__(self) -> None:
        self.check_in = _clean_optional_str(self.check_in)
        self.check_out = _clean_optional_str(self.check_out)
        self.nightly_price = _clean_non_negative_float(self.nightly_price)
        self.cleaning_fee = _clean_non_negative_float(self.cleaning_fee)
        self.service_fee = _clean_non_negative_float(self.service_fee)
        self.total_stay_price = _clean_non_negative_float(self.total_stay_price)
        self.cancellation_policy = _clean_optional_str(self.cancellation_policy)
        if self.guests is not None and self.guests <= 0:
            raise ValueError("guests debe ser mayor a cero")
        if self.min_nights is not None and self.min_nights <= 0:
            raise ValueError("min_nights debe ser mayor a cero")
        if self.rating is not None and not (0.0 <= self.rating <= 5.0):
            raise ValueError("rating debe estar entre 0 y 5")
        if self.reviews_count is not None and self.reviews_count < 0:
            raise ValueError("reviews_count no puede ser negativo")


@dataclass(slots=True)
class ListingRecord:
    """Registro canónico normalizado de una publicación de alquiler."""

    source: str
    external_id: str
    vertical: Vertical
    url: str
    title: str | None = None
    description: str | None = None
    country: str | None = None
    city: str | None = None
    neighborhood: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    property_type: str | None = None
    bedrooms: float | None = None
    bathrooms: float | None = None
    area_m2: float | None = None
    currency: str | None = None
    price_amount: float | None = None
    amenities: list[str] = field(default_factory=list)
    permanent: PermanentDetails | None = None
    vacation: VacationDetails | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.source = self.source.strip().lower()
        self.external_id = str(self.external_id).strip()
        self.vertical = Vertical(self.vertical)
        self.url = self.url.strip()

        if not self.source:
            raise ValueError("ListingRecord.source no puede estar vacío")
        if not self.external_id:
            raise ValueError("ListingRecord.external_id no puede estar vacío")
        if not self.url:
            raise ValueError("ListingRecord.url no puede estar vacío")

        self.title = _clean_optional_str(self.title)
        self.description = _clean_optional_str(self.description)
        self.country = _clean_optional_str(self.country)
        self.city = _clean_optional_str(self.city)
        self.neighborhood = _clean_optional_str(self.neighborhood)
        self.address = _clean_optional_str(self.address)
        self.property_type = _clean_optional_str(self.property_type)
        self.currency = normalize_currency(self.currency)
        self.price_amount = _clean_non_negative_float(self.price_amount)
        self.bedrooms = _clean_non_negative_float(self.bedrooms)
        self.bathrooms = _clean_non_negative_float(self.bathrooms)
        self.area_m2 = _clean_non_negative_float(self.area_m2, allow_zero=False)

        if self.latitude is not None and not (-90.0 <= float(self.latitude) <= 90.0):
            raise ValueError(f"Latitud fuera de rango: {self.latitude}")
        if self.longitude is not None and not (-180.0 <= float(self.longitude) <= 180.0):
            raise ValueError(f"Longitud fuera de rango: {self.longitude}")

        # Deduplicar amenidades preservando orden.
        seen: set[str] = set()
        normalized_amenities: list[str] = []
        for item in self.amenities:
            cleaned = _clean_optional_str(item)
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                normalized_amenities.append(cleaned)
        self.amenities = normalized_amenities

        if self.vertical == Vertical.PERMANENT and self.vacation is not None:
            raise ValueError("Un aviso permanent no puede tener detalles vacation")
        if self.vertical == Vertical.VACATION and self.permanent is not None:
            raise ValueError("Un aviso vacation no puede tener detalles permanent")

    def content_hash(self) -> str:
        """Hash determinístico de campos relevantes para detectar cambios reales."""
        payload: dict[str, Any] = {
            "url": self.url,
            "title": self.title,
            "neighborhood": self.neighborhood,
            "property_type": self.property_type,
            "bedrooms": self.bedrooms,
            "bathrooms": self.bathrooms,
            "area_m2": self.area_m2,
            "currency": self.currency,
            "price_amount": self.price_amount,
            "amenities": sorted(a.lower() for a in self.amenities),
        }
        if self.permanent is not None:
            payload["permanent"] = {
                "common_expenses_amount": self.permanent.common_expenses_amount,
                "common_expenses_currency": self.permanent.common_expenses_currency,
                "guarantees": sorted(self.permanent.guarantees),
                "min_contract_months": self.permanent.min_contract_months,
            }
        if self.vacation is not None:
            payload["vacation"] = {
                "check_in": self.vacation.check_in,
                "check_out": self.vacation.check_out,
                "guests": self.vacation.guests,
                "nightly_price": self.vacation.nightly_price,
                "cleaning_fee": self.vacation.cleaning_fee,
                "service_fee": self.vacation.service_fee,
                "total_stay_price": self.vacation.total_stay_price,
                "rating": self.vacation.rating,
                "reviews_count": self.vacation.reviews_count,
            }
        return _stable_hash(payload)


@dataclass(slots=True)
class ListingSummary:
    """Resumen liviano obtenido desde una página de resultados.

    Si el portal ya entrega todos los datos completos en el listado, el conector
    puede poblar ``prefetched_record`` para que el runner evite visitar la ficha.
    """

    source: str
    external_id: str
    vertical: Vertical
    url: str
    title: str | None = None
    currency: str | None = None
    price_amount: float | None = None
    summary_hash: str | None = None
    prefetched_record: ListingRecord | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.source = self.source.strip().lower()
        self.external_id = str(self.external_id).strip()
        self.vertical = Vertical(self.vertical)
        self.url = self.url.strip()
        self.title = _clean_optional_str(self.title)
        self.currency = normalize_currency(self.currency)
        self.price_amount = _clean_non_negative_float(self.price_amount)
        if not self.summary_hash:
            self.summary_hash = _stable_hash(
                {
                    "url": self.url,
                    "title": self.title,
                    "currency": self.currency,
                    "price_amount": self.price_amount,
                }
            )


@dataclass(slots=True)
class ExistingListingState:
    """Estado mínimo leído desde SQLite para decidir si refrescar una ficha."""

    external_id: str
    currency: str | None
    price_amount: float | None
    summary_hash: str | None
    detail_fetched_at: str | None


@dataclass(slots=True)
class ScrapeRunStats:
    """Métricas finales de una ejecución del runner."""

    run_id: int
    search_name: str
    source: str
    vertical: Vertical
    status: str = "completed"
    summaries_found: int = 0
    details_fetched: int = 0
    details_skipped: int = 0
    listings_inserted: int = 0
    listings_updated: int = 0
    snapshots_created: int = 0
    errors_count: int = 0
