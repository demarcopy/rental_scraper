"""Pruebas unitarias del motor de deduplicación entre portales e inmobiliarias."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.dedup import deduplicate_listings


class DedupTestCase(unittest.TestCase):
    def test_merges_cross_portal_duplicates_and_enriches_missing_fields(self) -> None:
        items = [
            {
                "source": "infocasas",
                "external_id": "ic-1",
                "url": "https://infocasas.com.uy/1",
                "title": "Monoambiente a estrenar en Cordón",
                "description": "Muy luminoso con balcón.",
                "neighborhood": "Cordón",
                "property_type": "Apartamento",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 22500,
                "common_expenses_amount": None,
                "area_m2": 36,
                "condition": None,
                "latitude": -34.9011,
                "longitude": -56.1793,
                "amenities": ["Balcón"],
                "images": ["https://ic/1.jpg", "https://ic/2.jpg", "https://ic/3.jpg"],
            },
            {
                "source": "gallito",
                "external_id": "ga-1",
                "url": "https://gallito.com.uy/1",
                "title": "Apartamento monoambiente en Cordón",
                "description": "Excelente unidad al frente.",
                "neighborhood": "Cordón",
                "property_type": "Apartamento",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 22500,
                "common_expenses_amount": 3200,
                "common_expenses_currency": "UYU",
                "area_m2": 36,
                "condition": "Excelente",
                "latitude": -34.9012,
                "longitude": -56.1793,
                "amenities": ["Aire acondicionado"],
                "images": ["https://ga/1.jpg"],
            },
        ]

        merged, stats = deduplicate_listings(items)
        self.assertEqual(stats["raw_count"], 2)
        self.assertEqual(stats["unique_count"], 1)
        self.assertEqual(stats["duplicates_removed"], 1)
        self.assertEqual(len(merged), 1)

        item = merged[0]
        self.assertEqual(item["duplicate_count"], 2)
        self.assertEqual(item["sources_present"], ["gallito", "infocasas"])
        # El principal (InfoCasas, más fotos) se enriquece con estado y GC desde Gallito
        self.assertEqual(item["common_expenses_amount"], 3200)
        self.assertEqual(item["condition"], "Excelente")
        self.assertIn("Balcón", item["amenities"])
        self.assertIn("Aire acondicionado", item["amenities"])
        self.assertEqual(len(item["images"]), 4)

    def test_does_not_merge_different_floors_in_same_building(self) -> None:
        items = [
            {
                "source": "infocasas",
                "external_id": "1",
                "url": "https://infocasas.com.uy/1",
                "title": "Apto piso 2",
                "neighborhood": "Pocitos",
                "property_type": "Apartamento",
                "bedrooms": 1,
                "currency": "UYU",
                "price_amount": 28000,
                "area_m2": 40,
                "floor": "2",
                "latitude": -34.9086,
                "longitude": -56.1483,
            },
            {
                "source": "gallito",
                "external_id": "2",
                "url": "https://gallito.com.uy/2",
                "title": "Apto piso 8",
                "neighborhood": "Pocitos",
                "property_type": "Apartamento",
                "bedrooms": 1,
                "currency": "UYU",
                "price_amount": 28000,
                "area_m2": 40,
                "floor": "8",
                "latitude": -34.9086,
                "longitude": -56.1483,
            },
        ]

        merged, stats = deduplicate_listings(items)
        self.assertEqual(stats["unique_count"], 2)
        self.assertEqual(stats["duplicates_removed"], 0)
        self.assertEqual(len(merged), 2)

    def test_does_not_merge_different_price_or_area(self) -> None:
        items = [
            {
                "source": "infocasas",
                "external_id": "a",
                "url": "https://ic/a",
                "title": "Monoambiente 28m2",
                "neighborhood": "Centro",
                "property_type": "Apartamento",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 18000,
                "area_m2": 28,
                "latitude": -34.906,
                "longitude": -56.199,
            },
            {
                "source": "gallito",
                "external_id": "b",
                "url": "https://ga/b",
                "title": "Monoambiente 35m2",
                "neighborhood": "Centro",
                "property_type": "Apartamento",
                "bedrooms": 0,
                "currency": "UYU",
                "price_amount": 21000,
                "area_m2": 35,
                "latitude": -34.906,
                "longitude": -56.199,
            },
        ]
        merged, stats = deduplicate_listings(items)
        self.assertEqual(stats["unique_count"], 2)


if __name__ == "__main__":
    unittest.main()
