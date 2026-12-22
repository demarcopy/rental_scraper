"""Conector de Gallito Luis (gallito.com.uy) para alquileres en Montevideo.

Estrategia en dos pasos (aprovechando el orquestador incremental):
1. Listado (`fetch_summaries`): lee el bloque ``application/ld+json`` ``ItemList``
   (39 avisos por página con URL, título y precio) y paginación ``?pag=N``.
2. Ficha (`fetch_detail`): descarga concurrentemente solo avisos nuevos o con
   cambio de precio, combinando el ``RealEstateListing`` JSON-LD (fotos, coords,
   m², dormitorios, baños) con los bloques estructurados HTML (estado, año,
   piso, orientación, gastos comunes, amenidades y descripción).
"""

from __future__ import annotations

import asyncio
import json
import re
from html import unescape
from typing import Any
from urllib.parse import urlencode, urljoin, urlparse, urlunparse, parse_qs

from bs4 import BeautifulSoup

from rentals.core.http import AsyncHttpClient
from rentals.core.models import (
    ListingRecord,
    ListingSummary,
    SearchQuery,
    normalize_currency,
    normalize_text,
)
from rentals.sources.base import SourceAdapter

DEFAULT_ORIGIN = "https://www.gallito.com.uy"

_PROPERTY_TYPE_SLUGS = {
    "apartamento": "apartamentos",
    "apartamentos": "apartamentos",
    "casa": "casas",
    "casas": "casas",
    "inmueble": "inmuebles",
    "inmuebles": "inmuebles",
    "todos": "inmuebles",
}


class GallitoAdapter(SourceAdapter):
    """Extractor concurrente para Gallito Luis (vivienda permanente)."""

    name = "gallito"

    async def fetch_summaries(
        self,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> list[ListingSummary]:
        base_url = resolve_base_url(query)
        max_pages = _to_positive_int(query.params.get("max_pages"))

        first_html = await http.get_text(base_url)
        first_items, last_page = parse_listing_page(first_html, base_url=base_url)

        target_last_page = min(last_page, max_pages) if max_pages else last_page
        summaries = list(first_items)

        if target_last_page <= 1:
            return summaries

        page_urls = [_with_page_param(base_url, page_num) for page_num in range(2, target_last_page + 1)]

        async def _fetch_page(page_url: str) -> list[ListingSummary]:
            try:
                html = await http.get_text(page_url)
                items, _ = parse_listing_page(html, base_url=base_url)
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
        html = await http.get_text(summary.url)
        return parse_detail_page(html, url=summary.url, fallback_id=summary.external_id)


def resolve_base_url(query: SearchQuery) -> str:
    """Construye la URL filtrada de Gallito Luis a partir de los parámetros del perfil."""
    explicit = query.params.get("base_url")
    if explicit:
        return str(explicit).strip()

    prop_raw = normalize_text(str(query.params.get("property_type") or "apartamentos"))
    prop_slug = _PROPERTY_TYPE_SLUGS.get(prop_raw, "apartamentos")
    city_slug = _slugify(str(query.params.get("city") or "montevideo"))

    if prop_slug == "inmuebles":
        parts = [DEFAULT_ORIGIN, "inmuebles", "alquiler", city_slug]
    else:
        parts = [DEFAULT_ORIGIN, "inmuebles", prop_slug, "alquiler", city_slug]

    neighborhood = query.params.get("neighborhood")
    if neighborhood and "," not in str(neighborhood):
        parts.append(_slugify(str(neighborhood)))

    bedrooms = query.params.get("bedrooms")
    if bedrooms is not None and str(bedrooms).strip() != "":
        num = int(bedrooms)
        if num == 0:
            parts.append("1-ambiente")
        elif num == 1:
            parts.append("1-dormitorio")
        else:
            parts.append(f"{num}-dormitorios")

    return "/".join(parts)


def parse_listing_page(
    html: str,
    *,
    base_url: str,
) -> tuple[list[ListingSummary], int]:
    """Parsea una página de resultados de Gallito Luis y devuelve ``(summaries, last_page)``."""
    soup = BeautifulSoup(html, "lxml")
    last_page = _extract_last_page(soup)

    summaries: list[ListingSummary] = []
    seen: set[str] = set()

    for node in _iter_ld_json_nodes(soup):
        if node.get("@type") != "ItemList":
            continue
        elements = node.get("itemListElement")
        if not isinstance(elements, list):
            continue
        for entry in elements:
            if not isinstance(entry, dict):
                continue
            item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
            raw_url = str(entry.get("url") or item.get("url") or "").strip()
            if not raw_url:
                continue
            full_url = urljoin(base_url or DEFAULT_ORIGIN, raw_url)
            ext_id = _id_from_url(full_url)
            if not ext_id or ext_id in seen:
                continue
            seen.add(ext_id)

            offers = item.get("offers") if isinstance(item.get("offers"), dict) else {}
            price_amount = _to_float(offers.get("price"))
            currency = normalize_currency(_clean_text(offers.get("priceCurrency")) or None)
            title = _clean_text(entry.get("name") or item.get("name")) or None

            summaries.append(
                ListingSummary(
                    source="gallito",
                    external_id=ext_id,
                    url=full_url,
                    title=title,
                    currency=currency,
                    price_amount=price_amount if (price_amount is not None and price_amount > 0) else None,
                )
            )

    if summaries:
        return summaries, last_page

    # Respaldo HTML si faltara ItemList en ld+json.
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href", "").strip()
        if "inmuebles-" not in href:
            continue
        full_url = urljoin(base_url or DEFAULT_ORIGIN, href)
        ext_id = _id_from_url(full_url)
        if not ext_id or ext_id in seen:
            continue
        seen.add(ext_id)
        summaries.append(
            ListingSummary(
                source="gallito",
                external_id=ext_id,
                url=full_url,
                title=_clean_text(anchor.get("title") or anchor.get_text(" ", strip=True)) or None,
            )
        )

    return summaries, last_page


def parse_detail_page(
    html: str,
    *,
    url: str,
    fallback_id: str | None = None,
) -> ListingRecord:
    """Parsea la página individual de un aviso en Gallito Luis."""
    soup = BeautifulSoup(html, "lxml")
    ld_listing = _find_real_estate_listing(soup)
    about = ld_listing.get("about") if isinstance(ld_listing.get("about"), dict) else {}
    offers = ld_listing.get("offers") if isinstance(ld_listing.get("offers"), dict) else {}
    address_obj = about.get("address") if isinstance(about.get("address"), dict) else {}
    geo_obj = about.get("geo") if isinstance(about.get("geo"), dict) else {}

    external_id = _id_from_url(url) or fallback_id
    if not external_id:
        raise ValueError(f"No se pudo determinar el ID externo de Gallito: {url}")

    kv = _extract_kv_details(soup)
    description = _extract_description(soup, ld_listing)
    h1 = soup.find("h1")
    title = _clean_text(h1.get_text(" ", strip=True) if h1 else ld_listing.get("name")) or None
    combined_text = f"{title or ''} {description or ''}"

    city = _clean_text(address_obj.get("addressRegion")) or "Montevideo"
    neighborhood = _clean_text(address_obj.get("addressLocality")) or None
    country_raw = _clean_text(address_obj.get("addressCountry"))
    country = "Uruguay" if country_raw.upper() in {"UY", "URUGUAY", ""} else country_raw

    lat = _to_float(geo_obj.get("latitude"))
    lon = _to_float(geo_obj.get("longitude"))
    if not _valid_coords(lat, lon):
        lat, lon = None, None

    property_type = _extract_property_type(about)
    bedrooms = _to_float(about.get("numberOfBedrooms"))
    bathrooms = _to_float(about.get("numberOfBathroomsTotal"))

    floor_size = about.get("floorSize") if isinstance(about.get("floorSize"), dict) else {}
    area_m2 = _to_float(floor_size.get("value"))
    if area_m2 is not None and area_m2 <= 0:
        area_m2 = None
    if area_m2 is None:
        area_m2 = _extract_area_from_text(combined_text)

    currency = normalize_currency(_clean_text(offers.get("priceCurrency")) or None)
    price_amount = _to_float(offers.get("price"))
    if price_amount is not None and price_amount <= 0:
        price_amount = None

    ce_amount, ce_currency = _extract_common_expenses(kv, soup, combined_text)
    condition = _clean_kv_value(kv.get("estado"))
    construction_year = _extract_year(kv.get("construido") or kv.get("año de construcción") or kv.get("antigüedad"))
    disposition = _clean_kv_value(kv.get("disposición") or kv.get("disposicion"))
    orientation = _clean_kv_value(kv.get("orientación") or kv.get("orientacion"))
    floor = _clean_kv_value(kv.get("piso"))

    amenities = _extract_features(soup)
    guarantees = _extract_guarantees(soup, combined_text)
    image_url, images = _extract_images(ld_listing)

    extra: dict[str, Any] = {}
    publisher_sec = soup.select_one('[data-nav-section="publisher"]')
    if publisher_sec:
        pub_text = _clean_text(publisher_sec.get_text(" ", strip=True))
        pub_text = re.sub(r"^publicado por\s*", "", pub_text, flags=re.IGNORECASE).strip()
        if pub_text:
            extra["publisher"] = pub_text

    return ListingRecord(
        source="gallito",
        external_id=external_id,
        url=url,
        title=title,
        description=description,
        country=country,
        city=city,
        neighborhood=neighborhood,
        latitude=lat,
        longitude=lon,
        property_type=property_type,
        condition=condition,
        construction_year=construction_year,
        disposition=disposition,
        orientation=orientation,
        floor=floor,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        area_m2=area_m2,
        currency=currency,
        price_amount=price_amount,
        common_expenses_amount=ce_amount,
        common_expenses_currency=ce_currency,
        guarantees=guarantees,
        amenities=amenities,
        image_url=image_url,
        images=images,
        extra=extra,
    )


def _iter_ld_json_nodes(soup: BeautifulSoup) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            graph = parsed.get("@graph")
            if isinstance(graph, list):
                nodes.extend(item for item in graph if isinstance(item, dict))
            else:
                nodes.append(parsed)
        elif isinstance(parsed, list):
            nodes.extend(item for item in parsed if isinstance(item, dict))
    return nodes


def _find_real_estate_listing(soup: BeautifulSoup) -> dict[str, Any]:
    for node in _iter_ld_json_nodes(soup):
        if node.get("@type") == "RealEstateListing":
            return node
    return {}


def _extract_last_page(soup: BeautifulSoup) -> int:
    pages: list[int] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href", "")
        match = re.search(r"[?&]pag=(\d+)", href)
        if match:
            pages.append(int(match.group(1)))
    return max(pages) if pages else 1


def _with_page_param(url: str, page_num: int) -> str:
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    qs["pag"] = [str(page_num)]
    new_query = urlencode(qs, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _extract_kv_details(soup: BeautifulSoup) -> dict[str, str]:
    kv: dict[str, str] = {}
    for row in soup.select("div.flex.justify-between"):
        spans = row.find_all("span")
        if len(spans) < 2:
            continue
        key = normalize_text(spans[0].get_text(" ", strip=True)).rstrip(":")
        val = _clean_text(spans[1].get_text(" ", strip=True))
        if key and val and key not in kv:
            kv[key] = val
    return kv


def _extract_description(soup: BeautifulSoup, ld_listing: dict[str, Any]) -> str | None:
    sec = soup.select_one('[data-nav-section="description"]')
    if sec:
        text = _clean_text(sec.get_text(" ", strip=True))
        text = re.sub(r"^descripci[oó]n\s*", "", text, flags=re.IGNORECASE).strip()
        if text:
            return text
    fallback = _clean_text(ld_listing.get("description"))
    return fallback or None


def _extract_property_type(about: dict[str, Any]) -> str | None:
    add_props = about.get("additionalProperty")
    if isinstance(add_props, list):
        for prop in add_props:
            if isinstance(prop, dict) and normalize_text(prop.get("name")) == "propertytype":
                val = _clean_text(prop.get("value"))
                if val:
                    return val

    schema_type = normalize_text(about.get("@type"))
    if schema_type == "apartment":
        return "Apartamento"
    if schema_type in {"house", "singlefamilyresidence"}:
        return "Casa"
    return None


def _extract_common_expenses(
    kv: dict[str, str],
    soup: BeautifulSoup,
    combined_text: str,
) -> tuple[float | None, str | None]:
    for key in ("gastos mensuales", "gastos comunes"):
        if key in kv:
            parsed = _parse_money_text(kv[key])
            if parsed[0] is not None and parsed[0] > 0:
                return parsed

    features_sec = soup.select_one('[data-nav-section="features"]')
    if features_sec:
        feat_text = _clean_text(features_sec.get_text(" ", strip=True))
        match = re.search(
            r"gastos?\s+comunes?\s*[:\-]?\s*(\$U|U\$S|USD|\$)?\s*([0-9][0-9\.]{2,})",
            feat_text,
            flags=re.IGNORECASE,
        )
        if match:
            curr = normalize_currency(match.group(1) or "$")
            amt = _to_float(match.group(2).replace(".", ""))
            if amt is not None and amt > 0:
                return amt, curr

    match = re.search(
        r"gastos?\s+comunes?(?:\s+(?:estimados?|aprox(?:imados?)?))?\s*[:\-]?\s*(\$U|U\$S|USD|\$)?\s*([0-9][0-9\.]{2,})",
        combined_text,
        flags=re.IGNORECASE,
    )
    if match:
        curr = normalize_currency(match.group(1) or "$")
        amt = _to_float(match.group(2).replace(".", ""))
        if amt is not None and amt > 0:
            return amt, curr

    return None, None


def _extract_features(soup: BeautifulSoup) -> list[str]:
    sec = soup.select_one('[data-nav-section="features"]')
    if not sec:
        return []

    amenities: list[str] = []
    for span in sec.find_all(["span", "li"]):
        text = _clean_text(span.get_text(" ", strip=True))
        if not text or len(text) > 50:
            continue
        low = normalize_text(text)
        if low in {"caracteristicas", "sin amueblar"} or low.startswith("gastos comunes"):
            continue
        amenities.append(text)
    return amenities


def _extract_guarantees(soup: BeautifulSoup, combined_text: str) -> list[str]:
    found: list[str] = []
    haystack = combined_text
    details_sec = soup.select_one('[data-nav-section="details"]')
    if details_sec:
        haystack = f"{details_sec.get_text(' ', strip=True)} {haystack}"

    norm = normalize_text(haystack)
    for label, pattern in (
        ("ANDA", r"\banda\b"),
        ("CGN", r"\b(?:cgn|contaduria)\b"),
        ("Porto", r"\bporto\b"),
        ("Sura", r"\bsura\b"),
        ("Mapfre", r"\bmapfre\b"),
        ("Aseguradoras", r"\baseguradora"),
        ("Depósito", r"\bdeposito\b"),
        ("Propiedad", r"garantia.{0,30}propiedad"),
    ):
        if re.search(pattern, norm):
            found.append(label)
    return found


def _extract_images(ld_listing: dict[str, Any], *, limit: int = 12) -> tuple[str | None, list[str]]:
    raw = ld_listing.get("image")
    urls: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        if not isinstance(val, str):
            return
        url = val.strip()
        if url.startswith(("http://", "https://")) and url not in seen and len(urls) < limit:
            seen.add(url)
            urls.append(url)

    if isinstance(raw, str):
        _add(raw)
    elif isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                _add(entry.get("url") or entry.get("contentUrl"))
            else:
                _add(entry)
    elif isinstance(raw, dict):
        _add(raw.get("url"))

    return (urls[0] if urls else None), urls


def _extract_year(raw: str | None) -> int | None:
    if not raw:
        return None
    match = re.search(r"\b(19\d{2}|20\d{2})\b", str(raw))
    if match:
        year = int(match.group(1))
        if 1900 <= year <= 2035:
            return year
    return None


def _extract_area_from_text(text: str) -> float | None:
    for pattern in (
        r"(?:area|área|superficie)[^0-9]{0,20}([0-9]{2,3})(?:[,.][0-9]+)?\s*(?:m2|m²)",
        r"([0-9]{2,3})(?:[,.][0-9]+)?\s*(?:m2|m²)",
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            val = _to_float(match.group(1))
            if val is not None and 10 <= val <= 300:
                return val
    return None


def _clean_kv_value(raw: str | None) -> str | None:
    text = _clean_text(raw)
    if not text:
        return None
    if normalize_text(text) in {"no aplica", "sin especificar", "preguntar", "n/a", "-"}:
        return None
    return text


def _parse_money_text(text: str) -> tuple[float | None, str | None]:
    cleaned = _clean_text(text)
    if not cleaned:
        return None, None
    up = cleaned.upper()
    currency = "USD" if ("U$S" in up or "USD" in up or "US$" in up) else ("UYU" if ("$" in up or "UYU" in up) else None)
    digits = re.sub(r"[^0-9]", "", cleaned)
    if not digits:
        return None, currency
    return float(digits), currency


def _valid_coords(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if lat == 0.0 and lon == 0.0:
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = unescape(str(value))
    text = re.sub(r"<\s*br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


def _slugify(value: str) -> str:
    norm = normalize_text(value)
    return re.sub(r"[^a-z0-9]+", "-", norm).strip("-")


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
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def _to_positive_int(value: Any) -> int | None:
    num = _to_float(value)
    if num is None or num <= 0:
        return None
    return int(num)


def _id_from_url(url: str) -> str | None:
    path = urlparse(url).path.rstrip("/")
    match = re.search(r"-(\d{5,})$", path) or re.search(r"/(\d{5,})$", path)
    return match.group(1) if match else None
