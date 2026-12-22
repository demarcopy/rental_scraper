"""Modelos canónicos de alquileres para vivienda permanente y perfiles de búsqueda."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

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
}


def utc_now_iso() -> str:
    """Devuelve timestamp UTC actual en formato ISO-8601."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_text(value: str | None) -> str:
    """Normaliza texto sin tildes y en minúsculas para comparaciones consistentes."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_marks.lower().split())


def normalize_currency(value: str | None) -> str | None:
    """Normaliza símbolos y alias frecuentes a códigos ISO (UYU, USD, etc.)."""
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


def _clean_str_list(values: list[str] | None) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned_list: list[str] = []
    for item in values:
        cleaned = _clean_optional_str(item)
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            cleaned_list.append(cleaned)
    return cleaned_list


def _clean_url_list(values: list[str] | None, *, limit: int = 12) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned_list: list[str] = []
    for item in values:
        if not item:
            continue
        url = str(item).strip()
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            cleaned_list.append(url)
            if len(cleaned_list) >= limit:
                break
    return cleaned_list


def _stable_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


@dataclass(slots=True)
class SearchFilters:
    """Filtros post-extracción independientes del portal aplicados antes de guardar."""

    cities: list[str] = field(default_factory=list)
    exclude_cities: list[str] = field(default_factory=list)
    neighborhoods: list[str] = field(default_factory=list)
    exclude_neighborhoods: list[str] = field(default_factory=list)
    property_types: list[str] = field(default_factory=list)
    currencies: list[str] = field(default_factory=list)
    min_price_uyu: float | None = None
    max_price_uyu: float | None = None
    usd_to_uyu_rate: float = 40.0
    bedrooms_min: float | None = None
    bedrooms_max: float | None = None
    min_area_m2: float | None = None

    def __post_init__(self) -> None:
        self.cities = _clean_str_list(self.cities)
        self.exclude_cities = _clean_str_list(self.exclude_cities)
        self.neighborhoods = _clean_str_list(self.neighborhoods)
        self.exclude_neighborhoods = _clean_str_list(self.exclude_neighborhoods)
        self.property_types = _clean_str_list(self.property_types)
        self.currencies = [
            curr for raw in _clean_str_list(self.currencies) if (curr := normalize_currency(raw))
        ]
        self.min_price_uyu = _clean_non_negative_float(self.min_price_uyu)
        self.max_price_uyu = _clean_non_negative_float(self.max_price_uyu)
        self.bedrooms_min = _clean_non_negative_float(self.bedrooms_min)
        self.bedrooms_max = _clean_non_negative_float(self.bedrooms_max)
        self.min_area_m2 = _clean_non_negative_float(self.min_area_m2, allow_zero=False)
        if self.usd_to_uyu_rate <= 0:
            raise ValueError("usd_to_uyu_rate debe ser mayor a cero")

    def matches(self, record: ListingRecord) -> bool:
        """Evalúa si un aviso cumple todas las reglas de inclusión/exclusión del perfil."""
        city_norm = normalize_text(record.city)
        if self.cities:
            allowed_cities = {normalize_text(c) for c in self.cities}
            if city_norm not in allowed_cities:
                return False
        if self.exclude_cities and city_norm in {normalize_text(c) for c in self.exclude_cities}:
            return False

        neigh_norm = normalize_text(record.neighborhood)
        if self.neighborhoods:
            allowed_neighs = {normalize_text(n) for n in self.neighborhoods}
            if neigh_norm not in allowed_neighs:
                return False
        if self.exclude_neighborhoods and neigh_norm in {normalize_text(n) for n in self.exclude_neighborhoods}:
            return False

        if self.property_types:
            allowed_types = {normalize_text(t) for t in self.property_types}
            if normalize_text(record.property_type) not in allowed_types:
                return False

        if self.currencies:
            if not record.currency or record.currency.upper() not in self.currencies:
                return False

        if self.min_price_uyu is not None or self.max_price_uyu is not None:
            price_uyu = _price_in_uyu(record.price_amount, record.currency, self.usd_to_uyu_rate)
            if price_uyu is None:
                return False
            if self.min_price_uyu is not None and price_uyu < self.min_price_uyu:
                return False
            if self.max_price_uyu is not None and price_uyu > self.max_price_uyu:
                return False

        if self.bedrooms_min is not None:
            if record.bedrooms is None or record.bedrooms < self.bedrooms_min:
                return False
        if self.bedrooms_max is not None:
            if record.bedrooms is None or record.bedrooms > self.bedrooms_max:
                return False

        if self.min_area_m2 is not None:
            if record.area_m2 is None or record.area_m2 < self.min_area_m2:
                return False

        return True

    def to_dict(self) -> dict[str, Any]:
        """Serializa solo los filtros activos para guardar limpio en YAML/JSON."""
        data: dict[str, Any] = {}
        if self.cities:
            data["cities"] = list(self.cities)
        if self.exclude_cities:
            data["exclude_cities"] = list(self.exclude_cities)
        if self.neighborhoods:
            data["neighborhoods"] = list(self.neighborhoods)
        if self.exclude_neighborhoods:
            data["exclude_neighborhoods"] = list(self.exclude_neighborhoods)
        if self.property_types:
            data["property_types"] = list(self.property_types)
        if self.currencies:
            data["currencies"] = list(self.currencies)
        if self.min_price_uyu is not None:
            data["min_price_uyu"] = self.min_price_uyu
        if self.max_price_uyu is not None:
            data["max_price_uyu"] = self.max_price_uyu
        if self.usd_to_uyu_rate != 40.0:
            data["usd_to_uyu_rate"] = self.usd_to_uyu_rate
        if self.bedrooms_min is not None:
            data["bedrooms_min"] = self.bedrooms_min
        if self.bedrooms_max is not None:
            data["bedrooms_max"] = self.bedrooms_max
        if self.min_area_m2 is not None:
            data["min_area_m2"] = self.min_area_m2
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> SearchFilters:
        if not raw:
            return cls()
        return cls(
            cities=list(raw.get("cities") or []),
            exclude_cities=list(raw.get("exclude_cities") or []),
            neighborhoods=list(raw.get("neighborhoods") or []),
            exclude_neighborhoods=list(raw.get("exclude_neighborhoods") or []),
            property_types=list(raw.get("property_types") or []),
            currencies=list(raw.get("currencies") or []),
            min_price_uyu=raw.get("min_price_uyu"),
            max_price_uyu=raw.get("max_price_uyu"),
            usd_to_uyu_rate=float(raw.get("usd_to_uyu_rate", 40.0)),
            bedrooms_min=raw.get("bedrooms_min"),
            bedrooms_max=raw.get("bedrooms_max"),
            min_area_m2=raw.get("min_area_m2"),
        )


def _price_in_uyu(amount: float | None, currency: str | None, usd_rate: float) -> float | None:
    if amount is None or currency is None:
        return None
    if currency == "UYU":
        return amount
    if currency == "USD":
        return amount * usd_rate
    return None


@dataclass(slots=True)
class SearchQuery:
    """Perfil de búsqueda reutilizable guardado en `configs/searches.yaml`."""

    name: str
    source: str
    params: dict[str, Any] = field(default_factory=dict)
    filters: SearchFilters = field(default_factory=SearchFilters)
    enabled: bool = True

    def __post_init__(self) -> None:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("SearchQuery.name no puede estar vacío")
        self.source = self.source.strip().lower()
        if not self.source:
            raise ValueError("SearchQuery.source no puede estar vacío")
        if isinstance(self.filters, dict):
            self.filters = SearchFilters.from_dict(self.filters)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "source": self.source,
            "enabled": self.enabled,
            "params": dict(self.params),
        }
        filters_dict = self.filters.to_dict()
        if filters_dict:
            out["filters"] = filters_dict
        return out


@dataclass(slots=True)
class ListingRecord:
    """Registro canónico normalizado de un alquiler para vivienda permanente."""

    source: str
    external_id: str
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
    condition: str | None = None
    construction_year: int | None = None
    disposition: str | None = None
    orientation: str | None = None
    floor: str | None = None
    bedrooms: float | None = None
    bathrooms: float | None = None
    area_m2: float | None = None
    currency: str | None = None
    price_amount: float | None = None
    common_expenses_amount: float | None = None
    common_expenses_currency: str | None = None
    guarantees: list[str] = field(default_factory=list)
    min_contract_months: int | None = None
    amenities: list[str] = field(default_factory=list)
    image_url: str | None = None
    images: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.source = self.source.strip().lower()
        self.external_id = str(self.external_id).strip()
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
        self.condition = _clean_optional_str(self.condition)
        self.disposition = _clean_optional_str(self.disposition)
        self.orientation = _clean_optional_str(self.orientation)
        self.floor = _clean_optional_str(self.floor)
        if self.construction_year is not None:
            year = int(self.construction_year)
            self.construction_year = year if 1900 <= year <= 2035 else None
        self.currency = normalize_currency(self.currency)
        self.price_amount = _clean_non_negative_float(self.price_amount)
        self.common_expenses_amount = _clean_non_negative_float(self.common_expenses_amount)
        self.common_expenses_currency = normalize_currency(self.common_expenses_currency)
        self.bedrooms = _clean_non_negative_float(self.bedrooms)
        self.bathrooms = _clean_non_negative_float(self.bathrooms)
        self.area_m2 = _clean_non_negative_float(self.area_m2, allow_zero=False)
        self.guarantees = _clean_str_list(self.guarantees)
        self.amenities = _clean_str_list(self.amenities)
        self.images = _clean_url_list(self.images)
        self.image_url = _clean_optional_str(self.image_url) or (self.images[0] if self.images else None)
        if self.image_url and self.image_url not in self.images:
            self.images = [self.image_url, *self.images]

        if self.min_contract_months is not None and self.min_contract_months < 0:
            raise ValueError("min_contract_months no puede ser negativo")
        if self.latitude is not None and not (-90.0 <= float(self.latitude) <= 90.0):
            raise ValueError(f"Latitud fuera de rango: {self.latitude}")
        if self.longitude is not None and not (-180.0 <= float(self.longitude) <= 180.0):
            raise ValueError(f"Longitud fuera de rango: {self.longitude}")

    def content_hash(self) -> str:
        """Hash determinístico de campos relevantes para detectar cambios reales."""
        payload: dict[str, Any] = {
            "url": self.url,
            "title": self.title,
            "city": self.city,
            "neighborhood": self.neighborhood,
            "property_type": self.property_type,
            "condition": self.condition,
            "construction_year": self.construction_year,
            "disposition": self.disposition,
            "orientation": self.orientation,
            "floor": self.floor,
            "bedrooms": self.bedrooms,
            "bathrooms": self.bathrooms,
            "area_m2": self.area_m2,
            "currency": self.currency,
            "price_amount": self.price_amount,
            "common_expenses_amount": self.common_expenses_amount,
            "common_expenses_currency": self.common_expenses_currency,
            "guarantees": sorted(self.guarantees),
            "min_contract_months": self.min_contract_months,
            "amenities": sorted(a.lower() for a in self.amenities),
        }
        return _stable_hash(payload)


@dataclass(slots=True)
class ListingSummary:
    """Resumen liviano obtenido desde una página de resultados.

    Si el portal ya entrega la ficha completa en el listado, el conector puede
    poblar ``prefetched_record`` para evitar descargas individuales.
    """

    source: str
    external_id: str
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
    status: str = "completed"
    summaries_found: int = 0
    filtered_out: int = 0
    details_fetched: int = 0
    details_skipped: int = 0
    listings_inserted: int = 0
    listings_updated: int = 0
    snapshots_created: int = 0
    errors_count: int = 0
