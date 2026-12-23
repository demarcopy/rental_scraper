"""Tests para el auditor visual integrado con Gemini Vision (configuración, API y endpoints HTTP)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from rentals.core.models import ListingRecord, SearchQuery
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import SourceRegistry
from rentals.web.ai_auditor import (
    DEFAULT_GEMINI_MODEL,
    audit_listings_with_gemini,
    get_ai_status,
    load_gemini_config,
)
from rentals.web.evaluation import evaluate_listings
from rentals.web.exporter import AIReviewsStore
from rentals.web.server import create_server


class GeminiAuditorTestCase(unittest.TestCase):
    def test_load_gemini_config_priority_env_over_dotenv_and_venv_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL"}}

            with mock.patch.dict(os.environ, clean_env, clear=True):
                # 1. Sin nada configurado
                cfg = load_gemini_config(root)
                self.assertFalse(cfg["configured"])
                self.assertEqual(cfg["model"], DEFAULT_GEMINI_MODEL)

                # 2. .venv/.env funciona como fallback
                venv_dir = root / ".venv"
                venv_dir.mkdir(parents=True, exist_ok=True)
                (venv_dir / ".env").write_text('GEMINI_API_KEY="venv-secret-key"\nGEMINI_MODEL=gemini-2.5-pro\n', encoding="utf-8")
                cfg = load_gemini_config(root)
                self.assertTrue(cfg["configured"])
                self.assertEqual(cfg["api_key"], "venv-secret-key")
                self.assertEqual(cfg["model"], "gemini-2.5-pro")
                self.assertEqual(cfg["key_source"], ".venv/.env")

                # 3. .env en raíz tiene prioridad sobre .venv/.env
                (root / ".env").write_text("GEMINI_API_KEY=root-secret-key\n", encoding="utf-8")
                cfg = load_gemini_config(root)
                self.assertEqual(cfg["api_key"], "root-secret-key")
                self.assertEqual(cfg["key_source"], ".env")

                # 4. Variable de entorno activa tiene máxima prioridad
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "env-secret-key", "GEMINI_MODEL": "gemini-2.5-flash"}, clear=False):
                    cfg = load_gemini_config(root)
                    self.assertEqual(cfg["api_key"], "env-secret-key")
                    self.assertEqual(cfg["model"], "gemini-2.5-flash")
                    self.assertEqual(cfg["key_source"], "env")

                    # get_ai_status nunca expone la api_key
                    status = get_ai_status(root)
                    self.assertTrue(status["configured"])
                    self.assertNotIn("api_key", status)
                    self.assertNotIn("env-secret-key", json.dumps(status))

    def test_audit_listings_with_gemini_mock_transport_and_skip_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = evaluate_listings(
                [
                    {
                        "source": "infocasas",
                        "external_id": "555",
                        "url": "https://infocasas.com.uy/555",
                        "title": "Monoambiente reciclado con balcón",
                        "description": "Cocina nueva, mucha luz, acepta ANDA.",
                        "neighborhood": "Cordón",
                        "property_type": "Apartamento",
                        "bedrooms": 0,
                        "area_m2": 34.0,
                        "currency": "UYU",
                        "price_amount": 22000.0,
                        "common_expenses_amount": 3100.0,
                        "common_expenses_currency": "UYU",
                        "condition": "Excelente",
                        "images": [
                            "https://cdn.example/foto1.jpg",
                            "https://cdn.example/foto2.jpg",
                        ],
                    }
                ]
            )

            seen_requests: list[str] = []

            def handler(request: httpx.Request) -> httpx.Response:
                url = str(request.url)
                seen_requests.append(url)
                if "cdn.example" in url:
                    return httpx.Response(
                        200,
                        headers={"content-type": "image/jpeg"},
                        content=b"\xff\xd8\xff\xe0" + b"A" * 1500,
                    )
                if "generativelanguage.googleapis.com" in url:
                    self.assertEqual(request.url.params.get("key"), "test-api-key")
                    body = json.loads(request.content.decode("utf-8"))
                    parts = body["contents"][0]["parts"]
                    # 1 prompt text + 2 inline_data images
                    self.assertEqual(len(parts), 3)
                    self.assertIn("inline_data", parts[1])
                    gemini_json = {
                        "visual_score": 8.7,
                        "kitchen_bath": 9.0,
                        "natural_light": 8.5,
                        "condition_visual": 8.6,
                        "recommendation": "visitar",
                        "verdict": "Cocina moderna con buena mesada y balcón muy luminoso.",
                        "red_flags": ["Sin placar visible en la foto"],
                    }
                    return httpx.Response(
                        200,
                        json={
                            "candidates": [
                                {"content": {"parts": [{"text": json.dumps(gemini_json)}]}}
                            ]
                        },
                    )
                return httpx.Response(404)

            transport = httpx.MockTransport(handler)
            res = asyncio.run(
                audit_listings_with_gemini(
                    items,
                    project_root=root,
                    api_key="test-api-key",
                    model="gemini-2.5-flash",
                    max_photos_per_listing=4,
                    skip_existing=True,
                    transport=transport,
                )
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["audited"], 1)
            self.assertEqual(res["skipped"], 0)
            self.assertEqual(res["errors"], 0)
            self.assertEqual(res["total_reviews"], 1)

            stored = AIReviewsStore(root).load_all()
            self.assertIn("infocasas:555", stored)
            self.assertEqual(stored["infocasas:555"]["visual_score"], 8.7)
            self.assertEqual(stored["infocasas:555"]["kitchen_bath"], 9.0)
            self.assertEqual(stored["infocasas:555"]["photos_analyzed"], 2)

            # Segunda corrida con skip_existing=True no llama a la API
            before_count = len(seen_requests)
            res2 = asyncio.run(
                audit_listings_with_gemini(
                    items,
                    project_root=root,
                    api_key="test-api-key",
                    skip_existing=True,
                    transport=transport,
                )
            )
            self.assertEqual(res2["audited"], 0)
            self.assertEqual(res2["skipped"], 1)
            self.assertEqual(len(seen_requests), before_count)

    def test_audit_raises_without_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_API_KEY", "GOOGLE_API_KEY"}}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                with self.assertRaises(ValueError):
                    asyncio.run(audit_listings_with_gemini([{"source": "infocasas", "external_id": "1"}], project_root=root))

    def test_ai_status_and_audit_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web").mkdir()
            (root / "web" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            config_path = root / "searches.yaml"
            config_path.write_text("database_path: data/rentals.db\nsearches: []\n", encoding="utf-8")

            with SQLiteRepository(root / "data" / "rentals.db") as repo:
                q = SearchQuery(name="test", source="infocasas")
                run_id = repo.start_run(q)
                repo.upsert_listing(
                    ListingRecord(
                        source="infocasas",
                        external_id="999",
                        url="https://infocasas.com.uy/999",
                        title="Apto moderno en Pocitos",
                        neighborhood="Pocitos",
                        city="Montevideo",
                        property_type="Apartamento",
                        bedrooms=1,
                        area_m2=42.0,
                        currency="UYU",
                        price_amount=26000.0,
                        common_expenses_amount=3500.0,
                        common_expenses_currency="UYU",
                        images=["https://cdn.example/999.jpg"],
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

            clean_env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_API_KEY", "GOOGLE_API_KEY"}}
            try:
                with mock.patch.dict(os.environ, clean_env, clear=True), httpx.Client(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False
                ) as client:
                    # 1. Sin API key configurada
                    st = client.get("/api/ai-reviews/status")
                    self.assertEqual(st.status_code, 200)
                    st_data = st.json()
                    self.assertFalse(st_data["configured"])
                    self.assertNotIn("api_key", st_data)

                    # 2. POST /api/ai-reviews/audit sin key devuelve 400
                    bad = client.post("/api/ai-reviews/audit", json={"item_keys": ["infocasas:999"]})
                    self.assertEqual(bad.status_code, 400)
                    self.assertIn("GEMINI_API_KEY", bad.json()["error"])

                    # 3. Con .env configurado y auditor mockeado devuelve 200 y persiste
                    (root / ".env").write_text("GEMINI_API_KEY=fake-secret-999\n", encoding="utf-8")
                    st2 = client.get("/api/ai-reviews/status").json()
                    self.assertTrue(st2["configured"])
                    self.assertEqual(st2["key_source"], ".env")
                    self.assertNotIn("fake-secret-999", json.dumps(st2))

                    async def _fake_audit(items, **kwargs):
                        AIReviewsStore(root).upsert_reviews(
                            {
                                "infocasas:999": {
                                    "visual_score": 9.1,
                                    "kitchen_bath": 9.3,
                                    "natural_light": 9.0,
                                    "condition_visual": 9.0,
                                    "recommendation": "visitar",
                                    "verdict": "Excelente luz y terminaciones modernas.",
                                    "red_flags": [],
                                }
                            }
                        )
                        return {
                            "ok": True,
                            "model": "gemini-2.5-flash",
                            "audited": 1,
                            "skipped": 0,
                            "errors": 0,
                            "error_details": [],
                            "total_reviews": 1,
                        }

                    with mock.patch("rentals.web.server.audit_listings_with_gemini", side_effect=_fake_audit):
                        ok_resp = client.post(
                            "/api/ai-reviews/audit",
                            json={"item_keys": ["infocasas:999"], "skip_existing": True},
                        )
                    self.assertEqual(ok_resp.status_code, 200)
                    self.assertEqual(ok_resp.json()["audited"], 1)

                    listings = client.get("/api/listings").json()["items"]
                    self.assertEqual(listings[0]["ai_review"]["visual_score"], 9.1)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
