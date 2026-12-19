"""Pruebas de persistencia SQLite, snapshots de precio y exportación."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.models import (
    ListingRecord,
    PermanentDetails,
    SearchQuery,
    VacationDetails,
    Vertical,
)
from rentals.core.storage import SQLiteRepository


class StorageTestCase(unittest.TestCase):
    def test_permanent_upsert_tracks_price_history_only_on_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rentals.db"
            query = SearchQuery(name="test_perm", vertical=Vertical.PERMANENT, source="infocasas")
            with SQLiteRepository(db_path) as repo:
                run1 = repo.start_run(query)
                rec1 = ListingRecord(
                    source="infocasas",
                    external_id="100",
                    vertical=Vertical.PERMANENT,
                    url="https://example.com/100",
                    title="Apto 1D",
                    city="Montevideo",
                    neighborhood="Cordón",
                    currency="$",
                    price_amount=28000,
                    area_m2=42,
                    permanent=PermanentDetails(common_expenses_amount=3000, common_expenses_currency="$"),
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
                    vertical=Vertical.PERMANENT,
                    url="https://example.com/100",
                    title="Apto 1D",
                    city="Montevideo",
                    neighborhood="Cordón",
                    currency="$",
                    price_amount=26500,
                    area_m2=42,
                    permanent=PermanentDetails(common_expenses_amount=3000, common_expenses_currency="$"),
                )
                inserted3, updated3, snap3 = repo.upsert_listing(rec_cheaper, run_id=run2)
                self.assertFalse(inserted3)
                self.assertTrue(updated3)
                self.assertTrue(snap3)

                stats = repo.get_stats()
                self.assertEqual(stats["snapshots_total"], 2)
                self.assertEqual(stats["groups"][0]["total"], 1)

    def test_vacation_always_creates_snapshot_per_date_window_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rentals.db"
            query = SearchQuery(
                name="pde_verano",
                vertical=Vertical.VACATION,
                source="airbnb",
                params={"check_in": "2027-01-10", "check_out": "2027-01-17", "guests": 2},
            )
            with SQLiteRepository(db_path) as repo:
                run1 = repo.start_run(query)
                rec_jan = ListingRecord(
                    source="airbnb",
                    external_id="room-1",
                    vertical=Vertical.VACATION,
                    url="https://airbnb.com/rooms/room-1",
                    title="Depto frente al mar",
                    city="Punta del Este",
                    currency="USD",
                    price_amount=150,
                    vacation=VacationDetails(
                        check_in="2027-01-10",
                        check_out="2027-01-17",
                        guests=2,
                        nightly_price=150,
                        cleaning_fee=60,
                        total_stay_price=1110,
                        rating=4.9,
                        reviews_count=48,
                    ),
                )
                repo.upsert_listing(rec_jan, run_id=run1)

                rec_jul = ListingRecord(
                    source="airbnb",
                    external_id="room-1",
                    vertical=Vertical.VACATION,
                    url="https://airbnb.com/rooms/room-1",
                    title="Depto frente al mar",
                    city="Punta del Este",
                    currency="USD",
                    price_amount=80,
                    vacation=VacationDetails(
                        check_in="2027-07-10",
                        check_out="2027-07-12",
                        guests=2,
                        nightly_price=80,
                        cleaning_fee=40,
                        total_stay_price=200,
                        rating=4.9,
                        reviews_count=48,
                    ),
                )
                repo.upsert_listing(rec_jul, run_id=run1)

                stats = repo.get_stats()
                self.assertEqual(stats["snapshots_total"], 2)

                csv_out = Path(tmp) / "vac.csv"
                jsonl_out = Path(tmp) / "vac.jsonl"
                self.assertEqual(repo.export_listings(csv_out, vertical=Vertical.VACATION, fmt="csv"), 1)
                self.assertEqual(repo.export_listings(jsonl_out, vertical=Vertical.VACATION, fmt="jsonl"), 1)

                with csv_out.open(encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["external_id"], "room-1")

                lines = [json.loads(line) for line in jsonl_out.read_text(encoding="utf-8").splitlines()]
                self.assertEqual(lines[0]["vertical"], "vacation")


if __name__ == "__main__":
    unittest.main()
