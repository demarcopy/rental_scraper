"""Pruebas del runner incremental y del registro de conectores con un adapter mock."""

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
    PermanentDetails,
    SearchQuery,
    VacationDetails,
    Vertical,
)
from rentals.core.runner import IncrementalRunner
from rentals.core.storage import SQLiteRepository
from rentals.sources.base import SourceAdapter
from rentals.sources.registry import SourceRegistry


class MockPermanentAdapter(SourceAdapter):
    name = "mock_portal"
    supported_verticals = frozenset({Vertical.PERMANENT, Vertical.VACATION})

    def __init__(self) -> None:
        self.detail_calls: list[str] = []
        self.prices: dict[str, float] = {"1": 30000.0, "2": 25000.0}
        self.fail_ids: set[str] = set()
        self.use_prefetched: bool = False

    async def fetch_summaries(self, query: SearchQuery, http: AsyncHttpClient) -> list[ListingSummary]:
        if query.vertical == Vertical.VACATION:
            record = ListingRecord(
                source=self.name,
                external_id="vac-1",
                vertical=Vertical.VACATION,
                url="https://mock.test/vac-1",
                title="Cabaña en la playa",
                currency="USD",
                price_amount=120,
                vacation=VacationDetails(
                    check_in=query.check_in,
                    check_out=query.check_out,
                    guests=query.guests,
                    nightly_price=120,
                    total_stay_price=360,
                ),
            )
            return [
                ListingSummary(
                    source=self.name,
                    external_id="vac-1",
                    vertical=Vertical.VACATION,
                    url="https://mock.test/vac-1",
                    title=record.title,
                    currency="USD",
                    price_amount=120,
                    prefetched_record=record if self.use_prefetched else None,
                )
            ]

        return [
            ListingSummary(
                source=self.name,
                external_id=ext_id,
                vertical=Vertical.PERMANENT,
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

        if query.vertical == Vertical.VACATION:
            return ListingRecord(
                source=self.name,
                external_id=summary.external_id,
                vertical=Vertical.VACATION,
                url=summary.url,
                title=summary.title,
                currency=summary.currency,
                price_amount=summary.price_amount,
                vacation=VacationDetails(
                    check_in=query.check_in,
                    check_out=query.check_out,
                    guests=query.guests,
                    nightly_price=summary.price_amount,
                ),
            )

        return ListingRecord(
            source=self.name,
            external_id=summary.external_id,
            vertical=Vertical.PERMANENT,
            url=summary.url,
            title=summary.title,
            city="Montevideo",
            neighborhood="Pocitos",
            currency=summary.currency,
            price_amount=summary.price_amount,
            area_m2=45,
            permanent=PermanentDetails(common_expenses_amount=4000, common_expenses_currency="UYU"),
        )


class RunnerTestCase(unittest.TestCase):
    def test_incremental_skips_unchanged_and_refetches_changed_price(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPermanentAdapter()
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(name="mvd", vertical=Vertical.PERMANENT, source="mock_portal")

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(
                        repo,
                        registry,
                        http_config=HttpConfig(min_delay_seconds=0, jitter_seconds=0),
                        incremental_config=IncrementalConfig(detail_refresh_days=7),
                    )

                    # Corrida 1: descarga ambos avisos
                    run1 = await runner.run_search(query)
                    self.assertEqual(run1.summaries_found, 2)
                    self.assertEqual(run1.details_fetched, 2)
                    self.assertEqual(run1.details_skipped, 0)
                    self.assertEqual(run1.listings_inserted, 2)
                    self.assertEqual(len(adapter.detail_calls), 2)

                    # Corrida 2 sin cambios: omite ambas descargas de detalle
                    adapter.detail_calls.clear()
                    run2 = await runner.run_search(query)
                    self.assertEqual(run2.details_fetched, 0)
                    self.assertEqual(run2.details_skipped, 2)
                    self.assertEqual(adapter.detail_calls, [])

                    # Corrida 3 con cambio de precio en aviso "1": solo re-descarga "1"
                    adapter.prices["1"] = 28500.0
                    run3 = await runner.run_search(query)
                    self.assertEqual(run3.details_fetched, 1)
                    self.assertEqual(run3.details_skipped, 1)
                    self.assertEqual(run3.listings_updated, 1)
                    self.assertEqual(run3.snapshots_created, 1)
                    self.assertEqual(adapter.detail_calls, ["1"])

        asyncio.run(_scenario())

    def test_prefetched_vacation_record_avoids_detail_call(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPermanentAdapter()
                adapter.use_prefetched = True
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(
                    name="vac",
                    vertical=Vertical.VACATION,
                    source="mock_portal",
                    params={"check_in": "2027-01-10", "check_out": "2027-01-13", "guests": 2},
                )

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(repo, registry)
                    stats = await runner.run_search(query)
                    self.assertEqual(stats.summaries_found, 1)
                    self.assertEqual(stats.details_fetched, 0)
                    self.assertEqual(stats.listings_inserted, 1)
                    self.assertEqual(stats.snapshots_created, 1)
                    self.assertEqual(adapter.detail_calls, [])

        asyncio.run(_scenario())

    def test_item_error_is_recorded_without_failing_entire_run(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "rentals.db"
                adapter = MockPermanentAdapter()
                adapter.fail_ids.add("2")
                registry = SourceRegistry()
                registry.register(adapter)
                query = SearchQuery(name="mvd_err", vertical=Vertical.PERMANENT, source="mock_portal")

                with SQLiteRepository(db_path) as repo:
                    runner = IncrementalRunner(repo, registry)
                    stats = await runner.run_search(query)
                    self.assertEqual(stats.status, "completed_with_errors")
                    self.assertEqual(stats.details_fetched, 1)
                    self.assertEqual(stats.errors_count, 1)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
