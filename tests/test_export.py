"""Tests para exportación de shortlist (HTML + paquete IA + ZIP) e importación de evaluación visual IA."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from rentals.core.models import ListingRecord, SearchQuery
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import SourceRegistry
from rentals.web.evaluation import evaluate_listings
from rentals.web.exporter import AIReviewsStore, build_export_bundle
from rentals.web.server import create_server


class ExportAndAIReviewTestCase(unittest.TestCase):
    def test_build_export_bundle_and_ai_review_markdown_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = evaluate_listings(
                [
                    {
                        "source": "infocasas",
                        "external_id": "101",
                        "url": "https://infocasas.com.uy/101",
                        "title": "Monoambiente luminoso en Cordón",
                        "description": "Reciclado a nuevo, acepta ANDA y Porto.",
                        "neighborhood": "Cordón",
                        "property_type": "Apartamento",
                        "bedrooms": 0,
                        "area_m2": 36.0,
                        "currency": "UYU",
                        "price_amount": 21000.0,
                        "common_expenses_amount": 3200.0,
                        "common_expenses_currency": "UYU",
                        "condition": "Excelente",
                        "latitude": -34.903,
                        "longitude": -56.178,
                        "images": ["https://img.example/1.jpg", "https://img.example/2.jpg"],
                    }
                ]
            )

            # Importar respuesta Markdown completa de una IA con bloque JSON
            store = AIReviewsStore(root)
            ai_markdown = """
            Aquí va mi ranking visual:
            1. `infocasas:101` se ve impecable.

            ```json
            [
              {
                "key": "infocasas:101",
                "visual_score": 8.9,
                "kitchen_bath": 9.0,
                "natural_light": 8.8,
                "recommendation": "visitar",
                "verdict": "Cocina nueva con anafe, mucha luz natural.",
                "red_flags": []
              }
            ]
            ```
            """
            imported, reviews = store.import_raw_text(ai_markdown)
            self.assertEqual(imported, 1)
            self.assertEqual(reviews["infocasas:101"]["visual_score"], 8.9)

            def _fake_downloader(itms, photos_dir: Path, max_per: int):
                sub = photos_dir / "cordon_infocasas_101"
                sub.mkdir(parents=True, exist_ok=True)
                (sub / "01.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 1200)
                return {"infocasas:101": ["fotos/cordon_infocasas_101/01.jpg"]}, 1

            result = build_export_bundle(
                items,
                exports_dir=root / "exports",
                label="favoritas",
                notes={"infocasas:101": {"status": "contactado", "note": "Mandé WhatsApp"}},
                ai_reviews=reviews,
                download_photos=True,
                photo_downloader=_fake_downloader,
            )
            self.assertEqual(result["listings_count"], 1)
            self.assertEqual(result["photos_downloaded"], 1)

            bundle_dir = Path(result["folder_path"])
            datos = json.loads((bundle_dir / "datos.json").read_text(encoding="utf-8"))
            self.assertEqual(datos[0]["user_note"], "Mandé WhatsApp")
            self.assertEqual(datos[0]["ai_review"]["visual_score"], 8.9)
            self.assertEqual(datos[0]["local_photos"], ["fotos/cordon_infocasas_101/01.jpg"])

            prompt_txt = (bundle_dir / "prompt_evaluacion.md").read_text(encoding="utf-8")
            self.assertIn("infocasas:101", prompt_txt)
            self.assertIn("visual_score", prompt_txt)

            html_txt = (bundle_dir / "comparativo.html").read_text(encoding="utf-8")
            self.assertIn("Visual IA: 8.9/10", html_txt)
            self.assertIn("wa.me/?text=", html_txt)

            zip_path = root / "exports" / result["zip_filename"]
            self.assertTrue(zip_path.exists())
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                self.assertTrue(any(n.endswith("datos.json") for n in names))
                self.assertTrue(any(n.endswith("prompt_evaluacion.md") for n in names))
                self.assertTrue(any(n.endswith("comparativo.html") for n in names))
                self.assertTrue(any(n.endswith("01.jpg") for n in names))

    def test_export_and_ai_review_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web").mkdir()
            (root / "web" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            config_path = root / "searches.yaml"
            config_path.write_text("database_path: data/test.db\nsearches: []\n", encoding="utf-8")

            with SQLiteRepository(root / "data" / "test.db") as repo:
                run_id = repo.start_run(SearchQuery(name="test", source="casasweb"))
                repo.upsert_listing(
                    ListingRecord(
                        source="casasweb",
                        external_id="CW100",
                        url="https://casasweb.com/CW100",
                        title="Monoambiente moderno Buceo",
                        description="Excelente estado, acepta Porto.",
                        city="Montevideo",
                        neighborhood="Buceo",
                        property_type="Apartamento",
                        bedrooms=0,
                        area_m2=35.0,
                        currency="UYU",
                        price_amount=20000.0,
                        common_expenses_amount=3000.0,
                        common_expenses_currency="UYU",
                    ),
                    run_id=run_id,
                )

            server = create_server(
                host="127.0.0.1",
                port=0,
                config_path=config_path,
                project_root=root,
                registry=SourceRegistry(),
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    # Importar evaluación IA
                    r_ai = client.post(
                        "/api/ai-reviews",
                        json={
                            "raw_text": '[{"key":"casasweb:CW100","visual_score":9.1,"recommendation":"visitar","verdict":"Impecable luz"}]'
                        },
                    )
                    self.assertEqual(r_ai.status_code, 200)
                    self.assertEqual(r_ai.json()["imported"], 1)

                    # Verificar que /api/listings incluye ai_review
                    r_list = client.get("/api/listings")
                    self.assertEqual(r_list.status_code, 200)
                    self.assertEqual(r_list.json()["items"][0]["ai_review"]["visual_score"], 9.1)

                    # Exportar sin descargar fotos externas
                    r_exp = client.post(
                        "/api/export",
                        json={
                            "label": "favoritas",
                            "item_keys": ["casasweb:CW100"],
                            "download_photos": False,
                            "notes": {"casasweb:CW100": {"status": "por_contactar", "note": "Ver jueves"}},
                        },
                    )
                    self.assertEqual(r_exp.status_code, 200)
                    exp_data = r_exp.json()
                    self.assertEqual(exp_data["listings_count"], 1)

                    # Descargar ZIP y abrir HTML
                    r_zip = client.get(exp_data["download_zip_url"])
                    self.assertEqual(r_zip.status_code, 200)
                    self.assertIn("application/zip", r_zip.headers["content-type"])

                    r_html = client.get(exp_data["open_html_url"])
                    self.assertEqual(r_html.status_code, 200)
                    self.assertIn("Visual IA: 9.1/10", r_html.text)

                    # Path traversal codificado debe fallar con 404
                    r_bad = client.get("/api/exports/%2e%2e/%2e%2e/searches.yaml")
                    self.assertEqual(r_bad.status_code, 404)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
