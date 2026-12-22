"""Orquestador incremental, concurrente y con filtros de perfil por corrida."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from rentals.core.config import HttpConfig, IncrementalConfig
from rentals.core.http import AsyncHttpClient
from rentals.core.models import (
    ExistingListingState,
    ListingRecord,
    ListingSummary,
    ScrapeRunStats,
    SearchQuery,
    utc_now_iso,
)
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import SourceRegistry


class IncrementalRunner:
    """Ejecuta perfiles de búsqueda evitando descargar fichas que no cambiaron."""

    def __init__(
        self,
        repository: SQLiteRepository,
        registry: SourceRegistry,
        *,
        http_config: HttpConfig | None = None,
        incremental_config: IncrementalConfig | None = None,
    ) -> None:
        self.repository = repository
        self.registry = registry
        self.http_config = http_config or HttpConfig()
        self.incremental_config = incremental_config or IncrementalConfig()

    async def run_search(
        self,
        query: SearchQuery,
        *,
        force_refresh: bool = False,
        http_client: AsyncHttpClient | None = None,
    ) -> ScrapeRunStats:
        """Ejecuta una búsqueda completa con filtros de perfil y lógica incremental."""
        adapter = self.registry.get(query.source)
        run_id = self.repository.start_run(query)
        stats = ScrapeRunStats(
            run_id=run_id,
            search_name=query.name,
            source=query.source,
        )

        owns_client = http_client is None
        client = http_client or AsyncHttpClient(self.http_config)
        try:
            summaries = await adapter.fetch_summaries(query, client)
            deduped_summaries = _dedupe_summaries(summaries)
            stats.summaries_found = len(deduped_summaries)

            existing = self.repository.get_existing_states(
                query.source,
                [item.external_id for item in deduped_summaries],
            )

            now_dt = datetime.now(timezone.utc)
            now_iso = now_dt.replace(microsecond=0).isoformat()
            to_fetch: list[ListingSummary] = []

            for summary in deduped_summaries:
                if summary.prefetched_record is not None:
                    if not query.filters.matches(summary.prefetched_record):
                        stats.filtered_out += 1
                        continue
                    self._persist_record(summary.prefetched_record, summary.summary_hash, stats, now_iso)
                    continue

                prev = existing.get(summary.external_id)
                if not force_refresh and self._can_skip_detail(summary, prev, now_dt):
                    self.repository.touch_unchanged_listing(
                        summary.source,
                        summary.external_id,
                        seen_at=now_iso,
                        summary_hash=summary.summary_hash,
                    )
                    stats.details_skipped += 1
                    continue

                if _summary_violates_price_filter(summary, query):
                    stats.filtered_out += 1
                    continue

                to_fetch.append(summary)

            if to_fetch:
                max_tasks = max(1, self.http_config.max_concurrency_per_domain * 2)
                task_semaphore = asyncio.Semaphore(max_tasks)

                async def _fetch_one(item: ListingSummary) -> tuple[ListingSummary, ListingRecord | Exception]:
                    async with task_semaphore:
                        try:
                            record = await adapter.fetch_detail(item, query, client)
                            return item, record
                        except Exception as exc:  # noqa: BLE001 - registramos por aviso sin abortar toda la corrida
                            return item, exc

                results = await asyncio.gather(*(_fetch_one(item) for item in to_fetch))
                fetched_at = utc_now_iso()
                for summary, result in results:
                    if isinstance(result, Exception):
                        stats.errors_count += 1
                        self.repository.record_error(
                            run_id,
                            stage="detail",
                            message=str(result),
                            url=summary.url,
                            external_id=summary.external_id,
                        )
                        continue

                    stats.details_fetched += 1
                    if not query.filters.matches(result):
                        stats.filtered_out += 1
                        continue
                    self._persist_record(result, summary.summary_hash, stats, fetched_at)

            stats.status = "completed_with_errors" if stats.errors_count > 0 else "completed"
            self.repository.finish_run(stats)
            return stats
        except Exception as exc:
            stats.errors_count += 1
            stats.status = "failed"
            self.repository.record_error(run_id, stage="summary", message=str(exc))
            self.repository.finish_run(stats)
            raise
        finally:
            if owns_client:
                await client.aclose()

    def _persist_record(
        self,
        record: ListingRecord,
        summary_hash: str | None,
        stats: ScrapeRunStats,
        timestamp: str,
    ) -> None:
        inserted, updated, snapshot_created = self.repository.upsert_listing(
            record,
            run_id=stats.run_id,
            seen_at=timestamp,
            summary_hash=summary_hash,
        )
        if inserted:
            stats.listings_inserted += 1
        elif updated:
            stats.listings_updated += 1
        if snapshot_created:
            stats.snapshots_created += 1

    def _can_skip_detail(
        self,
        summary: ListingSummary,
        prev: ExistingListingState | None,
        now_dt: datetime,
    ) -> bool:
        if prev is None or prev.detail_fetched_at is None:
            return False

        if summary.price_amount is not None and (
            summary.price_amount != prev.price_amount or summary.currency != prev.currency
        ):
            return False

        if summary.summary_hash and prev.summary_hash and summary.summary_hash != prev.summary_hash:
            return False

        try:
            fetched_dt = datetime.fromisoformat(prev.detail_fetched_at)
        except ValueError:
            return False

        if fetched_dt.tzinfo is None:
            fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
        max_age = timedelta(days=max(1, self.incremental_config.detail_refresh_days))
        return (now_dt - fetched_dt) < max_age


def _dedupe_summaries(summaries: list[ListingSummary]) -> list[ListingSummary]:
    seen: set[str] = set()
    unique: list[ListingSummary] = []
    for item in summaries:
        if item.external_id in seen:
            continue
        seen.add(item.external_id)
        unique.append(item)
    return unique


def _summary_violates_price_filter(summary: ListingSummary, query: SearchQuery) -> bool:
    """Evita descargar fichas que ya desde el listado están fuera del presupuesto del perfil."""
    filters = query.filters
    if summary.price_amount is None or not summary.currency:
        return False
    if filters.currencies and summary.currency.upper() not in filters.currencies:
        return True
    if filters.min_price_uyu is None and filters.max_price_uyu is None:
        return False
    if summary.currency == "UYU":
        price_uyu = summary.price_amount
    elif summary.currency == "USD":
        price_uyu = summary.price_amount * filters.usd_to_uyu_rate
    else:
        return False
    if filters.min_price_uyu is not None and price_uyu < filters.min_price_uyu:
        return True
    if filters.max_price_uyu is not None and price_uyu > filters.max_price_uyu:
        return True
    return False
