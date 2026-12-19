"""Persistencia en SQLite para avisos, histórico de precios y auditoría de corridas."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

from rentals.core.models import (
    ExistingListingState,
    ListingRecord,
    ScrapeRunStats,
    SearchQuery,
    Vertical,
    utc_now_iso,
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_name TEXT NOT NULL,
    source TEXT NOT NULL,
    vertical TEXT NOT NULL CHECK (vertical IN ('permanent', 'vacation')),
    params_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    summaries_found INTEGER NOT NULL DEFAULT 0,
    details_fetched INTEGER NOT NULL DEFAULT 0,
    details_skipped INTEGER NOT NULL DEFAULT 0,
    listings_inserted INTEGER NOT NULL DEFAULT 0,
    listings_updated INTEGER NOT NULL DEFAULT 0,
    snapshots_created INTEGER NOT NULL DEFAULT 0,
    errors_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS listings (
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    vertical TEXT NOT NULL CHECK (vertical IN ('permanent', 'vacation')),
    url TEXT NOT NULL,
    title TEXT,
    description TEXT,
    country TEXT,
    city TEXT,
    neighborhood TEXT,
    address TEXT,
    latitude REAL,
    longitude REAL,
    property_type TEXT,
    bedrooms REAL,
    bathrooms REAL,
    area_m2 REAL,
    currency TEXT,
    price_amount REAL,
    common_expenses_amount REAL,
    common_expenses_currency TEXT,
    guarantees_json TEXT,
    min_contract_months INTEGER,
    rating REAL,
    reviews_count INTEGER,
    min_nights INTEGER,
    cancellation_policy TEXT,
    amenities_json TEXT,
    extra_json TEXT,
    summary_hash TEXT,
    content_hash TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    detail_fetched_at TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (source, external_id)
);

CREATE TABLE IF NOT EXISTS price_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES scrape_runs(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    vertical TEXT NOT NULL CHECK (vertical IN ('permanent', 'vacation')),
    captured_at TEXT NOT NULL,
    currency TEXT,
    price_amount REAL,
    common_expenses_amount REAL,
    common_expenses_currency TEXT,
    check_in TEXT,
    check_out TEXT,
    guests INTEGER,
    nightly_price REAL,
    cleaning_fee REAL,
    service_fee REAL,
    total_stay_price REAL,
    FOREIGN KEY (source, external_id) REFERENCES listings(source, external_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS scrape_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES scrape_runs(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    url TEXT,
    external_id TEXT,
    message TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_listings_vertical_source ON listings(vertical, source);
CREATE INDEX IF NOT EXISTS idx_listings_city_neighborhood ON listings(city, neighborhood);
CREATE INDEX IF NOT EXISTS idx_snapshots_listing ON price_snapshots(source, external_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_vacation_dates ON price_snapshots(vertical, check_in, check_out);
"""


class SQLiteRepository:
    """Repositorio SQLite para operaciones incrementales y consultas de ingesta."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SQLiteRepository:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def start_run(self, query: SearchQuery, started_at: str | None = None) -> int:
        ts = started_at or utc_now_iso()
        cursor = self._conn.execute(
            """
            INSERT INTO scrape_runs (search_name, source, vertical, params_json, started_at, status)
            VALUES (?, ?, ?, ?, ?, 'running')
            """,
            (
                query.name,
                query.source,
                query.vertical.value,
                json.dumps(query.params, ensure_ascii=False, sort_keys=True),
                ts,
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid)

    def finish_run(self, stats: ScrapeRunStats, finished_at: str | None = None) -> None:
        ts = finished_at or utc_now_iso()
        self._conn.execute(
            """
            UPDATE scrape_runs
            SET finished_at = ?,
                status = ?,
                summaries_found = ?,
                details_fetched = ?,
                details_skipped = ?,
                listings_inserted = ?,
                listings_updated = ?,
                snapshots_created = ?,
                errors_count = ?
            WHERE id = ?
            """,
            (
                ts,
                stats.status,
                stats.summaries_found,
                stats.details_fetched,
                stats.details_skipped,
                stats.listings_inserted,
                stats.listings_updated,
                stats.snapshots_created,
                stats.errors_count,
                stats.run_id,
            ),
        )
        self._conn.commit()

    def record_error(
        self,
        run_id: int,
        stage: str,
        message: str,
        *,
        url: str | None = None,
        external_id: str | None = None,
        occurred_at: str | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO scrape_errors (run_id, stage, url, external_id, message, occurred_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (run_id, stage, url, external_id, message, occurred_at or utc_now_iso()),
        )
        self._conn.commit()

    def get_existing_states(self, source: str, external_ids: list[str]) -> dict[str, ExistingListingState]:
        """Devuelve el estado previo de los IDs consultados en bloques seguros para SQLite."""
        if not external_ids:
            return {}

        states: dict[str, ExistingListingState] = {}
        chunk_size = 500
        for start in range(0, len(external_ids), chunk_size):
            chunk = external_ids[start : start + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = self._conn.execute(
                f"""
                SELECT external_id, currency, price_amount, summary_hash, detail_fetched_at
                FROM listings
                WHERE source = ? AND external_id IN ({placeholders})
                """,
                [source.lower(), *chunk],
            ).fetchall()
            for row in rows:
                states[row["external_id"]] = ExistingListingState(
                    external_id=row["external_id"],
                    currency=row["currency"],
                    price_amount=row["price_amount"],
                    summary_hash=row["summary_hash"],
                    detail_fetched_at=row["detail_fetched_at"],
                )
        return states

    def touch_unchanged_listing(
        self,
        source: str,
        external_id: str,
        *,
        seen_at: str | None = None,
        summary_hash: str | None = None,
    ) -> None:
        """Actualiza last_seen_at para un aviso existente cuya ficha no requiere recarga."""
        ts = seen_at or utc_now_iso()
        if summary_hash is not None:
            self._conn.execute(
                """
                UPDATE listings
                SET last_seen_at = ?, is_active = 1, summary_hash = ?
                WHERE source = ? AND external_id = ?
                """,
                (ts, summary_hash, source.lower(), external_id),
            )
        else:
            self._conn.execute(
                """
                UPDATE listings
                SET last_seen_at = ?, is_active = 1
                WHERE source = ? AND external_id = ?
                """,
                (ts, source.lower(), external_id),
            )
        self._conn.commit()

    def upsert_listing(
        self,
        record: ListingRecord,
        *,
        run_id: int,
        seen_at: str | None = None,
        summary_hash: str | None = None,
    ) -> tuple[bool, bool, bool]:
        """Inserta o actualiza un aviso y registra snapshot de precio cuando corresponde.

        Returns:
            ``(inserted, updated, snapshot_created)``
        """
        ts = seen_at or utc_now_iso()
        content_hash = record.content_hash()
        permanent = record.permanent
        vacation = record.vacation

        existing = self._conn.execute(
            """
            SELECT currency, price_amount, common_expenses_amount, common_expenses_currency, content_hash
            FROM listings
            WHERE source = ? AND external_id = ?
            """,
            (record.source, record.external_id),
        ).fetchone()

        common_amount = permanent.common_expenses_amount if permanent else None
        common_currency = permanent.common_expenses_currency if permanent else None
        guarantees_json = json.dumps(permanent.guarantees, ensure_ascii=False) if permanent else None
        min_contract = permanent.min_contract_months if permanent else None

        rating = vacation.rating if vacation else None
        reviews_count = vacation.reviews_count if vacation else None
        min_nights = vacation.min_nights if vacation else None
        cancellation = vacation.cancellation_policy if vacation else None

        amenities_json = json.dumps(record.amenities, ensure_ascii=False)
        extra_json = json.dumps(record.extra, ensure_ascii=False, default=str) if record.extra else None

        inserted = existing is None
        updated = False
        price_changed = False

        if inserted:
            self._conn.execute(
                """
                INSERT INTO listings (
                    source, external_id, vertical, url, title, description,
                    country, city, neighborhood, address, latitude, longitude,
                    property_type, bedrooms, bathrooms, area_m2,
                    currency, price_amount,
                    common_expenses_amount, common_expenses_currency, guarantees_json, min_contract_months,
                    rating, reviews_count, min_nights, cancellation_policy,
                    amenities_json, extra_json, summary_hash, content_hash,
                    first_seen_at, last_seen_at, detail_fetched_at, is_active
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    record.source,
                    record.external_id,
                    record.vertical.value,
                    record.url,
                    record.title,
                    record.description,
                    record.country,
                    record.city,
                    record.neighborhood,
                    record.address,
                    record.latitude,
                    record.longitude,
                    record.property_type,
                    record.bedrooms,
                    record.bathrooms,
                    record.area_m2,
                    record.currency,
                    record.price_amount,
                    common_amount,
                    common_currency,
                    guarantees_json,
                    min_contract,
                    rating,
                    reviews_count,
                    min_nights,
                    cancellation,
                    amenities_json,
                    extra_json,
                    summary_hash,
                    content_hash,
                    ts,
                    ts,
                    ts,
                ),
            )
            price_changed = True
        else:
            price_changed = (
                existing["currency"] != record.currency
                or existing["price_amount"] != record.price_amount
                or existing["common_expenses_amount"] != common_amount
                or existing["common_expenses_currency"] != common_currency
            )
            updated = existing["content_hash"] != content_hash or price_changed
            self._conn.execute(
                """
                UPDATE listings
                SET vertical = ?,
                    url = ?,
                    title = ?,
                    description = ?,
                    country = ?,
                    city = ?,
                    neighborhood = ?,
                    address = ?,
                    latitude = ?,
                    longitude = ?,
                    property_type = ?,
                    bedrooms = ?,
                    bathrooms = ?,
                    area_m2 = ?,
                    currency = ?,
                    price_amount = ?,
                    common_expenses_amount = ?,
                    common_expenses_currency = ?,
                    guarantees_json = ?,
                    min_contract_months = ?,
                    rating = ?,
                    reviews_count = ?,
                    min_nights = ?,
                    cancellation_policy = ?,
                    amenities_json = ?,
                    extra_json = ?,
                    summary_hash = COALESCE(?, summary_hash),
                    content_hash = ?,
                    last_seen_at = ?,
                    detail_fetched_at = ?,
                    is_active = 1
                WHERE source = ? AND external_id = ?
                """,
                (
                    record.vertical.value,
                    record.url,
                    record.title,
                    record.description,
                    record.country,
                    record.city,
                    record.neighborhood,
                    record.address,
                    record.latitude,
                    record.longitude,
                    record.property_type,
                    record.bedrooms,
                    record.bathrooms,
                    record.area_m2,
                    record.currency,
                    record.price_amount,
                    common_amount,
                    common_currency,
                    guarantees_json,
                    min_contract,
                    rating,
                    reviews_count,
                    min_nights,
                    cancellation,
                    amenities_json,
                    extra_json,
                    summary_hash,
                    content_hash,
                    ts,
                    ts,
                    record.source,
                    record.external_id,
                ),
            )

        # En permanente guardamos snapshot cuando el aviso es nuevo o cambió precio/gastos.
        # En vacacional siempre guardamos snapshot porque el precio depende de la ventana de fechas.
        should_snapshot = price_changed or record.vertical == Vertical.VACATION
        if should_snapshot:
            self._conn.execute(
                """
                INSERT INTO price_snapshots (
                    run_id, source, external_id, vertical, captured_at,
                    currency, price_amount,
                    common_expenses_amount, common_expenses_currency,
                    check_in, check_out, guests,
                    nightly_price, cleaning_fee, service_fee, total_stay_price
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    record.source,
                    record.external_id,
                    record.vertical.value,
                    ts,
                    record.currency,
                    record.price_amount,
                    common_amount,
                    common_currency,
                    vacation.check_in if vacation else None,
                    vacation.check_out if vacation else None,
                    vacation.guests if vacation else None,
                    vacation.nightly_price if vacation else None,
                    vacation.cleaning_fee if vacation else None,
                    vacation.service_fee if vacation else None,
                    vacation.total_stay_price if vacation else None,
                ),
            )

        self._conn.commit()
        return inserted, updated, should_snapshot

    def get_stats(self) -> dict[str, Any]:
        """Devuelve un resumen operativo y de calidad por vertical y fuente."""
        by_group = self._conn.execute(
            """
            SELECT
                vertical,
                source,
                COUNT(*) AS total,
                SUM(is_active) AS active,
                ROUND(100.0 * SUM(CASE WHEN price_amount IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_price,
                ROUND(100.0 * SUM(CASE WHEN area_m2 IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_area,
                ROUND(100.0 * SUM(CASE WHEN neighborhood IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_neighborhood,
                ROUND(100.0 * SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_coords
            FROM listings
            GROUP BY vertical, source
            ORDER BY vertical, source
            """
        ).fetchall()

        snapshots_total = self._conn.execute("SELECT COUNT(*) FROM price_snapshots").fetchone()[0]
        recent_runs = self._conn.execute(
            """
            SELECT id, search_name, source, vertical, status, started_at, finished_at,
                   summaries_found, details_fetched, details_skipped, errors_count
            FROM scrape_runs
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()

        return {
            "database_path": str(self.db_path),
            "snapshots_total": int(snapshots_total),
            "groups": [dict(row) for row in by_group],
            "recent_runs": [dict(row) for row in recent_runs],
        }

    def export_listings(
        self,
        output_path: Path,
        *,
        vertical: Vertical | None = None,
        source: str | None = None,
        fmt: str = "csv",
    ) -> int:
        """Exporta avisos desde SQLite a CSV o JSONL."""
        clauses: list[str] = []
        params: list[Any] = []
        if vertical is not None:
            clauses.append("vertical = ?")
            params.append(vertical.value)
        if source is not None:
            clauses.append("source = ?")
            params.append(source.lower())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM listings {where_sql} ORDER BY last_seen_at DESC",
            params,
        ).fetchall()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        fmt_clean = fmt.lower().strip()
        if fmt_clean == "jsonl":
            with output_path.open("w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(dict(row), ensure_ascii=False) + "\n")
            return len(rows)

        if fmt_clean == "csv":
            columns = list(rows[0].keys()) if rows else [
                "source", "external_id", "vertical", "url", "title", "city", "neighborhood",
                "currency", "price_amount", "area_m2", "last_seen_at",
            ]
            with output_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns)
                writer.writeheader()
                for row in rows:
                    writer.writerow(dict(row))
            return len(rows)

        raise ValueError(f"Formato no soportado: {fmt}. Usar 'csv' o 'jsonl'.")
