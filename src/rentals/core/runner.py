"""Orquestador incremental y concurrente de corridas de ingesta."""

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
    Vertical,
    utc_now_iso,
)
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import SourceRegistry


class IncrementalRunner:
    """Ejecuta búsquedas evitando descargar fichas que no cambiaron."""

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
        """Ejecuta una búsqueda completa con lógica delta y concurrencia controlada."""
        adapter = self.registry.get(query.source)
        if not adapter.supports(query.vertical):
            raise ValueError(
                f"El conector '{adapter.name}' no soporta el vertical '{query.vertical.value}'."
            )

        run_id = self.repository.start_run(query)
        stats = ScrapeRunStats(
            run_id=run_id,
            search_name=query.name,
            source=query.source,
            vertical=query.vertical,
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

        # En vacacional el precio/disponibilidad depende de las fechas buscadas,
        # por lo que siempre consultamos salvo que el listado ya traiga prefetched_record.
        if summary.vertical == Vertical.VACATION:
            return False

        # Si el listado expone precio y cambió respecto a lo guardado, refrescamos ficha.
        if summary.price_amount is not None and (
            summary.price_amount != prev.price_amount or summary.currency != prev.currency
        ):
            return False

        # Si el hash del resumen cambió, refrescamos ficha.
        if summary.summary_hash and prev.summary_hash and summary.summary_hash != prev.summary_hash:
            return False

        # Refrescamos si venció el TTL configurado.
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
