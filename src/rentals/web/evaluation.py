"""Evaluación automática de niveles de optimalidad priorizando estado, luz y valor real."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from statistics import median
from typing import Any

from rentals.core.geo import AvoidCircle, AvoidPolygon, AvoidZonesStore, PointOfInterest, PointsOfInterestStore
from rentals.core.models import normalize_text

USD_TO_UYU = 40.0

AMENITY_PATTERNS: dict[str, tuple[str, str]] = {
    "garage": ("Garaje", r"\b(?:garaje|garage|cochera|estacionamiento)\b"),
    "ac": ("Aire acond.", r"aire acondicionado|\baa\b|split|climatizacion"),
    "terrace": ("Terraza / Balcón", r"\b(?:terraza|balcon)\b"),
    "pets": ("Mascotas", r"(?:acepta mascota|permite mascota|pet friendly|mascotas)"),
    "laundry": ("Lavadero / Laundry", r"\b(?:laundry|lavadero|lavanderia)\b"),
    "security": ("Seguridad / Portería", r"\b(?:seguridad|porteria|vigilancia|cctv|portero)\b"),
    "furnished": ("Amoblado", r"\b(?:amoblado|amueblado|amueblada|equipado|muebles)\b"),
    "grill": ("Parrillero / Barbacoa", r"\b(?:parrillero|barbacoa|parrilla)\b"),
    "brand_new": ("A estrenar", r"a estrenar"),
    "patio": ("Patio", r"\bpatio\b"),
    "gym": ("Gimnasio", r"\b(?:gimnasio|gym)\b"),
}

GUARANTEE_PATTERNS: list[tuple[str, str]] = [
    ("ANDA", r"\banda\b"),
    ("CGN", r"\bcgn\b|contaduria(?:\s+general)?"),
    ("Porto", r"\bporto\b|porto\s+seguro"),
    ("Sura", r"\bsura\b"),
    ("Mapfre", r"\bmapfre\b"),
    ("Sancor", r"\bsancor\b"),
    ("Fideciu", r"\bfideciu\b"),
    ("BHU / Depósito", r"\bbhu\b|deposito\s+(?:en\s+)?bhu|deposito\s+bancario|garantia\s+de\s+deposito"),
    ("Propiedad", r"garantia\s+(?:de\s+)?propiedad|garantia\s+propietaria|propiedad\s+en\s+montevideo"),
    ("Aseguradoras", r"\baseguradora[s]?\b|compania[s]?\s+de\s+seguro[s]?"),
]

POSITIVE_CONDITION_PATTERNS: list[tuple[str, str, float]] = [
    ("A estrenar", r"\ba estrenar\b", 1.8),
    ("Reciclado / renovado", r"\b(?:reciclad[oa]|hech[oa] a nuevo|recien pintad[oa]|renovad[oa]|modern[oa])\b", 1.4),
    ("Buenas terminaciones", r"\b(?:porcelanato|piso flotante|parquet plastificado|mampara|silestone|anafe|campana|horno empotrado)\b", 0.7),
    ("Placares / equipado", r"\b(?:placard|placares|muebles aereos|bajo mesada)\b", 0.5),
]

NEGATIVE_CONDITION_PATTERNS: list[tuple[str, str, float]] = [
    ("Requiere reciclaje / arreglos", r"\b(?:a reciclar|para reciclar|necesita arreglos|a refaccionar)\b", 3.5),
    ("Interior / poca vista", r"\b(?:apto interior|apartamento interior|planta baja interior|sin ventana|pozo de aire)\b", 2.2),
    ("De época / antiguo sin reciclar", r"\b(?:original de epoca|cocina de epoca|bano de epoca|antiguo)\b", 1.6),
    ("Por escalera piso alto", r"por escalera.{0,25}(?:3|4|5|tercer|cuarto|quinto)|(?:3er|4to|5to|tercer|cuarto)\s+piso\s+por\s+escalera", 1.3),
    ("Posible humedad / deterioro", r"\b(?:humedad|deterioro|detalles de pintura)\b", 2.0),
    ("Espacio compartido / pensión", r"\b(?:pension|residencia estudiantil|bano compartido|cocina compartida|habitacion compartida)\b", 3.2),
]

BRIGHTNESS_POSITIVE_PATTERNS: list[tuple[str, float]] = [
    (r"\b(?:muy luminoso|excelente luz|super luminoso|gran luminosidad|mucho sol|sol todo el dia)\b", 1.5),
    (r"\b(?:luminoso|vista despejada|ventanal|ventanales|piso alto)\b", 0.9),
    (r"\b(?:terraza|balcon)\b", 0.6),
]


def evaluate_listings(
    items: list[dict[str, Any]],
    *,
    avoid_store: AvoidZonesStore | None = None,
    poi_store: PointsOfInterestStore | None = None,
    price_history: dict[tuple[str, str], dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Enriquece cada aviso con costo normalizado, puntajes 0–10, garantías, oportunidades, POIs y zonas a evitar."""
    if not items:
        return []

    circles: list[AvoidCircle] = []
    polygons: list[AvoidPolygon] = []
    if avoid_store is not None:
        circles, polygons = avoid_store.load_all()

    pois: list[PointOfInterest] = poi_store.load_all() if poi_store is not None else []
    now_utc = now or datetime.now(timezone.utc)
    history_map = price_history or {}

    enriched = [_compute_economics(item) for item in items]

    seg_totals: dict[tuple[str, float | None], list[float]] = {}
    seg_m2: dict[tuple[str, float | None], list[float]] = {}
    bed_totals: dict[float | None, list[float]] = {}
    bed_m2: dict[float | None, list[float]] = {}
    all_totals: list[float] = []
    all_m2: list[float] = []

    for row in enriched:
        eco = row["_eco"]
        neigh = normalize_text(row.get("neighborhood"))
        beds = row.get("bedrooms")
        if eco["total_uyu"] is not None:
            all_totals.append(eco["total_uyu"])
            bed_totals.setdefault(beds, []).append(eco["total_uyu"])
            if neigh:
                seg_totals.setdefault((neigh, beds), []).append(eco["total_uyu"])
        if eco["cost_m2_uyu"] is not None:
            all_m2.append(eco["cost_m2_uyu"])
            bed_m2.setdefault(beds, []).append(eco["cost_m2_uyu"])
            if neigh:
                seg_m2.setdefault((neigh, beds), []).append(eco["cost_m2_uyu"])

    global_med_total = median(all_totals) if all_totals else None
    global_med_m2 = median(all_m2) if all_m2 else None

    output: list[dict[str, Any]] = []
    for row in enriched:
        eco = row.pop("_eco")
        neigh = normalize_text(row.get("neighborhood"))
        beds = row.get("bedrooms")

        seg_tot_list = seg_totals.get((neigh, beds), [])
        med_total = (
            median(seg_tot_list)
            if len(seg_tot_list) >= 3
            else (
                median(bed_totals.get(beds, []))
                if len(bed_totals.get(beds, [])) >= 3
                else global_med_total
            )
        )
        med_scope = row.get("neighborhood") if len(seg_tot_list) >= 3 else "Montevideo"

        seg_m2_list = seg_m2.get((neigh, beds), [])
        med_m2 = (
            median(seg_m2_list)
            if len(seg_m2_list) >= 3
            else (
                median(bed_m2.get(beds, []))
                if len(bed_m2.get(beds, [])) >= 3
                else global_med_m2
            )
        )

        avoid_hits = (
            avoid_store.evaluate_point(
                row.get("latitude"),
                row.get("longitude"),
                circles=circles,
                polygons=polygons,
            )
            if avoid_store is not None and (circles or polygons)
            else []
        )

        poi_distances = (
            poi_store.compute_distances(row.get("latitude"), row.get("longitude"), pois=pois)
            if poi_store is not None and pois
            else []
        )

        hist = _resolve_cluster_price_history(row, history_map)

        evaluation = _score_listing(
            row,
            eco,
            med_total,
            med_m2,
            med_scope,
            avoid_hits=avoid_hits,
            poi_distances=poi_distances,
            price_hist=hist,
            now_utc=now_utc,
        )
        output.append({**row, "evaluation": evaluation})

    return output


def _compute_economics(item: dict[str, Any]) -> dict[str, Any]:
    price = item.get("price_amount")
    currency = (item.get("currency") or "").upper()
    rent_uyu = _to_uyu(price, currency)

    ce = item.get("common_expenses_amount")
    ce_curr = (item.get("common_expenses_currency") or "UYU").upper()
    ce_informed = ce is not None and float(ce) > 0
    ce_uyu = _to_uyu(ce, ce_curr) if ce_informed else 0.0

    total_uyu = (rent_uyu + ce_uyu) if rent_uyu is not None and ce_uyu is not None else rent_uyu
    area = item.get("area_m2")
    area_val = float(area) if area is not None and float(area) > 0 else None
    cost_m2_uyu = round(total_uyu / area_val, 1) if total_uyu is not None and area_val else None
    ce_ratio = (ce_uyu / rent_uyu) if (ce_informed and rent_uyu and rent_uyu > 0 and ce_uyu is not None) else None

    return {
        **item,
        "_eco": {
            "rent_uyu": rent_uyu,
            "ce_uyu": ce_uyu if ce_informed else None,
            "ce_informed": ce_informed,
            "total_uyu": total_uyu,
            "cost_m2_uyu": cost_m2_uyu,
            "ce_ratio": ce_ratio,
            "area_m2": area_val,
        },
    }


def _score_listing(
    item: dict[str, Any],
    eco: dict[str, Any],
    med_total: float | None,
    med_m2: float | None,
    med_scope: str | None,
    *,
    avoid_hits: list[Any] | None = None,
    poi_distances: list[dict[str, Any]] | None = None,
    price_hist: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    haystack = _build_haystack(item)

    # 1. Estado & Calidad (peso principal para evitar que los más feos suban arriba)
    score_condition, cond_pros, cond_alerts = _score_condition(item, haystack)

    # 2. Luz & Disposición (frente/interior, orientación, piso, luminosidad)
    score_light, light_pros, light_alerts = _score_light(item, haystack)

    # 3. Precio justo vs. barrio (con freno anti-"sospechosamente barato = feo")
    discount_total_pct: float | None = None
    suspiciously_cheap = False
    if eco["total_uyu"] is not None and med_total and med_total > 0:
        discount_total_pct = (med_total - eco["total_uyu"]) / med_total
        clamped = max(-0.40, min(0.35, discount_total_pct))
        raw_price_score = _clamp_10(7.0 + clamped * 9.0)
        if discount_total_pct >= 0.20 and score_condition < 7.2:
            # Si es muy barato pero no tiene señales de buen estado/reciclado, frenamos el score.
            score_price = min(raw_price_score, 6.8)
            suspiciously_cheap = True
        else:
            score_price = raw_price_score
    else:
        score_price = 5.0

    # 4. Precio por m2 (peso moderado)
    discount_m2_pct: float | None = None
    if eco["cost_m2_uyu"] is not None and med_m2 and med_m2 > 0:
        discount_m2_pct = (med_m2 - eco["cost_m2_uyu"]) / med_m2
        clamped_m2 = max(-0.40, min(0.35, discount_m2_pct))
        score_m2 = _clamp_10(6.8 + clamped_m2 * 8.5)
    else:
        score_m2 = 4.8

    # 5. Gastos comunes
    if not eco["ce_informed"]:
        score_expenses = 4.5
    else:
        ratio = eco["ce_ratio"] or 0.0
        if ratio <= 0.11:
            score_expenses = 9.6
        elif ratio <= 0.17:
            score_expenses = 8.4
        elif ratio <= 0.23:
            score_expenses = 6.8
        elif ratio <= 0.29:
            score_expenses = 5.0
        else:
            score_expenses = 3.2

    # 6. Comodidades detectadas
    detected_keys, detected_labels = _detect_amenities(haystack)
    score_amenities = _clamp_10(3.5 + min(len(detected_keys), 6) * 1.08)

    # Ponderación enfocada en calidad real del lugar + precio razonable
    overall_10 = (
        score_condition * 0.30
        + score_price * 0.22
        + score_light * 0.16
        + score_expenses * 0.12
        + score_amenities * 0.12
        + score_m2 * 0.08
    )

    # Si no tiene fotos, penalizamos porque impide verificar estado real.
    images = item.get("images") or []
    has_photos = bool(images or item.get("image_url"))
    if not has_photos:
        overall_10 = max(0.0, overall_10 - 1.0)

    # Penalización geográfica fuerte si el inmueble cae dentro de una zona a evitar.
    hits = avoid_hits or []
    avoid_penalty = hits[0].penalty if hits else 0.0
    if avoid_penalty > 0:
        overall_10 = max(0.0, overall_10 - avoid_penalty * 0.35)

    overall_pct = int(round(overall_10 * 10))
    tier_key, tier_badge, tier_tone = _tier_from_score(overall_pct)

    pros: list[str] = list(cond_pros) + list(light_pros)
    alerts: list[str] = list(cond_alerts) + list(light_alerts)

    if hits:
        top_hit = hits[0]
        detail = f" ({top_hit.motivo})" if top_hit.motivo else ""
        alerts.insert(0, f"🚫 Zona a evitar: {top_hit.nombre}{detail}")

    scope_label = med_scope or "Montevideo"
    if suspiciously_cheap and discount_total_pct is not None:
        alerts.insert(
            0,
            f"{round(discount_total_pct * 100)}% bajo la mediana de {scope_label} sin señales de reciclado/estreno (revisar fotos)",
        )
    elif discount_total_pct is not None:
        pct_int = round(abs(discount_total_pct) * 100)
        if discount_total_pct >= 0.08:
            pros.append(f"{pct_int}% más económico que la mediana de {scope_label}")
        elif discount_total_pct <= -0.15:
            alerts.append(f"{pct_int}% más caro que la mediana de {scope_label}")

    if not eco["ce_informed"]:
        alerts.append("Gastos comunes no informados (confirmar costo real)")
    elif eco["ce_ratio"] is not None:
        pct_ce = round(eco["ce_ratio"] * 100)
        if eco["ce_ratio"] <= 0.13:
            pros.append(f"Gastos comunes bajos ({pct_ce}% del alquiler)")
        elif eco["ce_ratio"] >= 0.25:
            alerts.append(f"Gastos comunes altos ({pct_ce}% del alquiler)")

    if not has_photos:
        alerts.append("Sin fotos en el aviso (difícil evaluar estado)")

    # Garantías aceptadas en Uruguay
    detected_guarantees = _detect_guarantees(item, haystack)

    # Oportunidades: novedad (<= 48h) y baja de precio desde snapshots
    hours_since = _hours_since_iso(item.get("first_seen_at"), now_utc or datetime.now(timezone.utc))
    is_new = hours_since is not None and hours_since <= 48.0

    hist = price_hist or {}
    price_drop_uyu = hist.get("price_drop_uyu")
    price_drop_pct = hist.get("price_drop_pct")
    if price_drop_uyu and price_drop_uyu > 0:
        pct_str = f" (-{price_drop_pct:.0f}%)" if price_drop_pct else ""
        pros.insert(0, f"📉 Bajó $ {int(price_drop_uyu):,}{pct_str}".replace(",", "."))

    pois_list = poi_distances or []
    nearest_poi = pois_list[0] if pois_list else None

    traits = {
        "good_condition": score_condition,
        "bright": score_light,
        "best_price": score_price,
        "good_m2": score_m2,
        "low_expenses": score_expenses,
        "garage": 10.0 if "garage" in detected_keys else 2.0,
        "ac": 10.0 if "ac" in detected_keys else 2.0,
        "terrace": 10.0 if "terrace" in detected_keys else 2.0,
        "pets": 10.0 if "pets" in detected_keys else 3.0,
        "laundry": 10.0 if "laundry" in detected_keys else 3.0,
        "security": 10.0 if "security" in detected_keys else 3.0,
        "furnished": 10.0 if "furnished" in detected_keys else 2.0,
        "grill": 10.0 if "grill" in detected_keys else 3.0,
    }

    return {
        "overall_score": overall_pct,
        "tier": tier_key,
        "tier_badge": tier_badge,
        "tier_tone": tier_tone,
        "total_monthly_uyu": round(eco["total_uyu"]) if eco["total_uyu"] is not None else None,
        "cost_per_m2_uyu": round(eco["cost_m2_uyu"]) if eco["cost_m2_uyu"] is not None else None,
        "discount_total_pct": round(discount_total_pct * 100, 1) if discount_total_pct is not None else None,
        "expenses_pct": round(eco["ce_ratio"] * 100, 1) if eco["ce_ratio"] is not None else None,
        "scores": {
            "estado": score_condition,
            "luz": score_light,
            "precio_barrio": score_price,
            "gastos": score_expenses,
            "comodidades": score_amenities,
            "precio_m2": score_m2,
        },
        "traits": traits,
        "detected_amenities": detected_labels,
        "guarantees": detected_guarantees,
        "is_new": is_new,
        "hours_since_first_seen": round(hours_since, 1) if hours_since is not None else None,
        "price_drop_uyu": price_drop_uyu,
        "price_drop_pct": price_drop_pct,
        "previous_price_amount": hist.get("previous_price_amount"),
        "snapshots_count": int(hist.get("snapshots_count") or 1),
        "poi_distances": pois_list,
        "nearest_poi_m": nearest_poi["distance_m"] if nearest_poi else None,
        "nearest_poi_walk_min": nearest_poi["walk_min"] if nearest_poi else None,
        "nearest_poi_name": nearest_poi["nombre"] if nearest_poi else None,
        "in_avoid_zone": bool(hits),
        "avoid_penalty": round(avoid_penalty, 2),
        "avoid_zones": [h.to_dict() for h in hits],
        "pros": _dedupe_strs(pros)[:3],
        "alerts": _dedupe_strs(alerts)[:3],
    }


def _score_condition(item: dict[str, Any], haystack: str) -> tuple[float, list[str], list[str]]:
    pros: list[str] = []
    alerts: list[str] = []
    cond = normalize_text(item.get("condition"))
    year = item.get("construction_year")

    if any(k in cond for k in ("a estrenar", "en construccion", "nuevo")):
        score = 9.4
        pros.append(f"Estado: {item['condition']}")
    elif any(k in cond for k in ("excelente", "reciclado", "impecable")):
        score = 8.8
        pros.append(f"Estado: {item['condition']}")
    elif "muy buen" in cond:
        score = 7.9
        pros.append(f"Estado: {item['condition']}")
    elif "buen" in cond:
        score = 6.7
    elif "usado" in cond:
        score = 5.8
    elif any(k in cond for k in ("reciclar", "regular", "malo")):
        score = 2.8
        alerts.append(f"Estado declarado: {item['condition']}")
    else:
        score = 5.6

    is_renovated = "reciclad" in haystack or "a estrenar" in haystack or "renovad" in haystack
    if year is not None:
        year_int = int(year)
        if year_int >= 2020:
            score += 1.0
            pros.append(f"Edificio reciente ({year_int})")
        elif year_int >= 2012:
            score += 0.5
        elif year_int < 1980 and not is_renovated:
            score -= 0.9
            alerts.append(f"Edificio antiguo ({year_int}) sin mención de reciclado")

    pos_boost = 0.0
    for label, pattern, weight in POSITIVE_CONDITION_PATTERNS:
        if re.search(pattern, haystack):
            pos_boost += weight
            if weight >= 1.4:
                pros.append(label)
    score += min(pos_boost, 2.4)

    for label, pattern, penalty in NEGATIVE_CONDITION_PATTERNS:
        if re.search(pattern, haystack):
            score -= penalty
            alerts.append(label)

    # Pocas fotos suelen correlacionar con avisos poco cuidados
    images = item.get("images") or []
    if len(images) == 1:
        score -= 0.6
        alerts.append("Solo 1 foto publicada")

    return _clamp_10(score), pros, alerts


def _score_light(item: dict[str, Any], haystack: str) -> tuple[float, list[str], list[str]]:
    pros: list[str] = []
    alerts: list[str] = []
    score = 6.0

    disp = normalize_text(item.get("disposition"))
    if "frente" in disp and "contra" not in disp:
        score += 1.8
        pros.append("Al frente")
    elif "contrafrente" in disp:
        score += 0.4
    elif "lateral" in disp:
        score -= 0.5
    elif "interior" in disp:
        score -= 2.4
        alerts.append("Disposición interior (posible poca luz)")

    orient = normalize_text(item.get("orientation"))
    if "norte" in orient or "noreste" in orient or "noroeste" in orient:
        score += 1.2
        pros.append(f"Orientación {item['orientation']} (buen sol)")
    elif "este" in orient:
        score += 0.7
    elif "oeste" in orient:
        score += 0.4
    elif "sur" in orient:
        score -= 0.4

    floor_raw = normalize_text(item.get("floor"))
    if floor_raw in {"pb", "planta baja", "0"}:
        if "patio" not in haystack and "jardin" not in haystack:
            score -= 0.7
    else:
        match = re.search(r"\d+", floor_raw)
        if match:
            fl = int(match.group(0))
            if fl >= 4:
                score += 0.9
            elif fl >= 2:
                score += 0.4

    text_boost = 0.0
    for pattern, weight in BRIGHTNESS_POSITIVE_PATTERNS:
        if re.search(pattern, haystack):
            text_boost += weight
    score += min(text_boost, 1.8)

    return _clamp_10(score), pros, alerts


def _build_haystack(item: dict[str, Any]) -> str:
    raw_parts = [
        str(item.get("title") or ""),
        str(item.get("description") or ""),
        str(item.get("condition") or ""),
        str(item.get("disposition") or ""),
        " ".join(str(a) for a in (item.get("amenities") or [])),
    ]
    return normalize_text(" ".join(raw_parts))


def _detect_amenities(haystack: str) -> tuple[set[str], list[str]]:
    keys: set[str] = set()
    labels: list[str] = []
    for key, (label, pattern) in AMENITY_PATTERNS.items():
        if re.search(pattern, haystack):
            keys.add(key)
            labels.append(label)
    return keys, labels


def _detect_guarantees(item: dict[str, Any], haystack: str) -> list[str]:
    raw_guarantees = item.get("guarantees") or []
    blob = haystack
    if raw_guarantees:
        blob = f"{blob} {normalize_text(' '.join(str(g) for g in raw_guarantees))}"
    found: list[str] = []
    for label, pattern in GUARANTEE_PATTERNS:
        if re.search(pattern, blob):
            found.append(label)
    return found


def _resolve_cluster_price_history(
    item: dict[str, Any],
    history_map: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    keys: list[tuple[str, str]] = []
    if item.get("source") and item.get("external_id"):
        keys.append((str(item["source"]).lower(), str(item["external_id"])))
    for dup in item.get("duplicates") or []:
        if dup.get("source") and dup.get("external_id"):
            keys.append((str(dup["source"]).lower(), str(dup["external_id"])))

    best: dict[str, Any] = {}
    for k in keys:
        h = history_map.get(k)
        if not h:
            continue
        if not best or (h.get("price_drop_uyu") or 0) > (best.get("price_drop_uyu") or 0):
            best = h
    return best


def _hours_since_iso(iso_str: Any, now_utc: datetime) -> float | None:
    if not iso_str:
        return None
    try:
        raw = str(iso_str).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (now_utc - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        return max(0.0, delta)
    except ValueError:
        return None


def _tier_from_score(score_pct: int) -> tuple[str, str, str]:
    if score_pct >= 80:
        return "optimo", "🥇 Muy óptimo", "high"
    if score_pct >= 68:
        return "bueno", "✓ Buena opción", "good"
    if score_pct >= 54:
        return "aceptable", "⚖️ Aceptable", "mid"
    return "revisar", "⚠️ Revisar", "low"


def _to_uyu(amount: Any, currency: str) -> float | None:
    if amount is None:
        return None
    val = float(amount)
    if currency == "UYU" or currency == "$":
        return val
    if currency == "USD" or currency == "U$S":
        return val * USD_TO_UYU
    return None


def _clamp_10(value: float) -> float:
    return round(max(0.0, min(10.0, value)), 1)


def _dedupe_strs(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for text in items:
        key = text.lower()
        if key not in seen:
            seen.add(key)
            out.append(text)
    return out
