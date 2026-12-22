"""Pruebas unitarias y de API para zonas geográficas a evitar (CSV + GeoJSON)."""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.geo import AvoidCircle, AvoidZonesStore, point_in_polygon
from rentals.sources.registry import SourceRegistry
from rentals.web.evaluation import evaluate_listings
from rentals.web.server import create_server


class GeoAvoidZonesTestCase(unittest.TestCase):
    def test_circle_and_polygon_crud_and_point_evaluation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AvoidZonesStore(Path(tmp))
            store.add_circle(
                AvoidCircle(
                    nombre="Esquina ruidosa",
                    latitud=-34.9010,
                    longitud=-56.1790,
                    radio_m=300,
                    peso=10,
                    motivo="Mucho tránsito",
                )
            )
            store.add_polygon(
                nombre="Manzana a evitar",
                points_latlon=[
                    (-34.910, -56.195),
                    (-34.910, -56.185),
                    (-34.905, -56.185),
                    (-34.905, -56.195),
                ],
                peso=9,
                motivo="Preferencia personal",
            )

            payload = store.list_payload()
            self.assertEqual(payload["total"], 2)
            self.assertEqual(len(payload["circles"]), 1)
            self.assertEqual(len(payload["polygons"]), 1)

            # Punto dentro del círculo (~110m del centro)
            hits_circle = store.evaluate_point(-34.9020, -56.1790)
            self.assertEqual(len(hits_circle), 1)
            self.assertEqual(hits_circle[0].nombre, "Esquina ruidosa")
            self.assertGreater(hits_circle[0].penalty, 7.0)

            # Punto dentro del polígono
            hits_poly = store.evaluate_point(-34.9075, -56.1900)
            self.assertEqual(len(hits_poly), 1)
            self.assertEqual(hits_poly[0].nombre, "Manzana a evitar")
            self.assertEqual(hits_poly[0].penalty, 9.0)

            # Punto lejano sin penalización
            self.assertEqual(store.evaluate_point(-34.8900, -56.1000), [])

            # Eliminar ambas zonas
            self.assertTrue(store.delete_zone(kind="circle", nombre="Esquina ruidosa"))
            self.assertTrue(store.delete_zone(kind="polygon", nombre="Manzana a evitar"))
            self.assertEqual(store.list_payload()["total"], 0)

    def test_point_in_polygon_respects_interior_hole(self) -> None:
        outer = [(-34.92, -56.20), (-34.92, -56.16), (-34.88, -56.16), (-34.88, -56.20)]
        hole = [(-34.905, -56.185), (-34.905, -56.175), (-34.895, -56.175), (-34.895, -56.185)]
        self.assertTrue(point_in_polygon(-34.915, -56.190, [outer, hole]))
        self.assertFalse(point_in_polygon(-34.900, -56.180, [outer, hole]))

    def test_evaluation_penalizes_and_flags_avoid_zone_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AvoidZonesStore(Path(tmp))
            store.add_circle(
                AvoidCircle(
                    nombre="Zona ruidosa",
                    latitud=-34.9010,
                    longitud=-56.1790,
                    radio_m=500,
                    peso=10,
                    motivo="Tránsito nocturno",
                )
            )
            base_item = {
                "title": "Monoambiente a estrenar",
                "description": "Luminoso y moderno",
                "neighborhood": "Cordón",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 22000,
                "common_expenses_amount": 2500,
                "common_expenses_currency": "UYU",
                "area_m2": 32,
                "condition": "A estrenar",
                "disposition": "Al frente",
                "images": ["https://img/1.jpg", "https://img/2.jpg", "https://img/3.jpg"],
            }
            items = [
                {**base_item, "external_id": "outside", "latitude": -34.9120, "longitude": -56.1500},
                {**base_item, "external_id": "inside", "latitude": -34.9011, "longitude": -56.1790},
            ]
            evaluated = {r["external_id"]: r["evaluation"] for r in evaluate_listings(items, avoid_store=store)}
            self.assertFalse(evaluated["outside"]["in_avoid_zone"])
            self.assertTrue(evaluated["inside"]["in_avoid_zone"])
            self.assertLess(evaluated["inside"]["overall_score"], evaluated["outside"]["overall_score"] - 25)
            self.assertTrue(any("Zona a evitar: Zona ruidosa" in a for a in evaluated["inside"]["alerts"]))

    def test_geo_api_endpoints_save_list_and_delete(self) -> None:
        real_web_dir = Path(__file__).resolve().parents[1] / "web"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Reusar carpeta web del repo en un proyecto temporal aislado
            (root / "web").mkdir()
            for fname in ("index.html", "styles.css", "app.js"):
                (root / "web" / fname).write_text((real_web_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")

            cfg_path = root / "searches.yaml"
            cfg_path.write_text(f'database_path: "{(root / "test.db").as_posix()}"\nsearches: []\n', encoding="utf-8")

            server = create_server(
                host="127.0.0.1",
                port=0,
                config_path=cfg_path,
                project_root=root,
                registry=SourceRegistry(),
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10.0) as client:
                    res_add = client.post(
                        "/api/geo/avoid",
                        json={
                            "kind": "polygon",
                            "nombre": "Poligono test",
                            "points": [[-34.91, -56.19], [-34.91, -56.18], [-34.90, -56.18]],
                            "motivo": "Prueba",
                        },
                    )
                    self.assertEqual(res_add.status_code, 200)
                    self.assertEqual(res_add.json()["total"], 1)

                    res_list = client.get("/api/geo/avoid").json()
                    self.assertEqual(res_list["polygons"][0]["nombre"], "Poligono test")

                    res_del = client.post("/api/geo/avoid/delete", json={"kind": "polygon", "nombre": "Poligono test"})
                    self.assertEqual(res_del.status_code, 200)
                    self.assertEqual(res_del.json()["total"], 0)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
