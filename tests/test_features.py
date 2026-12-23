"""Tests para garantías, historial de bajas de precio, puntos clave (POI) y corrida masiva."""

from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from rentals.core.geo import PointOfInterest, PointsOfInterestStore
from rentals.core.models import ListingRecord, ListingSummary, SearchQuery
from rentals.core.storage import SQLiteRepository
from rentals.sources.base import SourceAdapter
from rentals.sources.registry import SourceRegistry
from rentals.web.evaluation import evaluate_listings
from rentals.web.server import create_server


class _MiniAdapter(SourceAdapter):
    def __init__(self, source_name: str) -> None:
        self.name = source_name

    async def fetch_summaries(self, query, http):
        return [
            ListingSummary(
                source=self.name,
                external_id=f"{self.name}-1",
                url=f"https://{self.name}.example/1",
                title=f"Monoambiente luminoso en Cordón ({self.name})",
                currency="UYU",
                price_amount=22000.0,
            )
        ]

    async def fetch_detail(self, summary, query, http):
        return ListingRecord(
            source=self.name,
            external_id=summary.external_id,
            url=summary.url,
            title=summary.title,
            description="Acepta garantía ANDA, CGN y Porto Seguro. Muy luminoso al frente.",
            city="Montevideo",
            neighborhood="Cordón",
            property_type="Apartamento",
            bedrooms=0,
            area_m2=34.0,
            currency="UYU",
            price_amount=22000.0,
            common_expenses_amount=3200.0,
            common_expenses_currency="UYU",
            latitude=-34.903,
            longitude=-56.178,
        )


class HighImpactFeaturesTestCase(unittest.TestCase):
    def test_guarantees_new_badge_price_drop_and_poi_distances(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "test.db"

            # Guardar 2 snapshots con baja de precio en SQLite
            with SQLiteRepository(db_path) as repo:
                run1 = repo.start_run(SearchQuery(name="p1", source="infocasas"))
                rec1 = ListingRecord(
                    source="infocasas",
                    external_id="drop-1",
                    url="https://example.test/drop-1",
                    title="Apto moderno en Cordón",
                    description="Garantías aceptadas: ANDA, Porto Seguro y Sura.",
                    city="Montevideo",
                    neighborhood="Cordón",
                    property_type="Apartamento",
                    bedrooms=1,
                    area_m2=42.0,
                    currency="UYU",
                    price_amount=25000.0,
                    latitude=-34.903,
                    longitude=-56.178,
                )
                repo.upsert_listing(rec1, run_id=run1, seen_at="2026-12-20T12:00:00+00:00")

                rec1_drop = ListingRecord(
                    source="infocasas",
                    external_id="drop-1",
                    url="https://example.test/drop-1",
                    title="Apto moderno en Cordón",
                    description="Garantías aceptadas: ANDA, Porto Seguro y Sura.",
                    city="Montevideo",
                    neighborhood="Cordón",
                    property_type="Apartamento",
                    bedrooms=1,
                    area_m2=42.0,
                    currency="UYU",
                    price_amount=22500.0,
                    latitude=-34.903,
                    longitude=-56.178,
                )
                repo.upsert_listing(rec1_drop, run_id=run1, seen_at="2026-12-22T12:00:00+00:00")
                items, _ = repo.list_listings(limit=10)
                history = repo.get_price_history_summary()

            self.assertEqual(history[("infocasas", "drop-1")]["price_drop_uyu"], 2500)
            self.assertEqual(history[("infocasas", "drop-1")]["price_drop_pct"], 10.0)

            poi_store = PointsOfInterestStore(root)
            poi_store.add_point(
                PointOfInterest(
                    nombre="Trabajo Centro",
                    latitud=-34.906,
                    longitud=-56.186,
                    categoria="Trabajo",
                )
            )

            now = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)
            # Forzar first_seen_at reciente (hace 6h)
            items[0]["first_seen_at"] = (now - timedelta(hours=6)).isoformat()

            evaluated = evaluate_listings(
                items,
                poi_store=poi_store,
                price_history=history,
                now=now,
            )
            ev = evaluated[0]["evaluation"]

            self.assertEqual(ev["guarantees"], ["ANDA", "Porto", "Sura"])
            self.assertTrue(ev["is_new"])
            self.assertEqual(ev["price_drop_uyu"], 2500)
            self.assertEqual(ev["price_drop_pct"], 10.0)
            self.assertTrue(any("Bajó" in p for p in ev["pros"]))
            self.assertEqual(ev["nearest_poi_name"], "Trabajo Centro")
            self.assertIsNotNone(ev["nearest_poi_m"])
            self.assertGreater(ev["nearest_poi_m"], 400)
            self.assertLess(ev["nearest_poi_m"], 1200)
            self.assertGreaterEqual(ev["nearest_poi_walk_min"], 5)

    def test_poi_endpoints_and_run_all_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web").mkdir()
            (root / "web" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            config_path = root / "searches.yaml"
            config_path.write_text(
                """
database_path: data/test.db
searches:
  - name: p_info
    source: infocasas
    enabled: true
    params:
      max_pages: 1
    filters:
      cities: [Montevideo]
  - name: p_galli
    source: gallito
    enabled: true
    params:
      max_pages: 1
    filters:
      cities: [Montevideo]
""".strip(),
                encoding="utf-8",
            )

            registry = SourceRegistry()
            registry.register(_MiniAdapter("infocasas"))
            registry.register(_MiniAdapter("gallito"))

            server = create_server(
                host="127.0.0.1",
                port=0,
                config_path=config_path,
                project_root=root,
                registry=registry,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    # Pausar y reactivar un perfil de búsqueda
                    r_tog = client.post("/api/profiles/toggle", json={"name": "p_galli", "enabled": False})
                    self.assertEqual(r_tog.status_code, 200)
                    self.assertFalse(r_tog.json()["enabled"])
                    r_cfg = client.get("/api/config")
                    p_galli = next(s for s in r_cfg.json()["searches"] if s["name"] == "p_galli")
                    self.assertFalse(p_galli["enabled"])
                    r_tog2 = client.post("/api/profiles/toggle", json={"name": "p_galli", "enabled": True})
                    self.assertEqual(r_tog2.status_code, 200)

                    # Ejecutar todos los perfiles
                    r_all = client.post("/api/runs/all", json={"max_pages": 1})
                    self.assertEqual(r_all.status_code, 200)
                    body_all = r_all.json()
                    self.assertEqual(body_all["profiles_run"], 2)
                    self.assertEqual(body_all["listings_inserted"], 2)

                    # Guardar POI
                    r_poi = client.post(
                        "/api/geo/poi",
                        json={"nombre": "Facultad", "latitud": -34.918, "longitud": -56.166, "categoria": "Estudio"},
                    )
                    self.assertEqual(r_poi.status_code, 200)
                    self.assertEqual(r_poi.json()["total"], 1)

                    # Verificar que /api/listings devuelve garantías + distancia al POI
                    r_list = client.get("/api/listings?dedupe=0&limit=50")
                    self.assertEqual(r_list.status_code, 200)
                    data = r_list.json()
                    self.assertEqual(data["pois_configured"], 1)
                    self.assertEqual(len(data["items"]), 2)
                    ev = data["items"][0]["evaluation"]
                    self.assertIn("ANDA", ev["guarantees"])
                    self.assertIn("CGN", ev["guarantees"])
                    self.assertIn("Porto", ev["guarantees"])
                    self.assertEqual(ev["nearest_poi_name"], "Facultad")

                    # Borrar POI
                    r_del = client.post("/api/geo/poi/delete", json={"nombre": "Facultad"})
                    self.assertEqual(r_del.status_code, 200)
                    self.assertEqual(r_del.json()["total"], 0)

                    # Guardar, listar y borrar perfil de filtros
                    r_pre = client.post(
                        "/api/filter-presets",
                        json={
                            "name": "Mi preset",
                            "is_default": True,
                            "activePrefs": ["good_condition", "terrace"],
                            "filters": {"sort": "match"},
                            "extraFilters": {"maxGc": "4000", "amenities": ["Aire acond."]},
                        },
                    )
                    self.assertEqual(r_pre.status_code, 200)
                    self.assertEqual(r_pre.json()["total"], 1)

                    r_pre_get = client.get("/api/filter-presets")
                    self.assertEqual(r_pre_get.status_code, 200)
                    self.assertEqual(r_pre_get.json()["presets"][0]["name"], "Mi preset")
                    self.assertTrue(r_pre_get.json()["presets"][0]["is_default"])

                    r_pre_del = client.post("/api/filter-presets/delete", json={"name": "Mi preset"})
                    self.assertEqual(r_pre_del.status_code, 200)
                    self.assertEqual(r_pre_del.json()["total"], 0)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
