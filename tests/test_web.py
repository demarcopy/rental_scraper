"""Pruebas de integración HTTP para el servidor web local y perfiles guardados."""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.http import AsyncHttpClient
from rentals.core.models import ListingRecord, ListingSummary, SearchQuery
from rentals.sources.base import SourceAdapter
from rentals.sources.registry import SourceRegistry
from rentals.web.evaluation import evaluate_listings
from rentals.web.server import create_server


class FakePortalAdapter(SourceAdapter):
    name = "fakeportal"

    async def fetch_summaries(self, query: SearchQuery, http: AsyncHttpClient) -> list[ListingSummary]:
        mvd = ListingRecord(
            source=self.name,
            external_id="perm-10",
            url="https://fake.test/perm-10",
            title="Apto luminoso en Pocitos",
            city="Montevideo",
            neighborhood="Pocitos",
            property_type="Apartamento",
            bedrooms=1,
            currency="UYU",
            price_amount=29000,
            area_m2=46,
            amenities=["Garaje", "Terraza"],
            image_url="https://cdn1.infocasas.com.uy/cover.jpg",
            images=[
                "https://cdn1.infocasas.com.uy/cover.jpg",
                "https://cdn1.infocasas.com.uy/living.jpg",
                "https://cdn1.infocasas.com.uy/cocina.jpg",
            ],
            common_expenses_amount=3800,
            common_expenses_currency="UYU",
        )
        maldonado = ListingRecord(
            source=self.name,
            external_id="perm-99",
            url="https://fake.test/perm-99",
            title="Apto en Maldonado colado",
            city="Maldonado",
            neighborhood="Punta del Este",
            property_type="Apartamento",
            bedrooms=1,
            currency="UYU",
            price_amount=28000,
            area_m2=40,
        )
        return [
            ListingSummary(source=self.name, external_id=rec.external_id, url=rec.url, prefetched_record=rec)
            for rec in (mvd, maldonado)
        ]

    async def fetch_detail(
        self,
        summary: ListingSummary,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> ListingRecord:
        assert summary.prefetched_record is not None
        return summary.prefetched_record


class WebServerTestCase(unittest.TestCase):
    def test_web_api_profiles_run_filter_and_clear(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        registry = SourceRegistry()
        registry.register(FakePortalAdapter())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "test.db"
            config_path = tmp_path / "searches.yaml"
            config_path.write_text(
                f"""
database_path: "{db_path.as_posix()}"
searches:
  - name: mvd_1d
    source: fakeportal
    enabled: true
    params:
      city: montevideo
      property_type: apartamentos
      bedrooms: 1
    filters:
      cities: ["Montevideo"]
      property_types: ["Apartamento"]
""".strip(),
                encoding="utf-8",
            )

            server = create_server(
                host="127.0.0.1",
                port=0,
                config_path=config_path,
                project_root=project_root,
                registry=registry,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"

            try:
                with httpx.Client(base_url=base, trust_env=False, timeout=10.0) as client:
                    # HTML principal
                    resp = client.get("/")
                    self.assertEqual(resp.status_code, 200)
                    self.assertIn("Comparador de alquileres", resp.text)

                    # Guardar nuevo perfil desde la API
                    saved = client.post(
                        "/api/profiles",
                        json={
                            "name": "pocitos_hasta32k",
                            "source": "fakeportal",
                            "property_type": "apartamentos",
                            "bedrooms": 1,
                            "max_price_uyu": 32000,
                            "exclude_neighborhoods": "Cerro",
                            "max_pages": 2,
                        },
                    ).json()
                    self.assertTrue(saved["ok"])

                    cfg_data = client.get("/api/config").json()
                    self.assertEqual(len(cfg_data["searches"]), 2)

                    # Disparar corrida del nuevo perfil -> filtra Maldonado y guarda solo Montevideo
                    run_res = client.post("/api/runs", json={"search": "pocitos_hasta32k", "max_pages": 1}).json()
                    self.assertEqual(run_res["summaries_found"], 2)
                    self.assertEqual(run_res["filtered_out"], 1)
                    self.assertEqual(run_res["listings_inserted"], 1)

                    # Listar y filtrar (incluye imágenes y evaluación de niveles)
                    perm_only = client.get("/api/listings", params={"q": "Pocitos"}).json()
                    self.assertEqual(perm_only["total"], 1)
                    self.assertIn("tier_counts", perm_only)
                    first = perm_only["items"][0]
                    self.assertEqual(first["city"], "Montevideo")
                    self.assertEqual(first["amenities"], ["Garaje", "Terraza"])
                    self.assertEqual(len(first["images"]), 3)
                    self.assertIn("evaluation", first)
                    self.assertIn(first["evaluation"]["tier"], {"optimo", "bueno", "aceptable", "revisar"})
                    self.assertIn("estado", first["evaluation"]["scores"])
                    self.assertIn("luz", first["evaluation"]["scores"])

                    # Filtros disponibles
                    filters = client.get("/api/filters").json()
                    self.assertEqual(filters["neighborhoods"], ["Pocitos"])

                    # Eliminar perfil creado y vaciar DB
                    deleted = client.post("/api/profiles/delete", json={"name": "pocitos_hasta32k"}).json()
                    self.assertTrue(deleted["ok"])

                    cleared = client.post("/api/db/clear", json={}).json()
                    self.assertTrue(cleared["ok"])
                    self.assertEqual(client.get("/api/listings").json()["total"], 0)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_evaluation_ranks_modern_bright_unit_above_cheap_deteriorated_unit(self) -> None:
        items = [
            {
                "external_id": "modern",
                "title": "Monoambiente a estrenar muy luminoso",
                "description": "Reciclado a nuevo, porcelanato, cocina equipada, balcón y aire acondicionado.",
                "neighborhood": "Cordón",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 22000,
                "common_expenses_amount": 2500,
                "common_expenses_currency": "UYU",
                "area_m2": 32,
                "condition": "A estrenar",
                "construction_year": 2024,
                "disposition": "Al frente",
                "orientation": "Norte",
                "floor": "6",
                "images": ["https://img/1.jpg", "https://img/2.jpg", "https://img/3.jpg", "https://img/4.jpg"],
                "latitude": -34.9,
                "longitude": -56.17,
            },
            {
                "external_id": "cheap_ugly",
                "title": "Monoambiente económico",
                "description": "Apto interior planta baja interior, original de época, a reciclar.",
                "neighborhood": "Cordón",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 15000,
                "common_expenses_amount": None,
                "area_m2": 34,
                "condition": "A reciclar",
                "construction_year": 1965,
                "disposition": "Interior",
                "floor": "PB",
                "images": ["https://img/only1.jpg"],
            },
            {
                "external_id": "ref",
                "title": "Monoambiente estándar",
                "description": "Buen estado general.",
                "neighborhood": "Cordón",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 21500,
                "common_expenses_amount": 3000,
                "common_expenses_currency": "UYU",
                "area_m2": 30,
                "condition": "Buen estado",
                "images": ["https://img/a.jpg", "https://img/b.jpg"],
            },
        ]
        evaluated = {row["external_id"]: row["evaluation"] for row in evaluate_listings(items)}
        self.assertGreater(evaluated["modern"]["overall_score"], evaluated["cheap_ugly"]["overall_score"] + 25)
        self.assertGreater(evaluated["modern"]["scores"]["estado"], 8.5)
        self.assertLess(evaluated["cheap_ugly"]["scores"]["estado"], 4.0)


if __name__ == "__main__":
    unittest.main()
