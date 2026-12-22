"""Motor de deduplicación no destructiva entre portales e inmobiliarias."""

from __future__ import annotations

import math
import re
from typing import Any

from rentals.core.models import normalize_text

_STOPWORDS = frozenset({
    "alquiler", "alquilo", "apartamento", "apto", "casa", "monoambiente",
    "dormitorio", "dormitorios", "montevideo", "en", "de", "del", "la",
    "el", "los", "las", "con", "sin", "por", "para", "un", "una", "y",
    "a", "o", "que", "se", "su", "muy", "excelente", "hermoso", "lindo",
    "ubicacion", "zona", "propiedad", "inmueble", "bano", "banos", "m2",
})


def deduplicate_listings(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Agrupa publicaciones que corresponden al mismo inmueble sin perder fuentes.

    Mantiene todas las filas originales en SQLite y devuelve una lista consolidada
    donde cada ítem principal incorpora:
    - datos faltantes completados desde sus duplicados (ej. gastos comunes, estado, fotos),
    - ``duplicate_count``: cantidad total de avisos agrupados (>= 1),
    - ``sources_present``: lista de portales únicos donde aparece,
    - ``duplicates``: lista de todos los avisos del grupo con su URL y precio.
    """
    n = len(items)
    if n <= 1:
        return [_wrap_single(item) for item in items], {
            "raw_count": n,
            "unique_count": n,
            "duplicates_removed": 0,
            "clusters_merged": 0,
        }

    # Pre-calcular atributos normalizados para comparaciones rápidas O(n^2) en memoria.
    prepped = [_prep_item(item) for item in items]
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(n):
        a = prepped[i]
        for j in range(i + 1, n):
            b = prepped[j]
            if _are_same_property(a, b):
                union(i, j)

    clusters: dict[int, list[dict[str, Any]]] = {}
    for idx, item in enumerate(items):
        root = find(idx)
        clusters.setdefault(root, []).append(item)

    merged_items: list[dict[str, Any]] = []
    clusters_merged = 0
    for group in clusters.values():
        if len(group) == 1:
            merged_items.append(_wrap_single(group[0]))
        else:
            clusters_merged += 1
            merged_items.append(_merge_cluster(group))

    stats = {
        "raw_count": n,
        "unique_count": len(merged_items),
        "duplicates_removed": n - len(merged_items),
        "clusters_merged": clusters_merged,
    }
    return merged_items, stats


def _prep_item(item: dict[str, Any]) -> dict[str, Any]:
    lat = item.get("latitude")
    lon = item.get("longitude")
    price = item.get("price_amount")
    area = item.get("area_m2")
    ce = item.get("common_expenses_amount")
    text = f"{item.get('title') or ''} {item.get('description') or ''}"
    tokens = _tokenize(text)
    return {
        "source": (item.get("source") or "").lower(),
        "currency": (item.get("currency") or "").upper(),
        "price": float(price) if price is not None else None,
        "ce": float(ce) if ce is not None and float(ce) > 0 else None,
        "area": float(area) if area is not None and float(area) > 0 else None,
        "bedrooms": float(item["bedrooms"]) if item.get("bedrooms") is not None else None,
        "property_type": normalize_text(item.get("property_type")),
        "neighborhood": normalize_text(item.get("neighborhood")),
        "floor": _normalize_floor(item.get("floor")),
        "lat": float(lat) if lat is not None else None,
        "lon": float(lon) if lon is not None else None,
        "tokens": tokens,
    }


def _are_same_property(a: dict[str, Any], b: dict[str, Any]) -> bool:
    # Mismos dormitorios y tipo de propiedad si ambos están informados.
    if a["bedrooms"] is not None and b["bedrooms"] is not None and a["bedrooms"] != b["bedrooms"]:
        return False
    if a["property_type"] and b["property_type"] and a["property_type"] != b["property_type"]:
        return False

    # Pisos explícitamente distintos indican unidades diferentes en el mismo edificio.
    if a["floor"] and b["floor"] and a["floor"] != b["floor"]:
        return False

    # Precio comparable (misma moneda y diferencia acotada).
    if not a["currency"] or a["currency"] != b["currency"]:
        return False
    if a["price"] is None or b["price"] is None or a["price"] <= 0 or b["price"] <= 0:
        return False

    price_diff_pct = abs(a["price"] - b["price"]) / max(a["price"], b["price"])
    if price_diff_pct > 0.02:
        return False

    area_diff = abs(a["area"] - b["area"]) if (a["area"] is not None and b["area"] is not None) else None
    if area_diff is not None and area_diff > 2.5:
        return False

    has_coords = a["lat"] is not None and a["lon"] is not None and b["lat"] is not None and b["lon"] is not None
    if has_coords:
        dist_m = _haversine_meters(a["lat"], a["lon"], b["lat"], b["lon"])
        if dist_m > 75.0:
            return False

        # Regla A: misma ubicación (<=45m) + precio casi idéntico (<=1%) + m² prácticamente iguales (<=2m²)
        if dist_m <= 45.0 and price_diff_pct <= 0.01 and area_diff is not None and area_diff <= 2.0:
            return True

        # Regla B: hasta 75m con refuerzo (mismos gastos comunes o texto muy similar)
        same_ce = (
            a["ce"] is not None
            and b["ce"] is not None
            and abs(a["ce"] - b["ce"]) / max(a["ce"], b["ce"]) <= 0.05
        )
        text_sim = _jaccard(a["tokens"], b["tokens"])
        if same_ce and (area_diff is None or area_diff <= 2.0):
            return True
        if text_sim >= 0.42:
            return True
        return False

    # Regla C (respaldo sin coordenadas): mismo barrio, mismo precio, mismos m² y texto muy similar.
    if (
        a["neighborhood"]
        and a["neighborhood"] == b["neighborhood"]
        and price_diff_pct <= 0.01
        and area_diff is not None
        and area_diff <= 1.0
        and _jaccard(a["tokens"], b["tokens"]) >= 0.60
    ):
        return True

    return False


def _wrap_single(item: dict[str, Any]) -> dict[str, Any]:
    return {
        **item,
        "duplicate_count": 1,
        "sources_present": [item.get("source")] if item.get("source") else [],
        "duplicates": [_duplicate_summary(item)],
    }


def _merge_cluster(group: list[dict[str, Any]]) -> dict[str, Any]:
    ranked = sorted(group, key=_richness_rank, reverse=True)
    primary = dict(ranked[0])

    # Completar campos faltantes del aviso principal usando sus duplicados.
    fillable_fields = (
        "common_expenses_amount",
        "common_expenses_currency",
        "area_m2",
        "bathrooms",
        "condition",
        "construction_year",
        "disposition",
        "orientation",
        "floor",
        "address",
        "latitude",
        "longitude",
        "description",
    )
    for sibling in ranked[1:]:
        for field in fillable_fields:
            if not primary.get(field) and sibling.get(field):
                primary[field] = sibling[field]

    # Unificar amenidades, garantías y fotos (priorizando las del aviso principal).
    primary["amenities"] = _merge_str_lists(item.get("amenities") for item in ranked)
    primary["guarantees"] = _merge_str_lists(item.get("guarantees") for item in ranked)

    merged_images = _merge_url_lists(
        (item.get("images") or ([item["image_url"]] if item.get("image_url") else []))
        for item in ranked
    )
    primary["images"] = merged_images
    primary["image_url"] = primary.get("image_url") or (merged_images[0] if merged_images else None)

    sources_present = sorted({str(item.get("source")) for item in ranked if item.get("source")})
    duplicates = [_duplicate_summary(item) for item in ranked]

    primary["duplicate_count"] = len(ranked)
    primary["sources_present"] = sources_present
    primary["duplicates"] = duplicates
    return primary


def _richness_rank(item: dict[str, Any]) -> tuple[int, int, int, float]:
    """Puntúa qué aviso del grupo conviene mostrar como principal."""
    images = item.get("images") or ([item["image_url"]] if item.get("image_url") else [])
    completeness = sum([
        2 if item.get("common_expenses_amount") else 0,
        2 if item.get("condition") else 0,
        1 if item.get("construction_year") else 0,
        1 if item.get("disposition") else 0,
        1 if item.get("orientation") else 0,
        1 if item.get("floor") else 0,
        1 if item.get("area_m2") else 0,
        1 if item.get("latitude") is not None else 0,
    ])
    desc_len = len(str(item.get("description") or ""))
    price = float(item.get("price_amount") or 1e12)
    return (min(len(images), 12), completeness, desc_len, -price)


def _duplicate_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": item.get("source"),
        "external_id": item.get("external_id"),
        "url": item.get("url"),
        "title": item.get("title"),
        "currency": item.get("currency"),
        "price_amount": item.get("price_amount"),
        "common_expenses_amount": item.get("common_expenses_amount"),
    }


def _merge_str_lists(lists: Any) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for lst in lists:
        if not lst:
            continue
        for val in lst:
            norm = normalize_text(str(val))
            if norm and norm not in seen:
                seen.add(norm)
                out.append(str(val))
    return out


def _merge_url_lists(lists: Any, *, limit: int = 12) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for lst in lists:
        if not lst:
            continue
        for url in lst:
            if not isinstance(url, str):
                continue
            clean = url.strip()
            if clean.startswith(("http://", "https://")) and clean not in seen:
                seen.add(clean)
                out.append(clean)
                if len(out) >= limit:
                    return out
    return out


def _tokenize(text: str) -> frozenset[str]:
    norm = normalize_text(text)
    words = re.findall(r"[a-z0-9]{3,}", norm)
    return frozenset(w for w in words if w not in _STOPWORDS)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / len(a | b)


def _normalize_floor(raw: Any) -> str:
    if raw is None:
        return ""
    norm = normalize_text(str(raw))
    if norm in {"pb", "planta baja", "0"}:
        return "0"
    match = re.search(r"\d+", norm)
    return match.group(0) if match else ""


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(min(1.0, h)))
