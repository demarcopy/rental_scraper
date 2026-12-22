"""Pruebas unitarias con fixtures para el conector InfoCasas v2."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.models import SearchQuery, Vertical
from rentals.sources.infocasas import InfoCasasAdapter, parse_detail_page, parse_listing_page


def _wrap_next_data(page_props: dict[str, Any]) -> str:
    payload = {"props": {"pageProps": page_props}}
    return f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script></body></html>'


class FakeHttpClient:
    """Simula respuestas HTML en memoria para probar paginación concurrente sin red."""

    def __init__(self, pages: dict[str, str], fail_urls: set[str] | None = None) -> None:
        self.pages = pages
        self.fail_urls = fail_urls or set()
        self.requested_urls: list[str] = []

    async def get_text(self, url: str, **_: Any) -> str:
        self.requested_urls.append(url)
        if url in self.fail_urls:
            raise RuntimeError(f"Fallo simulado en {url}")
        return self.pages[url]


class InfoCasasTests(unittest.TestCase):
    def test_parse_permanent_listing_page_extracts_full_prefetched_record(self) -> None:
        html = _wrap_next_data(
            {
                "fetchResult": {
                    "searchFast": {
                        "paginatorInfo": {"currentPage": 1, "lastPage": 12, "total": 250},
                        "data": [
                            {
                                "id": 194732862,
                                "title": "Alquiler apartamento 1 dormitorio en Ciudad Vieja",
                                "description": "Luminoso.<br>Gastos comunes bajos.",
                                "address": "Washington & Guaraní",
                                "link": "/alquiler-apto-ciudad-vieja/194732862",
                                "price": {"amount": 26500, "admin_included": 27200, "currency": {"name": "$"}},
                                "commonExpenses": {"amount": 700, "currency": {"name": "$"}},
                                "bedrooms": 1,
                                "bathrooms": 1,
                                "m2Built": 40,
                                "hasGarage": True,
                                "facilities": [{"id": 69, "name": "Amueblada"}],
                                "guarantee": ["ANDA", "Porto"],
                                "locations": {
                                    "location_point": "POINT (-56.2121601 -34.908915)",
                                    "country": [{"name": "Uruguay"}],
                                    "state": [{"name": "Montevideo"}],
                                    "city": [],
                                    "neighbourhood": [{"name": "Ciudad Vieja"}],
                                },
                                "technicalSheet": [
                                    {"field": "property_type_name", "value": "Apartamento", "text": "Tipo"},
                                    {"field": "allowPets", "value": "Sí", "text": "Acepta mascotas"},
                                    {"field": "minimumContract", "value": "24", "text": "Contrato Mínimo"},
                                ],
                            }
                        ],
                    }
                }
            }
        )
        query = SearchQuery(name="mvd_1d", vertical=Vertical.PERMANENT, source="infocasas")
        summaries, last_page = parse_listing_page(
            html,
            query=query,
            base_url="https://www.infocasas.com.uy/alquiler/inmuebles/montevideo/1-dormitorio",
        )

        self.assertEqual(last_page, 12)
        self.assertEqual(len(summaries), 1)
        record = summaries[0].prefetched_record
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.external_id, "194732862")
        self.assertEqual(record.currency, "UYU")
        self.assertEqual(record.price_amount, 26500.0)
        self.assertEqual(record.city, "Montevideo")
        self.assertEqual(record.neighborhood, "Ciudad Vieja")
        self.assertAlmostEqual(record.latitude or 0.0, -34.908915, places=5)
        self.assertAlmostEqual(record.longitude or 0.0, -56.2121601, places=5)
        self.assertEqual(record.area_m2, 40.0)
        self.assertEqual(record.property_type, "Apartamento")
        self.assertIn("Amueblada", record.amenities)
        self.assertIn("Garaje", record.amenities)
        self.assertIn("Acepta mascotas", record.amenities)
        self.assertIsNotNone(record.permanent)
        assert record.permanent is not None
        self.assertEqual(record.permanent.common_expenses_amount, 700.0)
        self.assertEqual(record.permanent.common_expenses_currency, "UYU")
        self.assertEqual(record.permanent.guarantees, ["ANDA", "Porto"])
        self.assertEqual(record.permanent.min_contract_months, 24)

    def test_parse_vacation_listing_extracts_season_and_stay_total(self) -> None:
        html = _wrap_next_data(
            {
                "fetchResult": {
                    "searchFast": {
                        "paginatorInfo": {"currentPage": 1, "lastPage": 3},
                        "data": [
                            {
                                "id": 194734673,
                                "title": "Casa con piscina en Jardines de Córdoba",
                                "link": "/casa-piscina/194734673",
                                "price": {"amount": 516.13, "currency": {"name": "U$S"}},
                                "temporal_price": 516.13,
                                "temporal_currency": {"name": "U$S"},
                                "guests": 7,
                                "bedrooms": 3,
                                "bathrooms": 3,
                                "latitude": -34.93,
                                "longitude": -54.93,
                                "seasons": [
                                    {
                                        "slug": "pqenero",
                                        "name": "Primera Quincena Enero",
                                        "date_begin": "2027-01-01",
                                        "date_end": "2027-01-15",
                                        "price_day": 600,
                                        "rental_data": {
                                            "price": 9000,
                                            "currency": {"name": "U$S"},
                                            "minimum_stay": 7,
                                        },
                                    },
                                    {
                                        "slug": "enero",
                                        "name": "Enero",
                                        "date_begin": "2027-01-01",
                                        "date_end": "2027-01-31",
                                        "price_day": 500,
                                        "rental_data": {
                                            "price": 15500,
                                            "currency": {"name": "U$S"},
                                            "minimum_stay": 15,
                                        },
                                    },
                                ],
                                "locations": {
                                    "country": [{"name": "Uruguay"}],
                                    "state": [{"name": "Maldonado"}],
                                    "neighbourhood": [{"name": "Barrio Córdoba"}],
                                },
                                "technicalSheet": [
                                    {"field": "property_type_name", "value": "Casa", "text": "Tipo"},
                                ],
                            }
                        ],
                    }
                }
            }
        )
        query = SearchQuery(
            name="maldonado_vac",
            vertical=Vertical.VACATION,
            source="infocasas",
            params={
                "season": "pqenero",
                "check_in": "2027-01-05",
                "check_out": "2027-01-12",
                "guests": 4,
            },
        )
        summaries, last_page = parse_listing_page(
            html,
            query=query,
            base_url="https://www.infocasas.com.uy/alquiler-temporal/inmuebles/maldonado",
        )

        self.assertEqual(last_page, 3)
        record = summaries[0].prefetched_record
        assert record is not None
        self.assertEqual(record.vertical, Vertical.VACATION)
        self.assertEqual(record.currency, "USD")
        self.assertEqual(record.price_amount, 600.0)
        assert record.vacation is not None
        self.assertEqual(record.vacation.guests, 7)
        self.assertEqual(record.vacation.nightly_price, 600.0)
        self.assertEqual(record.vacation.total_stay_price, 4200.0)
        self.assertEqual(record.vacation.min_nights, 7)

    def test_detail_fallback_extracts_area_and_expenses_from_description(self) -> None:
        html = _wrap_next_data(
            {
                "data": {
                    "id": 999,
                    "title": "Monoambiente céntrico",
                    "description": "Superficie 43 m²<br>Gastos comunes estimados: $4.500&nbsp;mensuales",
                    "price": {"amount": 25000, "currency": {"name": "$"}},
                    "m2Built": 0,
                    "commonExpenses": {"amount": 0, "currency": {"name": "$"}},
                    "locations": {"neighbourhood": [{"name": "Cordón"}]},
                }
            }
        )
        query = SearchQuery(name="test", vertical=Vertical.PERMANENT, source="infocasas")
        record = parse_detail_page(html, url="https://www.infocasas.com.uy/test/999", query=query)
        self.assertEqual(record.area_m2, 43.0)
        assert record.permanent is not None
        self.assertEqual(record.permanent.common_expenses_amount, 4500.0)
        self.assertEqual(record.permanent.common_expenses_currency, "UYU")

    def test_fetch_summaries_respects_max_pages_and_survives_single_page_error(self) -> None:
        base_url = "https://www.infocasas.com.uy/alquiler/inmuebles/montevideo/1-dormitorio"
        page1 = _wrap_next_data(
            {
                "fetchResult": {
                    "searchFast": {
                        "paginatorInfo": {"currentPage": 1, "lastPage": 50},
                        "data": [
                            {
                                "id": 1,
                                "title": "Apto 1",
                                "link": "/a/1",
                                "price": {"amount": 25000, "currency": {"name": "$"}},
                            }
                        ],
                    }
                }
            }
        )
        page3 = _wrap_next_data(
            {
                "fetchResult": {
                    "searchFast": {
                        "paginatorInfo": {"currentPage": 3, "lastPage": 50},
                        "data": [
                            {
                                "id": 3,
                                "title": "Apto 3",
                                "link": "/a/3",
                                "price": {"amount": 27000, "currency": {"name": "$"}},
                            }
                        ],
                    }
                }
            }
        )
        fake_http = FakeHttpClient(
            pages={base_url: page1, f"{base_url}/pagina3": page3},
            fail_urls={f"{base_url}/pagina2"},
        )
        query = SearchQuery(
            name="mvd",
            vertical=Vertical.PERMANENT,
            source="infocasas",
            params={"base_url": base_url, "max_pages": 3},
        )
        adapter = InfoCasasAdapter()
        summaries = asyncio.run(adapter.fetch_summaries(query, fake_http))  # type: ignore[arg-type]

        self.assertEqual(len(fake_http.requested_urls), 3)
        self.assertEqual([s.external_id for s in summaries], ["1", "3"])


if __name__ == "__main__":
    unittest.main()
