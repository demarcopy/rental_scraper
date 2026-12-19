"""Pruebas de validación y normalización de modelos canónicos."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.models import (
    ListingRecord,
    PermanentDetails,
    VacationDetails,
    Vertical,
    normalize_currency,
)


class ModelsTestCase(unittest.TestCase):
    def test_normalize_currency_aliases(self) -> None:
        self.assertEqual(normalize_currency("$"), "UYU")
        self.assertEqual(normalize_currency("U$S"), "USD")
        self.assertEqual(normalize_currency(" usd "), "USD")
        self.assertIsNone(normalize_currency("   "))

    def test_permanent_listing_normalizes_fields(self) -> None:
        record = ListingRecord(
            source=" InfoCasas ",
            external_id="193863958",
            vertical=Vertical.PERMANENT,
            url="https://example.com/193863958",
            title="  Apartamento   en Cordón  ",
            currency="$",
            price_amount=30000,
            area_m2=0,
            amenities=["Garaje", "garaje", "  Terraza  "],
            permanent=PermanentDetails(
                common_expenses_amount=3500,
                common_expenses_currency="$",
                guarantees=["ANDA", "Porto"],
            ),
        )
        self.assertEqual(record.source, "infocasas")
        self.assertEqual(record.title, "Apartamento en Cordón")
        self.assertEqual(record.currency, "UYU")
        self.assertIsNone(record.area_m2)
        self.assertEqual(record.amenities, ["Garaje", "Terraza"])
        self.assertEqual(record.permanent.common_expenses_currency, "UYU")

    def test_rejects_mismatched_vertical_details(self) -> None:
        with self.assertRaises(ValueError):
            ListingRecord(
                source="airbnb",
                external_id="a1",
                vertical=Vertical.VACATION,
                url="https://airbnb.com/rooms/a1",
                permanent=PermanentDetails(common_expenses_amount=2000),
            )

        with self.assertRaises(ValueError):
            ListingRecord(
                source="infocasas",
                external_id="p1",
                vertical=Vertical.PERMANENT,
                url="https://infocasas.com.uy/p1",
                vacation=VacationDetails(nightly_price=120, guests=2),
            )

    def test_vacation_listing_validates_rating_and_guests(self) -> None:
        with self.assertRaises(ValueError):
            VacationDetails(rating=5.5)
        with self.assertRaises(ValueError):
            VacationDetails(guests=0)


if __name__ == "__main__":
    unittest.main()
