"""Conector de CasasWeb (casasweb.com) para alquileres en Montevideo.

Estrategia en dos pasos (aprovechando el orquestador incremental):
1. Listado (`fetch_summaries`): lee ~52 avisos por página desde el HTML
   (`.item-grid`) y el arreglo embebido con coordenadas decimales exactas,
   precios de alquiler y paginación `?pag=N`.
2. Ficha (`fetch_detail`): descarga concurrentemente solo avisos nuevos o con
   cambio de precio, combinando el ``RealEstateListing`` JSON-LD con la galería
   en alta resolución (`.cw-galeria`), ficha técnica (`Estado`, `Construído`,
   `Ubicación`, `Orientación`, `Piso`, `Metros Edificados`) y descripción.
"""

from __future__ import annotations

import asyncio
import json
import re
from html import unescape
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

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

DEFAULT_ORIGIN = "https://casasweb.com"

_PROPERTY_TYPE_SLUGS = {
    "apartamento": "apartamentos",
    "apartamentos": "apartamentos",
    "casa": "casas",
    "casas": "casas",
    "inmueble": "propiedades",
    "inmuebles": "propiedades",
    "propiedad": "propiedades",
    "propiedades": "propiedades",
    "todos": "propiedades",
}

_DISPOSITION_MAP = {
    "frente": "Al frente",
    "al frente": "Al frente",
    "contrafrente": "Contrafrente",
    "contra frente": "Contrafrente",
    "lateral": "Lateral",
    "interior": "Interior",
}


class CasasWebAdapter(SourceAdapter):
    """Extractor concurrente para CasasWeb (vivienda permanente en Montevideo)."""

    name = "casasweb"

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
        seen = {s.external_id for s in summaries}
        for page_items in page_results:
            for item in page_items:
                if item.external_id not in seen:
                    seen.add(item.external_id)
                    summaries.append(item)

        return summaries

    async def fetch_detail(
        self,
        summary: ListingSummary,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> ListingRecord:
        html = await http.get_text(summary.url)
        meta = summary.metadata or {}
        fallback_geo = (meta.get("lat"), meta.get("lng")) if meta.get("lat") is not None and meta.get("lng") is not None else None
        return parse_detail_page(
            html,
            url=summary.url,
            fallback_id=summary.external_id,
            fallback_geo=fallback_geo,
        )


def resolve_base_url(query: SearchQuery) -> str:
    """Construye la URL filtrada de CasasWeb a partir de los parámetros del perfil."""
    explicit = query.params.get("base_url")
    if explicit:
        return str(explicit).strip()

    prop_raw = normalize_text(str(query.params.get("property_type") or "apartamentos"))
    prop_slug = _PROPERTY_TYPE_SLUGS.get(prop_raw, "apartamentos")
    city_slug = _slugify(str(query.params.get("city") or "montevideo"))

    parts = [DEFAULT_ORIGIN, "alquiler", prop_slug, city_slug]

    neighborhood = query.params.get("neighborhood")
    if neighborhood and "," not in str(neighborhood):
        parts.append(_slugify(str(neighborhood)))

    url = "/".join(parts)

    bedrooms = query.params.get("bedrooms")
    if bedrooms is not None and str(bedrooms).strip() != "":
        num = int(bedrooms)
        url = f"{url}?d={num}"

    return url


def parse_listing_page(
    html: str,
    *,
    base_url: str,
) -> tuple[list[ListingSummary], int]:
    """Parsea una página de resultados de CasasWeb y devuelve ``(summaries, last_page)``."""
    soup = BeautifulSoup(html, "lxml")
    last_page = _extract_last_page(soup)
    geo_by_id = _extract_embedded_geo_map(soup)

    summaries: list[ListingSummary] = []
    seen: set[str] = set()

    for card in soup.select(".item-grid"):
        link_el = card.select_one("a[href*='_CW']") or card.select_one("a[href]")
        if link_el is None:
            continue
        raw_href = str(link_el.get("href") or "").strip()
        if not raw_href:
            continue
        full_url = urljoin(base_url or DEFAULT_ORIGIN, raw_href)
        ext_id = _id_from_url(full_url)
        if not ext_id or ext_id in seen:
            continue
        seen.add(ext_id)

        title_el = card.select_one(".item-title h3") or card.select_one("h3")
        title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else None

        currency, price_amount = _extract_card_rental_price(card)
        geo_entry = geo_by_id.get(ext_id, {})

        if price_amount is None and geo_entry.get("precio"):
            currency, price_amount = _parse_price_text(str(geo_entry["precio"]))

        img_el = card.select_one("img.card-img")
        image_url = str(img_el.get("src") or geo_entry.get("foto") or "").strip() or None

        badge_el = card.select_one(".badge-zona-resultado")
        badge_text = _clean_text(badge_el.get_text(" ", strip=True)) if badge_el else ""
        neighborhood = None
        if " - " in badge_text:
            neighborhood = badge_text.split(" - ", 1)[1].strip() or None

        raw_meta: dict[str, Any] = {
            "url": full_url,
            "neighborhood": neighborhood,
            "image_url": image_url,
        }
        if geo_entry.get("lat") is not None and geo_entry.get("lng") is not None:
            raw_meta["lat"] = geo_entry["lat"]
            raw_meta["lng"] = geo_entry["lng"]

        summaries.append(
            ListingSummary(
                source=CasasWebAdapter.name,
                external_id=ext_id,
                url=full_url,
                title=title,
                currency=currency,
                price_amount=price_amount,
                metadata=raw_meta,
            )
        )

    # Fallback a ItemList JSON-LD si no se encontraron tarjetas HTML
    if not summaries:
        for node in _iter_ld_json_nodes(soup):
            if node.get("@type") != "ItemList":
                continue
            for entry in node.get("itemListElement") or []:
                if not isinstance(entry, dict):
                    continue
                raw_url = str(entry.get("url") or "").strip()
                if not raw_url:
                    continue
                full_url = urljoin(base_url or DEFAULT_ORIGIN, raw_url)
                ext_id = _id_from_url(full_url)
                if not ext_id or ext_id in seen:
                    continue
                seen.add(ext_id)
                geo_entry = geo_by_id.get(ext_id, {})
                currency, price_amount = _parse_price_text(str(geo_entry.get("precio") or ""))
                summaries.append(
                    ListingSummary(
                        source=CasasWebAdapter.name,
                        external_id=ext_id,
                        url=full_url,
                        title=_clean_text(geo_entry.get("texto")) or None,
                        currency=currency,
                        price_amount=price_amount,
                        metadata=geo_entry or {"url": full_url},
                    )
                )

    return summaries, last_page


def parse_detail_page(
    html: str,
    *,
    url: str,
    fallback_id: str | None = None,
    fallback_geo: tuple[float, float] | None = None,
) -> ListingRecord:
    """Parsea una ficha individual de CasasWeb combinando JSON-LD y HTML estructurado."""
    soup = BeautifulSoup(html, "lxml")

    ld_listing = _find_ld_listing(soup)
    about = ld_listing.get("about") if isinstance(ld_listing.get("about"), dict) else {}
    address_ld = about.get("address") if isinstance(about.get("address"), dict) else {}
    geo_ld = about.get("geo") if isinstance(about.get("geo"), dict) else {}

    ext_id = _id_from_url(url) or fallback_id or ""
    if not ext_id:
        raise ValueError(f"No se pudo determinar external_id para ficha de CasasWeb: {url}")

    h1 = soup.select_one("h1")
    title = _clean_text(h1.get_text(" ", strip=True) if h1 else ld_listing.get("name")) or None

    # Precio de alquiler desde JSON-LD (buscando LeaseOut primero) o HTML
    currency, price_amount = _extract_ld_rental_price(ld_listing)
    if price_amount is None:
        currency, price_amount = _extract_detail_html_price(soup)

    # Specs estructurados `<li><b>Label : </b>Value</li>`
    specs = _extract_detail_specs(soup)
    badges, badge_floor = _extract_feature_badges(soup)

    # Descripción completa
    description = _extract_description(soup) or _clean_text(ld_listing.get("description")) or None

    # Galería en alta resolución dentro de `.cw-galeria`
    images = _extract_gallery_images(soup, fallback_image=ld_listing.get("image"))
    image_url = images[0] if images else None

    # Coordenadas normalizadas (CasasWeb a veces serializa lat/lng * 1e6 en JSON-LD)
    lat = _normalize_coord(_to_float(geo_ld.get("latitude")), max_abs=90.0)
    lon = _normalize_coord(_to_float(geo_ld.get("longitude")), max_abs=180.0)
    if (lat is None or lon is None) and fallback_geo is not None:
        lat = _normalize_coord(_to_float(fallback_geo[0]), max_abs=90.0)
        lon = _normalize_coord(_to_float(fallback_geo[1]), max_abs=180.0)
    if lat is None or lon is None:
        lat, lon = _extract_coords_from_scripts(html)

    city = _clean_text(address_ld.get("addressRegion")) or "Montevideo"
    neighborhood = _clean_text(address_ld.get("addressLocality")) or _extract_breadcrumb_neighborhood(soup)
    address = _extract_nearby_address(soup)

    property_type = _normalize_property_type(specs.get("tipo") or about.get("name"))

    bedrooms = _to_float(specs.get("dormitorios"))
    if bedrooms is None:
        bedrooms = _to_float(about.get("numberOfBedrooms"))
    if bedrooms is None and title and "monoambiente" in normalize_text(title):
        bedrooms = 0.0

    bathrooms = _to_float(specs.get("banos"))
    if bathrooms is None:
        bathrooms = _to_float(about.get("numberOfBathroomsTotal"))

    area_built = _extract_area_number(specs.get("metros edificados"))
    area_total = _extract_area_number(specs.get("area total"))
    floor_size = about.get("floorSize") if isinstance(about.get("floorSize"), dict) else {}
    area_ld = _to_float(floor_size.get("value"))
    area_m2 = area_built or area_total or area_ld

    condition = _clean_text(specs.get("estado")) or None
    construction_year = _to_positive_int(specs.get("construido"))

    raw_disp = normalize_text(specs.get("ubicacion") or "")
    disposition = _DISPOSITION_MAP.get(raw_disp) or (_clean_text(specs.get("ubicacion")) or None)
    orientation = _clean_text(specs.get("orientacion")) or None
    floor = _clean_text(specs.get("piso")) or badge_floor

    # Gastos comunes (ficha técnica o regex sobre descripción)
    ce_curr: str | None = None
    ce_amount: float | None = None
    if specs.get("gastos comunes"):
        ce_curr, ce_amount = _parse_price_text(specs["gastos comunes"])
    if ce_amount is None and description:
        ce_curr, ce_amount = _extract_common_expenses_from_text(description)
    if ce_amount is not None and not ce_curr:
        ce_curr = "UYU"

    guarantees: list[str] = []
    if specs.get("garantia") or specs.get("garantias"):
        raw_g = specs.get("garantia") or specs.get("garantias") or ""
        guarantees = [part.strip() for part in re.split(r"[,/|·]+", raw_g) if part.strip()]

    return ListingRecord(
        source=CasasWebAdapter.name,
        external_id=ext_id,
        url=url,
        title=title,
        description=description,
        city=city,
        neighborhood=neighborhood,
        address=address,
        property_type=property_type,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        area_m2=area_m2,
        currency=currency,
        price_amount=price_amount,
        common_expenses_currency=ce_curr,
        common_expenses_amount=ce_amount,
        latitude=lat,
        longitude=lon,
        image_url=image_url,
        images=images,
        condition=condition,
        construction_year=construction_year,
        disposition=disposition,
        orientation=orientation,
        floor=floor,
        amenities=badges,
        guarantees=guarantees,
        extra={"specs": specs},
    )


def _extract_embedded_geo_map(soup: BeautifulSoup) -> dict[str, dict[str, Any]]:
    """Lee el arreglo JS de marcadores del mapa embebido en la página de resultados."""
    out: dict[str, dict[str, Any]] = {}
    for script in soup.find_all("script"):
        txt = script.string or ""
        if '"lng":' not in txt or '"link":' not in txt:
            continue
        match = re.search(r"(\[\s*\{\s*\"lat\"\s*:.*?\}\s*\])", txt, re.DOTALL)
        if not match:
            continue
        try:
            items = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(items, list):
            continue
        for entry in items:
            if not isinstance(entry, dict):
                continue
            ext_id = _id_from_url(str(entry.get("link") or ""))
            if ext_id:
                out[ext_id] = entry
        if out:
            break
    return out


def _extract_card_rental_price(card: Any) -> tuple[str | None, float | None]:
    """Extrae únicamente el precio de ALQUILER de una tarjeta (ignorando VENTA si coexisten)."""
    for block in card.select(".item-precio .precio"):
        header = block.select_one(".cw-alquiler") or block.select_one("h3")
        header_txt = normalize_text(header.get_text(" ", strip=True)) if header else ""
        if "alquiler" not in header_txt:
            continue
        h2 = block.select_one("h2")
        if h2:
            return _parse_price_text(h2.get_text(" ", strip=True))
    return None, None


def _extract_ld_rental_price(ld_listing: dict[str, Any]) -> tuple[str | None, float | None]:
    offers = ld_listing.get("offers")
    offer_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
    # Priorizar explícitamente LeaseOut (alquiler)
    for offer in offer_list:
        if not isinstance(offer, dict):
            continue
        bf = str(offer.get("businessFunction") or "")
        if "LeaseOut" in bf:
            price = _to_float(offer.get("price"))
            curr = normalize_currency(_clean_text(offer.get("priceCurrency")) or None)
            if price is not None:
                return curr, price
    for offer in offer_list:
        if not isinstance(offer, dict):
            continue
        price = _to_float(offer.get("price"))
        curr = normalize_currency(_clean_text(offer.get("priceCurrency")) or None)
        if price is not None:
            return curr, price
    return None, None


def _extract_detail_html_price(soup: BeautifulSoup) -> tuple[str | None, float | None]:
    for h2 in soup.select("h2"):
        txt = _clean_text(h2.get_text(" ", strip=True))
        if "alquiler" in normalize_text(txt):
            curr, amt = _parse_price_text(txt)
            if amt is not None:
                return curr, amt
    return None, None


def _extract_detail_specs(soup: BeautifulSoup) -> dict[str, str]:
    specs: dict[str, str] = {}
    for li in soup.select("li"):
        b = li.find("b")
        if not b:
            continue
        label = normalize_text(b.get_text(" ", strip=True).replace(":", ""))
        if not label or len(label) > 35:
            continue
        full = _clean_text(li.get_text(" ", strip=True))
        b_txt = _clean_text(b.get_text(" ", strip=True))
        val = full[len(b_txt) :].strip(" :") if full.startswith(b_txt) else full.split(":", 1)[-1].strip()
        if val:
            specs[label] = val
    return specs


def _extract_feature_badges(soup: BeautifulSoup) -> tuple[list[str], str | None]:
    """Extrae etiquetas de comodidades y el número de piso de la ficha."""
    amenities: list[str] = []
    seen: set[str] = set()
    floor: str | None = None

    # CasasWeb renderiza comodidades en <ul class="list-unstyled row ..."> con ícono check-square.svg
    candidates: list[Any] = []
    for img in soup.select("li img[src*='check-square']"):
        if img.parent:
            candidates.append(img.parent)

    if not candidates:
        for ul in soup.select("ul"):
            if ul.find_parent("nav") or ul.find_parent("header") or ul.find_parent("footer"):
                continue
            lis = ul.find_all("li", recursive=False)
            if not (2 <= len(lis) <= 45):
                continue
            if any(li.find("b") for li in lis) or any(li.find("a") for li in lis):
                continue
            candidates.extend(lis)

    for el in candidates:
        txt = _clean_text(el.get_text(" ", strip=True))
        if not txt or len(txt) > 45:
            continue
        low = normalize_text(txt)
        if low in {"super destacada", "destacada", "guardar", "compartir"}:
            continue
        floor_m = re.match(r"^piso\s*:\s*(.+)$", low)
        if floor_m:
            floor = floor_m.group(1).strip().upper() if floor_m.group(1).strip().lower() == "pb" else floor_m.group(1).strip()
            continue
        if low.startswith(("plantas:", "ref:", "mts de frente")) or low.endswith("mts de frente"):
            continue
        if low not in seen:
            seen.add(low)
            amenities.append(txt)

    return amenities, floor


def _extract_description(soup: BeautifulSoup) -> str | None:
    for heading in soup.select("h2, h3, h4"):
        if normalize_text(heading.get_text(" ", strip=True)) == "descripcion":
            parent = heading.parent
            if parent:
                paragraphs = [
                    _clean_text(p.get_text(" ", strip=True))
                    for p in parent.find_all("p")
                    if _clean_text(p.get_text(" ", strip=True))
                ]
                if paragraphs:
                    return "\n".join(paragraphs)
    return None


def _extract_nearby_address(soup: BeautifulSoup) -> str | None:
    for heading in soup.select("h2, h3, h4, b, strong"):
        if normalize_text(heading.get_text(" ", strip=True)) == "lugares cercanos":
            parent = heading.parent
            if parent:
                p = parent.find("p") or heading.find_next_sibling()
                if p:
                    txt = _clean_text(p.get_text(" ", strip=True))
                    if txt and len(txt) <= 180:
                        return txt
    return None


def _extract_breadcrumb_neighborhood(soup: BeautifulSoup) -> str | None:
    crumbs = soup.select("ol.breadcrumb li")
    if len(crumbs) >= 3:
        txt = _clean_text(crumbs[2].get_text(" ", strip=True))
        if txt and normalize_text(txt) not in {"montevideo", "apartamento", "casa", "alquiler"}:
            return txt
    return None


def _extract_gallery_images(soup: BeautifulSoup, *, fallback_image: Any = None) -> list[str]:
    """Extrae fotos en alta resolución únicamente desde `#lightGallery` / `.cw-galeria`."""
    gallery_roots = [soup.select_one("#lightGallery")] if soup.select_one("#lightGallery") else list(soup.select("section.cw-galeria"))
    if not gallery_roots:
        gallery_roots = [soup]

    by_id: dict[str, str] = {}
    order: list[str] = []

    def _add(raw_url: str) -> None:
        u = raw_url.strip()
        if "/fotos/" not in u:
            return
        full = urljoin(DEFAULT_ORIGIN, u)
        m = re.search(r"/fotos/(\d+)([su]?)\.(jpg|jpeg|webp)", full, re.I)
        if not m:
            return
        pid, variant, ext = m.group(1), m.group(2).lower(), m.group(3).lower()
        canonical = f"{DEFAULT_ORIGIN}/fotos/{pid}.{ext}"
        if pid not in by_id:
            order.append(pid)
            by_id[pid] = canonical if variant == "" else full
        elif variant == "":
            by_id[pid] = canonical

    for root in gallery_roots:
        for a in root.select("a[href*='/fotos/']"):
            _add(str(a.get("href") or ""))
    if not order:
        for root in gallery_roots:
            for img in root.select("img[src*='/fotos/'], img[data-src*='/fotos/']"):
                _add(str(img.get("src") or img.get("data-src") or ""))
    if not order and fallback_image:
        if isinstance(fallback_image, list):
            for u in fallback_image:
                _add(str(u))
        else:
            _add(str(fallback_image))

    return [by_id[pid] for pid in order[:12]]


def _extract_common_expenses_from_text(text: str) -> tuple[str | None, float | None]:
    patterns = [
        r"gastos?\s+comunes?\s*(?:aprox\.?|aproximados?)?\s*[:=\-]?\s*(u\$s|usd|\$u?)\s*([\d.,]+)",
        r"\bg\.?\s*c\.?\s*[:=\-]?\s*(u\$s|usd|\$u?)\s*([\d.,]+)",
        r"(u\$s|usd|\$u?)\s*([\d.,]+)\s*(?:de\s+)?gastos?\s+comunes?",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if not m:
            continue
        curr = normalize_currency(m.group(1))
        amt = _parse_number(m.group(2))
        if amt is not None and 200 <= amt <= 80000:
            return curr or "UYU", amt
    return None, None


def _extract_coords_from_scripts(html: str) -> tuple[float | None, float | None]:
    m = re.search(r"(-34\.\d{3,8})[^\d\-]{1,40}(-56\.\d{3,8})", html)
    if m:
        return float(m.group(1)), float(m.group(2))
    return None, None


def _normalize_coord(value: float | None, *, max_abs: float) -> float | None:
    if value is None:
        return None
    if abs(value) <= max_abs:
        return round(value, 6)
    scaled = value / 1_000_000.0
    if abs(scaled) <= max_abs:
        return round(scaled, 6)
    return None


def _find_ld_listing(soup: BeautifulSoup) -> dict[str, Any]:
    for node in _iter_ld_json_nodes(soup):
        if node.get("@type") in {"RealEstateListing", "Apartment", "House", "Residence"}:
            return node
    return {}


def _iter_ld_json_nodes(soup: BeautifulSoup) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        stack = parsed if isinstance(parsed, list) else [parsed]
        while stack:
            cur = stack.pop(0)
            if not isinstance(cur, dict):
                continue
            nodes.append(cur)
            graph = cur.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph)
    return nodes


def _extract_last_page(soup: BeautifulSoup) -> int:
    max_page = 1
    for a in soup.select("a[href*='pag=']"):
        href = str(a.get("href") or "")
        m = re.search(r"[?&]pag=(\d+)", href)
        if m:
            max_page = max(max_page, int(m.group(1)))
    return max_page


def _with_page_param(url: str, page_num: int) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params["pag"] = [str(page_num)]
    new_query = urlencode(params, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _id_from_url(url: str) -> str | None:
    m = re.search(r"_(CW\d+)\b", url, re.I)
    if m:
        return m.group(1).upper()
    m2 = re.search(r"\b(CW\d+)\b", url, re.I)
    return m2.group(1).upper() if m2 else None


def _parse_price_text(text: str) -> tuple[str | None, float | None]:
    clean = _clean_text(text)
    if not clean:
        return None, None
    curr: str | None = None
    if re.search(r"u\$s|usd|us\$", clean, re.I):
        curr = "USD"
    elif "$" in clean or "uyu" in clean.lower():
        curr = "UYU"
    m = re.search(r"([\d][\d.,]*)", clean)
    if not m:
        return curr, None
    amt = _parse_number(m.group(1))
    return curr, amt


def _parse_number(raw: str) -> float | None:
    cleaned = raw.strip().replace(" ", "").strip(".,")
    if not cleaned:
        return None
    # En Uruguay '.' es separador de miles (ej. 19.000) y ',' decimal
    if "." in cleaned and "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "." in cleaned:
        parts = cleaned.split(".")
        if len(parts[-1]) == 3:
            cleaned = "".join(parts)
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            cleaned = "".join(parts)
        else:
            cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_area_number(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.search(r"([\d.,]+)", raw)
    if not m:
        return None
    val = _parse_number(m.group(1))
    return val if val and val > 0 else None


def _normalize_property_type(raw: Any) -> str | None:
    txt = normalize_text(str(raw or ""))
    if not txt:
        return None
    if "apartamento" in txt or "depto" in txt or "monoambiente" in txt:
        return "Apartamento"
    if "casa" in txt or "ph" in txt:
        return "Casa"
    return _clean_text(str(raw)) or None


def _slugify(value: str) -> str:
    norm = normalize_text(value)
    return re.sub(r"[^a-z0-9]+", "-", norm).strip("-")


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unescape(str(value))).strip()


def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return _parse_number(str(value))


def _to_positive_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        num = int(float(str(value).strip()))
        return num if num > 0 else None
    except ValueError:
        return None
