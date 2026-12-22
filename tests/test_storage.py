"""Pruebas de persistencia SQLite, snapshots de precio, perfiles YAML y exportación."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.config import delete_search_profile, load_config, save_search_profile
from rentals.core.models import ListingRecord, SearchFilters, SearchQuery
from rentals.core.storage import SQLiteRepository


class StorageTestCase(unittest.TestCase):
    def test_upsert_tracks_price_history_only_on_change_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rentals.db"
            query = SearchQuery(name="mvd_1d", source="infocasas")
            with SQLiteRepository(db_path) as repo:
                run1 = repo.start_run(query)
                rec1 = ListingRecord(
                    source="infocasas",
                    external_id="100",
                    url="https://example.com/100",
                    title="Apto 1D",
                    city="Montevideo",
                    neighborhood="Cordón",
                    property_type="Apartamento",
                    bedrooms=1,
                    currency="$",
                    price_amount=28000,
                    area_m2=42,
                    common_expenses_amount=3000,
                    common_expenses_currency="$",
                )
                inserted, updated, snap = repo.upsert_listing(rec1, run_id=run1)
                self.assertTrue(inserted)
                self.assertFalse(updated)
                self.assertTrue(snap)

                # Misma data -> no crea un segundo snapshot innecesario
                run2 = repo.start_run(query)
                inserted2, updated2, snap2 = repo.upsert_listing(rec1, run_id=run2)
                self.assertFalse(inserted2)
                self.assertFalse(updated2)
                self.assertFalse(snap2)

                # Baja de precio -> marca actualizado y guarda nuevo snapshot
                rec_cheaper = ListingRecord(
                    source="infocasas",
                    external_id="100",
                    url="https://example.com/100",
                    title="Apto 1D",
                    city="Montevideo",
                    neighborhood="Cordón",
                    property_type="Apartamento",
                    bedrooms=1,
                    currency="$",
                    price_amount=26500,
                    area_m2=42,
                    common_expenses_amount=3000,
                    common_expenses_currency="$",
                )
                inserted3, updated3, snap3 = repo.upsert_listing(rec_cheaper, run_id=run2)
                self.assertFalse(inserted3)
                self.assertTrue(updated3)
                self.assertTrue(snap3)

                stats = repo.get_stats()
                self.assertEqual(stats["snapshots_total"], 2)
                self.assertEqual(stats["groups"][0]["total"], 1)

                csv_out = Path(tmp) / "mvd.csv"
                jsonl_out = Path(tmp) / "mvd.jsonl"
                self.assertEqual(repo.export_listings(csv_out, fmt="csv"), 1)
                self.assertEqual(repo.export_listings(jsonl_out, fmt="jsonl"), 1)

                with csv_out.open(encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertEqual(rows[0]["external_id"], "100")

                lines = [json.loads(line) for line in jsonl_out.read_text(encoding="utf-8").splitlines()]
                self.assertEqual(lines[0]["price_amount"], 26500.0)

    def test_save_and_delete_search_profile_in_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "searches.yaml"
            profile = SearchQuery(
                name="pocitos_1d",
                source="infocasas",
                params={"city": "montevideo", "property_type": "apartamentos", "bedrooms": 1},
                filters=SearchFilters(cities=["Montevideo"], property_types=["Apartamento"], max_price_uyu=32000),
            )
            save_search_profile(cfg_path, profile)

            loaded = load_config(cfg_path, project_root=Path(tmp))
            self.assertEqual(len(loaded.searches), 1)
            self.assertEqual(loaded.searches[0].name, "pocitos_1d")
            self.assertEqual(loaded.searches[0].filters.max_price_uyu, 32000.0)

            self.assertTrue(delete_search_profile(cfg_path, "pocitos_1d"))
            loaded_after = load_config(cfg_path, project_root=Path(tmp))
            self.assertEqual(loaded_after.searches, [])


if __name__ == "__main__":
    unittest.main()
