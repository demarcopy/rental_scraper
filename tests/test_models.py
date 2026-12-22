"""Pruebas de validación, normalización y filtros de perfiles."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.models import (
    ListingRecord,
    SearchFilters,
    normalize_currency,
    normalize_text,
)


class ModelsTestCase(unittest.TestCase):
    def test_normalize_currency_aliases(self) -> None:
        self.assertEqual(normalize_currency("$"), "UYU")
        self.assertEqual(normalize_currency("U$S"), "USD")
        self.assertEqual(normalize_currency(" usd "), "USD")
        self.assertIsNone(normalize_currency("   "))

    def test_listing_normalizes_fields(self) -> None:
        record = ListingRecord(
            source=" InfoCasas ",
            external_id="193863958",
            url="https://example.com/193863958",
            title="  Apartamento   en Cordón  ",
            currency="$",
            price_amount=30000,
            area_m2=0,
            common_expenses_amount=3500,
            common_expenses_currency="$",
            guarantees=["ANDA", "Porto"],
            amenities=["Garaje", "garaje", "  Terraza  "],
        )
        self.assertEqual(record.source, "infocasas")
        self.assertEqual(record.title, "Apartamento en Cordón")
        self.assertEqual(record.currency, "UYU")
        self.assertIsNone(record.area_m2)
        self.assertEqual(record.amenities, ["Garaje", "Terraza"])
        self.assertEqual(record.common_expenses_currency, "UYU")

    def test_search_filters_match_and_exclude_correctly(self) -> None:
        filters = SearchFilters(
            cities=["Montevideo"],
            property_types=["Apartamento"],
            bedrooms_min=1,
            bedrooms_max=2,
            max_price_uyu=35000,
            exclude_neighborhoods=["Cerro"],
        )

        ok_record = ListingRecord(
            source="infocasas",
            external_id="1",
            url="https://example.com/1",
            city="Montevideo",
            neighborhood="Cordón",
            property_type="Apartamento",
            bedrooms=1,
            currency="$",
            price_amount=30000,
        )
        self.assertTrue(filters.matches(ok_record))

        # Descarta Maldonado
        maldonado = ListingRecord(
            source="infocasas",
            external_id="2",
            url="https://example.com/2",
            city="Maldonado",
            neighborhood="Punta del Este",
            property_type="Apartamento",
            bedrooms=1,
            currency="UYU",
            price_amount=28000,
        )
        self.assertFalse(filters.matches(maldonado))

        # Descarta USD que supera el tope equivalente en UYU (1000 * 40 = 40.000 > 35.000)
        expensive_usd = ListingRecord(
            source="infocasas",
            external_id="3",
            url="https://example.com/3",
            city="Montevideo",
            neighborhood="Pocitos",
            property_type="Apartamento",
            bedrooms=1,
            currency="USD",
            price_amount=1000,
        )
        self.assertFalse(filters.matches(expensive_usd))

        # Descarta barrio excluido (insensible a tildes/mayúsculas)
        excluded_neigh = ListingRecord(
            source="infocasas",
            external_id="4",
            url="https://example.com/4",
            city="Montevideo",
            neighborhood="cerro",
            property_type="Apartamento",
            bedrooms=1,
            currency="UYU",
            price_amount=20000,
        )
        self.assertFalse(filters.matches(excluded_neigh))

    def test_normalize_text_removes_accents(self) -> None:
        self.assertEqual(normalize_text("  Cordón   Sur "), "cordon sur")


if __name__ == "__main__":
    unittest.main()
