"""Pruebas unitarias con fixtures para el conector de Gallito Luis."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.models import SearchQuery
from rentals.sources.gallito import (
    GallitoAdapter,
    parse_detail_page,
    parse_listing_page,
    resolve_base_url,
)


class FakeHttpClient:
    def __init__(self, pages: dict[str, str], fail_urls: set[str] | None = None) -> None:
        self.pages = pages
        self.fail_urls = fail_urls or set()
        self.requested_urls: list[str] = []

    async def get_text(self, url: str, **_: Any) -> str:
        self.requested_urls.append(url)
        if url in self.fail_urls:
            raise RuntimeError(f"Fallo simulado en {url}")
        return self.pages[url]


class GallitoTests(unittest.TestCase):
    def test_resolve_base_url_for_montevideo_filters(self) -> None:
        q_mono = SearchQuery(
            name="mono",
            source="gallito",
            params={"city": "montevideo", "property_type": "apartamentos", "bedrooms": 0},
        )
        self.assertEqual(
            resolve_base_url(q_mono),
            "https://www.gallito.com.uy/inmuebles/apartamentos/alquiler/montevideo/1-ambiente",
        )

        q_1d_pocitos = SearchQuery(
            name="pocitos_1d",
            source="gallito",
            params={"city": "montevideo", "property_type": "apartamentos", "neighborhood": "Pocitos", "bedrooms": 1},
        )
        self.assertEqual(
            resolve_base_url(q_1d_pocitos),
            "https://www.gallito.com.uy/inmuebles/apartamentos/alquiler/montevideo/pocitos/1-dormitorio",
        )

        # Múltiples barrios con coma no rompen la URL
        q_multi = SearchQuery(
            name="multi",
            source="gallito",
            params={"city": "montevideo", "property_type": "apartamentos", "neighborhood": "Cordón, Centro", "bedrooms": 2},
        )
        self.assertEqual(
            resolve_base_url(q_multi),
            "https://www.gallito.com.uy/inmuebles/apartamentos/alquiler/montevideo/2-dormitorios",
        )

    def test_parse_listing_page_reads_itemlist_and_pagination(self) -> None:
        ld = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "ItemList",
                    "numberOfItems": 2,
                    "itemListElement": [
                        {
                            "@type": "ListItem",
                            "position": 1,
                            "url": "https://www.gallito.com.uy/alquiler-apartamento-centro-montevideo-monoambiente-inmuebles-3000031766",
                            "name": "Apartamento en alquiler monoambiente en Centro",
                            "item": {
                                "@type": "RealEstateListing",
                                "offers": {"@type": "Offer", "price": 17500, "priceCurrency": "UYU"},
                            },
                        },
                        {
                            "@type": "ListItem",
                            "position": 2,
                            "url": "https://www.gallito.com.uy/alquiler-apartamento-pocitos-montevideo-1-dormitorio-inmuebles-30283092",
                            "name": "Apto 1 dorm Pocitos",
                            "item": {
                                "@type": "RealEstateListing",
                                "offers": {"@type": "Offer", "price": 850, "priceCurrency": "USD"},
                            },
                        },
                    ],
                }
            ],
        }
        html = f"""
        <html><body>
          <script type="application/ld+json">{json.dumps(ld)}</script>
          <a href="/inmuebles/apartamentos/alquiler/montevideo?pag=2">2</a>
          <a href="/inmuebles/apartamentos/alquiler/montevideo?pag=18">18</a>
        </body></html>
        """
        summaries, last_page = parse_listing_page(
            html,
            base_url="https://www.gallito.com.uy/inmuebles/apartamentos/alquiler/montevideo",
        )
        self.assertEqual(last_page, 18)
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[0].external_id, "3000031766")
        self.assertEqual(summaries[0].currency, "UYU")
        self.assertEqual(summaries[0].price_amount, 17500.0)
        self.assertEqual(summaries[1].external_id, "30283092")
        self.assertEqual(summaries[1].currency, "USD")
        self.assertEqual(summaries[1].price_amount, 850.0)

    def test_parse_detail_page_combines_jsonld_and_html_details(self) -> None:
        ld = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "RealEstateListing",
                    "url": "https://www.gallito.com.uy/alquiler-apartamento-centro-montevideo-monoambiente-inmuebles-3000031766",
                    "name": "Apartamento en alquiler monoambiente en Centro",
                    "image": [
                        {"@type": "ImageObject", "url": "https://media.inforealestate.ai/1.jpg"},
                        {"@type": "ImageObject", "url": "https://media.inforealestate.ai/2.jpg"},
                    ],
                    "about": {
                        "@type": "Apartment",
                        "address": {
                            "addressCountry": "UY",
                            "addressLocality": "Centro",
                            "addressRegion": "Montevideo",
                        },
                        "geo": {"latitude": -34.904463, "longitude": -56.19803},
                        "numberOfBedrooms": 0,
                        "numberOfBathroomsTotal": 1,
                        "floorSize": {"value": 30, "unitCode": "M2"},
                        "additionalProperty": [{"name": "propertyType", "value": "Apartamento"}],
                    },
                    "offers": {"price": 17500, "priceCurrency": "UYU"},
                }
            ],
        }
        html = f"""
        <html><body>
          <script type="application/ld+json">{json.dumps(ld)}</script>
          <h1>Monoambiente luminoso en el Centro</h1>
          <div data-nav-section="features">
            <span>Características</span>
            <span>Gastos comunes $ 2.300</span>
            <span>Acepta mascotas</span>
            <span>Aire acondicionado</span>
          </div>
          <div data-nav-section="description">
            Descripción Apartamento luminoso reciclado a nuevo, garantías ANDA y Porto.
          </div>
          <div data-nav-section="details">
            <div class="flex justify-between"><span>Construido</span><span>1975 · 51 años</span></div>
            <div class="flex justify-between"><span>Piso</span><span>6</span></div>
            <div class="flex justify-between"><span>Orientación</span><span>oeste</span></div>
            <div class="flex justify-between"><span>Estado</span><span>Excelente</span></div>
            <div class="flex justify-between"><span>Gastos mensuales</span><span>$U2.300</span></div>
          </div>
          <div data-nav-section="publisher">Publicado por Grupo Avanza</div>
        </body></html>
        """
        rec = parse_detail_page(
            html,
            url="https://www.gallito.com.uy/alquiler-apartamento-centro-montevideo-monoambiente-inmuebles-3000031766",
        )
        self.assertEqual(rec.source, "gallito")
        self.assertEqual(rec.external_id, "3000031766")
        self.assertEqual(rec.title, "Monoambiente luminoso en el Centro")
        self.assertEqual(rec.city, "Montevideo")
        self.assertEqual(rec.neighborhood, "Centro")
        self.assertEqual(rec.property_type, "Apartamento")
        self.assertEqual(rec.bedrooms, 0.0)
        self.assertEqual(rec.bathrooms, 1.0)
        self.assertEqual(rec.area_m2, 30.0)
        self.assertEqual(rec.currency, "UYU")
        self.assertEqual(rec.price_amount, 17500.0)
        self.assertEqual(rec.common_expenses_amount, 2300.0)
        self.assertEqual(rec.common_expenses_currency, "UYU")
        self.assertEqual(rec.condition, "Excelente")
        self.assertEqual(rec.construction_year, 1975)
        self.assertEqual(rec.floor, "6")
        self.assertEqual(rec.orientation, "oeste")
        self.assertAlmostEqual(rec.latitude or 0.0, -34.904463, places=5)
        self.assertEqual(len(rec.images), 2)
        self.assertIn("Acepta mascotas", rec.amenities)
        self.assertIn("ANDA", rec.guarantees)
        self.assertIn("Porto", rec.guarantees)
        self.assertEqual(rec.extra.get("publisher"), "Grupo Avanza")

    def test_fetch_summaries_paginates_with_query_param(self) -> None:
        base = "https://www.gallito.com.uy/inmuebles/apartamentos/alquiler/montevideo/1-ambiente"
        p1 = """
        <script type="application/ld+json">
        {"@type":"ItemList","itemListElement":[{"@type":"ListItem","url":"https://www.gallito.com.uy/a-inmuebles-100001","name":"A1"}]}
        </script>
        <a href="/inmuebles/apartamentos/alquiler/montevideo/1-ambiente?pag=10">10</a>
        """
        p2 = """
        <script type="application/ld+json">
        {"@type":"ItemList","itemListElement":[{"@type":"ListItem","url":"https://www.gallito.com.uy/a-inmuebles-100002","name":"A2"}]}
        </script>
        """
        fake = FakeHttpClient(pages={base: p1, f"{base}?pag=2": p2})
        query = SearchQuery(name="g", source="gallito", params={"base_url": base, "max_pages": 2})
        adapter = GallitoAdapter()
        summaries = asyncio.run(adapter.fetch_summaries(query, fake))  # type: ignore[arg-type]
        self.assertEqual([s.external_id for s in summaries], ["100001", "100002"])
        self.assertEqual(len(fake.requested_urls), 2)


if __name__ == "__main__":
    unittest.main()
