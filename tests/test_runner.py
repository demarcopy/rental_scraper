"""Pruebas del runner incremental y filtros post-extracción con un adapter mock."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rentals.core.config import HttpConfig, IncrementalConfig
from rentals.core.http import AsyncHttpClient
from rentals.core.models import (
    ListingRecord,
    ListingSummary,
    SearchFilters,
    SearchQuery,
)
from rentals.core.runner import IncrementalRunner
from rentals.core.storage import SQLiteRepository
from rentals.sources.base import SourceAdapter
from rentals.sources.registry import SourceRegistry


class MockPortalAdapter(SourceAdapter):
    name = "mock_portal"

    def __init__(self) -> None:
        self.detail_calls: list[str] = []
        self.prices: dict[str, float] = {"1": 30000.0, "2": 25000.0}
        self.cities: dict[str, str] = {"1": "Montevideo", "2": "Montevideo"}
        self.fail_ids: set[str] = set()

    async def fetch_summaries(self, query: SearchQuery, http: AsyncHttpClient) -> list[ListingSummary]:
        return [
            ListingSummary(
                source=self.name,
                external_id=ext_id,
                url=f"https://mock.test/{ext_id}",
                title=f"Apto {ext_id}",
                currency="UYU",
                price_amount=price,
            )
            for ext_id, price in self.prices.items()
        ]

    async def fetch_detail(
        self,
        summary: ListingSummary,
        query: SearchQuery,
        http: AsyncHttpClient,
    ) -> ListingRecord:
        self.detail_calls.append(summary.external_id)
        if summary.external_id in self.fail_ids:
            raise RuntimeError("Error simulado de descarga")

        return ListingRecord(
            source=self.name,
            external_id=summary.external_id,
            url=summary.url,
            title=summary.title,
            city=self.cities.get(summary.external_id, "Montevideo"),
            neighborhood="Pocitos",
            property_type="Apartamento",
            bedrooms=1,
            currency=summary.currency,
            price_amount=summary.price_amount,
            area_m2=45,
            common_expenses_amount=4000,
            common_expenses_currency="UYU",
        )


class RunnerTestCase(unittest.TestCase):
    def test_incremental_skips_unchanged_and_refetches_changed_price(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPortalAdapter()
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(name="mvd", source="mock_portal")

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(
                        repo,
                        registry,
                        http_config=HttpConfig(min_delay_seconds=0, jitter_seconds=0),
                        incremental_config=IncrementalConfig(detail_refresh_days=7),
                    )

                    run1 = await runner.run_search(query)
                    self.assertEqual(run1.summaries_found, 2)
                    self.assertEqual(run1.details_fetched, 2)
                    self.assertEqual(run1.details_skipped, 0)
                    self.assertEqual(run1.listings_inserted, 2)
                    self.assertEqual(len(adapter.detail_calls), 2)

                    adapter.detail_calls.clear()
                    run2 = await runner.run_search(query)
                    self.assertEqual(run2.details_fetched, 0)
                    self.assertEqual(run2.details_skipped, 2)
                    self.assertEqual(adapter.detail_calls, [])

                    adapter.prices["1"] = 28500.0
                    run3 = await runner.run_search(query)
                    self.assertEqual(run3.details_fetched, 1)
                    self.assertEqual(run3.details_skipped, 1)
                    self.assertEqual(run3.listings_updated, 1)
                    self.assertEqual(run3.snapshots_created, 1)
                    self.assertEqual(adapter.detail_calls, ["1"])

        asyncio.run(_scenario())

    def test_runner_filters_out_non_montevideo_listings(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPortalAdapter()
                adapter.cities["2"] = "Maldonado"
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(
                    name="solo_mvd",
                    source="mock_portal",
                    filters=SearchFilters(cities=["Montevideo"]),
                )

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(repo, registry)
                    stats = await runner.run_search(query)
                    self.assertEqual(stats.summaries_found, 2)
                    self.assertEqual(stats.filtered_out, 1)
                    self.assertEqual(stats.listings_inserted, 1)

        asyncio.run(_scenario())

    def test_item_error_is_recorded_without_failing_entire_run(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPortalAdapter()
                adapter.fail_ids.add("2")
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(name="mvd_err", source="mock_portal")

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(repo, registry)
                    stats = await runner.run_search(query)
                    self.assertEqual(stats.status, "completed_with_errors")
                    self.assertEqual(stats.details_fetched, 1)
                    self.assertEqual(stats.errors_count, 1)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
