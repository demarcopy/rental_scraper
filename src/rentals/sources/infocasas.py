"""Conector de InfoCasas para vivienda permanente y alquiler temporal.

Aprovecha ``__NEXT_DATA__ -> props.pageProps.fetchResult.searchFast`` en las páginas
de resultados, que ya incluye fichas completas (precio, gastos comunes, m²,
coordenadas exactas, amenidades y temporadas) para los 21 avisos de cada página.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import date
from html import unescape
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from rentals.core.http import AsyncHttpClient
from rentals.core.models import (
    ListingRecord,
    ListingSummary,
    PermanentDetails,
    SearchQuery,
    VacationDetails,
    Vertical,
    normalize_currency,
)
from rentals.sources.base import SourceAdapter

DEFAULT_ORIGIN = "https://www.infocasas.com.uy"


class InfoCasasAdapter(SourceAdapter):
    """Extractor concurrente para InfoCasas (Uruguay y otros países del portal)."""

    name = "infocasas"
    supported_verticals = frozenset({Vertical.PERMANENT, Vertical.VACATION})

    async def fetch_summaries(
        self,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> list[ListingSummary]:
        base_url = _resolve_base_url(query)
        max_pages = _to_positive_int(query.params.get("max_pages"))

        first_html = await http.get_text(base_url)
        first_items, last_page = parse_listing_page(first_html, query=query, base_url=base_url)

        target_last_page = min(last_page, max_pages) if max_pages else last_page
        summaries = list(first_items)

        if target_last_page <= 1:
            return summaries

        page_urls = [
            f"{base_url.rstrip('/')}/pagina{page_num}"
            for page_num in range(2, target_last_page + 1)
        ]

        async def _fetch_page(page_url: str) -> list[ListingSummary]:
            try:
                html = await http.get_text(page_url)
                items, _ = parse_listing_page(html, query=query, base_url=base_url)
                return items
            except Exception:  # noqa: BLE001 - una página puntual fallida no aborta las demás
                return []

        page_results = await asyncio.gather(*(_fetch_page(url) for url in page_urls))
        for page_items in page_results:
            summaries.extend(page_items)

        return summaries

    async def fetch_detail(
        self,
        summary: ListingSummary,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> ListingRecord:
        if summary.prefetched_record is not None:
            return summary.prefetched_record

        html = await http.get_text(summary.url)
        return parse_detail_page(html, url=summary.url, query=query, fallback_id=summary.external_id)


def parse_listing_page(
    html: str,
    *,
    query: SearchQuery,
    base_url: str,
) -> tuple[list[ListingSummary], int]:
    """Parsea una página de listado de InfoCasas y devuelve ``(summaries, last_page)``."""
    soup = BeautifulSoup(html, "lxml")
    next_data = _extract_next_data(soup)
    page_props = next_data.get("props", {}).get("pageProps", {}) if isinstance(next_data, dict) else {}
    search_fast = page_props.get("fetchResult", {}).get("searchFast", {}) if isinstance(page_props, dict) else {}

    paginator = search_fast.get("paginatorInfo") if isinstance(search_fast, dict) else None
    last_page = _extract_last_page(paginator, soup)

    raw_items = search_fast.get("data") if isinstance(search_fast, dict) else None
    if isinstance(raw_items, list) and raw_items:
        summaries: list[ListingSummary] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            summary = _item_to_summary(item, query=query, base_url=base_url)
            if summary is not None:
                summaries.append(summary)
        return summaries, last_page

    # Respaldo HTML si el portal cambia el nodo searchFast.
    return _fallback_html_summaries(soup, query=query, base_url=base_url), last_page


def parse_detail_page(
    html: str,
    *,
    url: str,
    query: SearchQuery,
    fallback_id: str | None = None,
) -> ListingRecord:
    """Parsea la página individual de un aviso (usado como respaldo si falta prefetched_record)."""
    soup = BeautifulSoup(html, "lxml")
    next_data = _extract_next_data(soup)
    page_props = next_data.get("props", {}).get("pageProps", {}) if isinstance(next_data, dict) else {}

    item = (
        page_props.get("fetchResult", {}).get("property")
        or page_props.get("data")
        or {}
    )
    if not isinstance(item, dict):
        item = {}

    # Algunos templates ponen technicalSheet al nivel de pageProps.
    if "technicalSheet" not in item and isinstance(page_props.get("technicalSheet"), list):
        item = {**item, "technicalSheet": page_props["technicalSheet"]}

    if not item.get("id") and fallback_id:
        item = {**item, "id": fallback_id}
    if not item.get("link"):
        item = {**item, "link": url}

    record = _item_to_record(item, query=query, base_url=url)
    if record is None:
        raise ValueError(f"No se pudo normalizar la ficha de InfoCasas: {url}")
    return record


def _resolve_base_url(query: SearchQuery) -> str:
    explicit = query.params.get("base_url")
    if explicit:
        return str(explicit).strip()

    operation = "alquiler-temporal" if query.vertical == Vertical.VACATION else str(query.params.get("operation", "alquiler"))
    parts = [DEFAULT_ORIGIN, operation, "inmuebles"]
    city = query.params.get("city")
    if city:
        parts.append(str(city).strip().lower())
    bedrooms = query.params.get("bedrooms")
    if bedrooms is not None:
        num = int(bedrooms)
        parts.append("1-dormitorio" if num == 1 else f"{num}-dormitorios")
    return "/".join(parts)


def _extract_next_data(soup: BeautifulSoup) -> dict[str, Any]:
    tag = soup.find("script", {"id": "__NEXT_DATA__"})
    if tag is None or not tag.string:
        return {}
    try:
        parsed = json.loads(tag.string)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_last_page(paginator: Any, soup: BeautifulSoup) -> int:
    if isinstance(paginator, dict):
        last_page = _to_positive_int(paginator.get("lastPage"))
        if last_page:
            return last_page

    page_numbers = [
        int(match.group(1))
        for anchor in soup.find_all("a", href=True)
        for match in [re.search(r"/pagina(\d+)(?:$|[/?#])", anchor.get("href", ""))]
        if match
    ]
    return max(page_numbers) if page_numbers else 1


def _fallback_html_summaries(
    soup: BeautifulSoup,
    *,
    query: SearchQuery,
    base_url: str,
) -> list[ListingSummary]:
    summaries: list[ListingSummary] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href", "").strip()
        if not href.startswith("/"):
            continue
        match = re.search(r"/(\d+)$", href.rstrip("/"))
        if not match:
            continue
        ext_id = match.group(1)
        if ext_id in seen:
            continue
        seen.add(ext_id)
        summaries.append(
            ListingSummary(
                source="infocasas",
                external_id=ext_id,
                vertical=query.vertical,
                url=urljoin(base_url, href),
            )
        )
    return summaries


def _item_to_summary(
    item: dict[str, Any],
    *,
    query: SearchQuery,
    base_url: str,
) -> ListingSummary | None:
    record = _item_to_record(item, query=query, base_url=base_url)
    if record is None:
        return None
    return ListingSummary(
        source=record.source,
        external_id=record.external_id,
        vertical=record.vertical,
        url=record.url,
        title=record.title,
        currency=record.currency,
        price_amount=record.price_amount,
        prefetched_record=record,
    )


def _item_to_record(
    item: dict[str, Any],
    *,
    query: SearchQuery,
    base_url: str,
) -> ListingRecord | None:
    link = str(item.get("link") or "").strip()
    raw_id = item.get("id") or _id_from_url(link)
    if raw_id is None:
        return None

    external_id = str(raw_id).strip()
    url = urljoin(base_url or DEFAULT_ORIGIN, link) if link else f"{DEFAULT_ORIGIN}/propiedad/{external_id}"

    sheet = _normalize_technical_sheet(item.get("technicalSheet"))
    title = _clean_text(item.get("title")) or None
    description = _clean_text(item.get("description")) or None
    combined_text = f"{title or ''} {description or ''}"

    country, city, neighborhood = _extract_locations(item, sheet)
    latitude, longitude = _extract_coordinates(item)
    property_type = _extract_property_type(item, sheet)
    bedrooms = _to_float(item.get("bedrooms") if item.get("bedrooms") is not None else sheet.get("bedrooms"))
    bathrooms = _to_float(item.get("bathrooms") if item.get("bathrooms") is not None else sheet.get("bathrooms"))
    area_m2 = _extract_area_m2(item, sheet, combined_text)
    amenities = _extract_amenities(item, sheet)

    currency, price_amount = _extract_price(item)
    extra: dict[str, Any] = {}
    if item.get("code"):
        extra["code"] = _clean_text(item.get("code"))
    if item.get("price_amount_usd") is not None:
        extra["price_amount_usd"] = _to_float(item.get("price_amount_usd"))
    if isinstance(item.get("owner"), dict) and item["owner"].get("type"):
        extra["owner_type"] = _clean_text(item["owner"].get("type"))
    if item.get("seaDistanceName"):
        extra["sea_distance"] = _clean_text(item.get("seaDistanceName"))

    permanent: PermanentDetails | None = None
    vacation: VacationDetails | None = None

    if query.vertical == Vertical.PERMANENT:
        ce_amount, ce_currency = _extract_common_expenses(item, sheet, combined_text, price_amount, currency)
        guarantees = _extract_guarantees(item, sheet)
        min_contract = _to_positive_int(sheet.get("minimumcontract"))
        permanent = PermanentDetails(
            common_expenses_amount=ce_amount,
            common_expenses_currency=ce_currency,
            guarantees=guarantees,
            min_contract_months=min_contract,
        )
    else:
        vacation, vac_currency, vac_price = _extract_vacation_details(item, query, currency, price_amount)
        if vac_currency:
            currency = vac_currency
        if vac_price is not None:
            price_amount = vac_price
        if isinstance(item.get("price_season"), dict):
            non_null_seasons = {k: v for k, v in item["price_season"].items() if v is not None}
            if non_null_seasons:
                extra["price_season"] = non_null_seasons

    return ListingRecord(
        source="infocasas",
        external_id=external_id,
        vertical=query.vertical,
        url=url,
        title=title,
        description=description,
        country=country,
        city=city,
        neighborhood=neighborhood,
        address=_clean_text(item.get("address")) or None,
        latitude=latitude,
        longitude=longitude,
        property_type=property_type,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        area_m2=area_m2,
        currency=currency,
        price_amount=price_amount,
        amenities=amenities,
        permanent=permanent,
        vacation=vacation,
        extra=extra,
    )


def _normalize_technical_sheet(technical_sheet: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(technical_sheet, list):
        return result
    for entry in technical_sheet:
        if not isinstance(entry, dict):
            continue
        value = _clean_text(entry.get("value"))
        if not value:
            continue
        for key_name in ("field", "text"):
            key = _clean_text(entry.get(key_name)).lower()
            if key:
                result[key] = value
    return result


def _extract_locations(item: dict[str, Any], sheet: dict[str, str]) -> tuple[str | None, str | None, str | None]:
    locations = item.get("locations") if isinstance(item.get("locations"), dict) else {}
    country = _first_location_name(locations.get("country"))
    state = _first_location_name(locations.get("state"))
    city = _first_location_name(locations.get("city")) or state
    neighborhood = (
        _first_location_name(locations.get("neighbourhood"))
        or sheet.get("neighborhood_name")
        or sheet.get("zona")
        or None
    )
    return country, city, neighborhood


def _first_location_name(value: Any) -> str | None:
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            return _clean_text(first.get("name")) or None
    if isinstance(value, dict):
        return _clean_text(value.get("name")) or None
    return None


def _extract_coordinates(item: dict[str, Any]) -> tuple[float | None, float | None]:
    lat = _to_float(item.get("latitude"))
    lon = _to_float(item.get("longitude"))
    if _valid_coords(lat, lon):
        return lat, lon

    locations = item.get("locations") if isinstance(item.get("locations"), dict) else {}
    point = locations.get("location_point")
    if isinstance(point, str):
        match = re.search(r"POINT\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)", point)
        if match:
            lon_wkt = float(match.group(1))
            lat_wkt = float(match.group(2))
            if _valid_coords(lat_wkt, lon_wkt):
                return lat_wkt, lon_wkt

    return None, None


def _valid_coords(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if lat == 0.0 and lon == 0.0:
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def _extract_property_type(item: dict[str, Any], sheet: dict[str, str]) -> str | None:
    candidates = [
        item.get("property_type_name"),
        item.get("property_type"),
        item.get("propertyType"),
        sheet.get("property_type_name"),
        sheet.get("tipo de propiedad"),
    ]
    for cand in candidates:
        if isinstance(cand, dict):
            text = _clean_text(cand.get("name") or cand.get("title") or cand.get("text"))
        else:
            text = _clean_text(cand)
        if text:
            return text
    return None


def _extract_price(item: dict[str, Any]) -> tuple[str | None, float | None]:
    price = item.get("price")
    if isinstance(price, dict) and not price.get("hidePrice"):
        amount = _to_float(price.get("amount"))
        currency_obj = price.get("currency")
        raw_currency = currency_obj.get("name") if isinstance(currency_obj, dict) else item.get("currency")
        currency = normalize_currency(_clean_text(raw_currency) or None)
        if amount is not None and amount > 0:
            return currency, amount
    return None, None


def _extract_common_expenses(
    item: dict[str, Any],
    sheet: dict[str, str],
    combined_text: str,
    rent_amount: float | None,
    rent_currency: str | None,
) -> tuple[float | None, str | None]:
    ce = item.get("commonExpenses")
    if isinstance(ce, dict) and not ce.get("hidePrice"):
        amount = _to_float(ce.get("amount"))
        if amount is not None and amount > 0:
            curr_obj = ce.get("currency")
            raw_curr = curr_obj.get("name") if isinstance(curr_obj, dict) else item.get("commonExpenses_currency")
            return amount, normalize_currency(_clean_text(raw_curr) or "UYU")

    # Respaldo 1: technicalSheet
    sheet_ce = sheet.get("commonexpenses") or sheet.get("gastos comunes")
    if sheet_ce:
        parsed = _parse_money_text(sheet_ce)
        if parsed[0] is not None and parsed[0] > 0:
            return parsed

    # Respaldo 2: diferencia admin_included - amount si es consistente
    price = item.get("price")
    if isinstance(price, dict) and rent_amount is not None:
        admin_inc = _to_float(price.get("admin_included"))
        if admin_inc is not None and admin_inc > rent_amount:
            diff = round(admin_inc - rent_amount, 2)
            if diff > 0:
                return diff, rent_currency or "UYU"

    # Respaldo 3: texto libre
    match = re.search(
        r"gastos?\s+comunes?(?:\s+(?:estimados?|aprox(?:imados?)?))?\s*[:\-]?\s*(U\$S|USD|\$)?\s*([0-9][0-9\.]{2,})",
        combined_text,
        flags=re.IGNORECASE,
    )
    if match:
        curr = normalize_currency(match.group(1) or "$")
        amount = _to_float(match.group(2).replace(".", ""))
        if amount is not None and amount > 0:
            return amount, curr

    return None, None


def _extract_area_m2(item: dict[str, Any], sheet: dict[str, str], combined_text: str) -> float | None:
    for key in ("m2Built", "m2", "m2apto", "m2Terrace", "m2Terrain"):
        val = _to_float(item.get(key))
        if val is not None and val > 0:
            return val

    for key in ("m2built", "m² edificados", "m2terrace", "m² de terraza", "m2terrain", "m² del terreno"):
        raw = sheet.get(key)
        if raw:
            val = _to_float(raw)
            if val is not None and val > 0:
                return val

    for pattern in (
        r"(?:area|área|superficie|m2|m²)[^0-9]{0,20}([0-9]{2,3})(?:[,.][0-9]+)?\s*(?:m2|m²)?",
        r"([0-9]{2,3})(?:[,.][0-9]+)?\s*(?:m2|m²)",
    ):
        match = re.search(pattern, combined_text, flags=re.IGNORECASE)
        if match:
            val = _to_float(match.group(1))
            if val is not None and 10 <= val <= 300:
                return val
    return None


def _extract_amenities(item: dict[str, Any], sheet: dict[str, str]) -> list[str]:
    amenities: list[str] = []
    facilities = item.get("facilities")
    if isinstance(facilities, list):
        for fac in facilities:
            if isinstance(fac, dict):
                name = _clean_text(fac.get("name"))
                if name:
                    amenities.append(name)
            elif isinstance(fac, str) and fac.strip():
                amenities.append(_clean_text(fac))

    garage = _to_float(item.get("garage"))
    if item.get("hasGarage") or (garage is not None and garage > 0):
        amenities.append("Garaje")

    allow_pets = sheet.get("allowpets", "").lower()
    if allow_pets in {"si", "sí", "yes", "true", "1"}:
        amenities.append("Acepta mascotas")

    return amenities


def _extract_guarantees(item: dict[str, Any], sheet: dict[str, str]) -> list[str]:
    raw = item.get("guarantee") or sheet.get("guarantee") or sheet.get("garantías")
    if not raw:
        return []
    if isinstance(raw, list):
        out: list[str] = []
        for elem in raw:
            if isinstance(elem, dict):
                name = _clean_text(elem.get("name") or elem.get("text"))
                if name:
                    out.append(name)
            else:
                text = _clean_text(elem)
                if text:
                    out.append(text)
        return out
    if isinstance(raw, str):
        return [part.strip() for part in re.split(r"[,/|]", raw) if part.strip()]
    return []


def _extract_vacation_details(
    item: dict[str, Any],
    query: SearchQuery,
    base_currency: str | None,
    base_price: float | None,
) -> tuple[VacationDetails, str | None, float | None]:
    guests = _to_positive_int(item.get("guests")) or query.guests
    seasons = item.get("seasons") if isinstance(item.get("seasons"), list) else []
    target_season = _clean_text(query.params.get("season")).lower() or None

    matched_season = _match_season(seasons, target_season, query.check_in, query.check_out)

    temp_curr_obj = item.get("temporal_currency")
    temp_curr = normalize_currency(
        temp_curr_obj.get("name") if isinstance(temp_curr_obj, dict) else None
    )
    currency = temp_curr or base_currency
    nightly_price = _to_float(item.get("temporal_price")) or base_price
    total_stay_price: float | None = None
    min_nights: int | None = None
    check_in = query.check_in
    check_out = query.check_out

    if matched_season is not None:
        rental_data = matched_season.get("rental_data") if isinstance(matched_season.get("rental_data"), dict) else {}
        season_curr_obj = rental_data.get("currency")
        if isinstance(season_curr_obj, dict) and season_curr_obj.get("name"):
            currency = normalize_currency(str(season_curr_obj["name"]))
        season_day = _to_float(matched_season.get("price_day"))
        if season_day is not None and season_day > 0:
            nightly_price = season_day
        season_total = _to_float(rental_data.get("price"))
        if season_total is not None and season_total > 0 and not (check_in and check_out):
            total_stay_price = season_total
        min_nights = _to_positive_int(rental_data.get("minimum_stay"))
        if not check_in:
            check_in = _clean_text(matched_season.get("date_begin")) or None
        if not check_out:
            check_out = _clean_text(matched_season.get("date_end")) or None

    if total_stay_price is None and nightly_price is not None and check_in and check_out:
        nights = _nights_between(check_in, check_out)
        if nights and nights > 0:
            total_stay_price = round(nightly_price * nights, 2)

    details = VacationDetails(
        check_in=check_in,
        check_out=check_out,
        guests=guests,
        nightly_price=nightly_price,
        total_stay_price=total_stay_price,
        min_nights=min_nights,
    )
    return details, currency, nightly_price


def _match_season(
    seasons: list[Any],
    target_slug: str | None,
    check_in: str | None,
    check_out: str | None,
) -> dict[str, Any] | None:
    valid_seasons = [s for s in seasons if isinstance(s, dict)]
    if not valid_seasons:
        return None
    if target_slug:
        for s in valid_seasons:
            if _clean_text(s.get("slug")).lower() == target_slug:
                return s
        for s in valid_seasons:
            if target_slug in _clean_text(s.get("name")).lower():
                return s
    if check_in:
        for s in valid_seasons:
            begin = _clean_text(s.get("date_begin"))
            end = _clean_text(s.get("date_end"))
            if begin and end and begin <= check_in <= end:
                if not check_out or check_out <= end:
                    return s
    return valid_seasons[0]


def _nights_between(check_in: str, check_out: str) -> int | None:
    try:
        start = date.fromisoformat(check_in)
        end = date.fromisoformat(check_out)
        delta = (end - start).days
        return delta if delta > 0 else None
    except ValueError:
        return None


def _parse_money_text(text: str) -> tuple[float | None, str | None]:
    cleaned = _clean_text(text)
    if not cleaned:
        return None, None
    currency = "USD" if "U$S" in cleaned.upper() or "USD" in cleaned.upper() else ("UYU" if "$" in cleaned else None)
    digits = re.sub(r"[^0-9]", "", cleaned)
    if not digits:
        return None, currency
    return float(digits), currency


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = unescape(str(value))
    text = re.sub(r"<\s*br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"-?\d+(?:[.,]\d+)?", text)
    if not match:
        return None
    raw = match.group(0).replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def _to_positive_int(value: Any) -> int | None:
    num = _to_float(value)
    if num is None or num <= 0:
        return None
    return int(num)


def _id_from_url(url: str) -> str | None:
    match = re.search(r"/(\d+)$", url.rstrip("/"))
    return match.group(1) if match else None
