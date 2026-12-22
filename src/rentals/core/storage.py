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
    utc_now_iso,
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_name TEXT NOT NULL,
    source TEXT NOT NULL,
    params_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    summaries_found INTEGER NOT NULL DEFAULT 0,
    filtered_out INTEGER NOT NULL DEFAULT 0,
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
    condition TEXT,
    construction_year INTEGER,
    disposition TEXT,
    orientation TEXT,
    floor TEXT,
    bedrooms REAL,
    bathrooms REAL,
    area_m2 REAL,
    currency TEXT,
    price_amount REAL,
    common_expenses_amount REAL,
    common_expenses_currency TEXT,
    guarantees_json TEXT,
    min_contract_months INTEGER,
    amenities_json TEXT,
    image_url TEXT,
    images_json TEXT,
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
    captured_at TEXT NOT NULL,
    currency TEXT,
    price_amount REAL,
    common_expenses_amount REAL,
    common_expenses_currency TEXT,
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

CREATE INDEX IF NOT EXISTS idx_listings_source ON listings(source);
CREATE INDEX IF NOT EXISTS idx_listings_city_neighborhood ON listings(city, neighborhood);
CREATE INDEX IF NOT EXISTS idx_listings_price ON listings(currency, price_amount);
CREATE INDEX IF NOT EXISTS idx_snapshots_listing ON price_snapshots(source, external_id, captured_at);
"""


class SQLiteRepository:
    """Repositorio SQLite para operaciones incrementales y consultas de ingesta."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._ensure_columns()
        self._conn.commit()

    def _ensure_columns(self) -> None:
        """Agrega columnas nuevas de forma segura si ya existía una DB previa."""
        existing_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(listings)").fetchall()
        }
        for col_name, col_type in (
            ("image_url", "TEXT"),
            ("images_json", "TEXT"),
            ("condition", "TEXT"),
            ("construction_year", "INTEGER"),
            ("disposition", "TEXT"),
            ("orientation", "TEXT"),
            ("floor", "TEXT"),
        ):
            if col_name not in existing_cols:
                self._conn.execute(f"ALTER TABLE listings ADD COLUMN {col_name} {col_type}")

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
            INSERT INTO scrape_runs (search_name, source, params_json, started_at, status)
            VALUES (?, ?, ?, ?, 'running')
            """,
            (
                query.name,
                query.source,
                json.dumps(
                    {"params": query.params, "filters": query.filters.to_dict()},
                    ensure_ascii=False,
                    sort_keys=True,
                ),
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
                filtered_out = ?,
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
                stats.filtered_out,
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
        """Inserta o actualiza un aviso y crea snapshot cuando es nuevo o cambia precio/gastos.

        Returns:
            ``(inserted, updated, snapshot_created)``
        """
        ts = seen_at or utc_now_iso()
        content_hash = record.content_hash()

        existing = self._conn.execute(
            """
            SELECT currency, price_amount, common_expenses_amount, common_expenses_currency, content_hash
            FROM listings
            WHERE source = ? AND external_id = ?
            """,
            (record.source, record.external_id),
        ).fetchone()

        guarantees_json = json.dumps(record.guarantees, ensure_ascii=False)
        amenities_json = json.dumps(record.amenities, ensure_ascii=False)
        images_json = json.dumps(record.images, ensure_ascii=False)
        extra_json = json.dumps(record.extra, ensure_ascii=False, default=str) if record.extra else None

        inserted = existing is None
        updated = False
        price_changed = False

        if inserted:
            self._conn.execute(
                """
                INSERT INTO listings (
                    source, external_id, url, title, description,
                    country, city, neighborhood, address, latitude, longitude,
                    property_type, condition, construction_year, disposition, orientation, floor,
                    bedrooms, bathrooms, area_m2,
                    currency, price_amount,
                    common_expenses_amount, common_expenses_currency, guarantees_json, min_contract_months,
                    amenities_json, image_url, images_json, extra_json, summary_hash, content_hash,
                    first_seen_at, last_seen_at, detail_fetched_at, is_active
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    record.source,
                    record.external_id,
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
                    record.condition,
                    record.construction_year,
                    record.disposition,
                    record.orientation,
                    record.floor,
                    record.bedrooms,
                    record.bathrooms,
                    record.area_m2,
                    record.currency,
                    record.price_amount,
                    record.common_expenses_amount,
                    record.common_expenses_currency,
                    guarantees_json,
                    record.min_contract_months,
                    amenities_json,
                    record.image_url,
                    images_json,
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
                or existing["common_expenses_amount"] != record.common_expenses_amount
                or existing["common_expenses_currency"] != record.common_expenses_currency
            )
            updated = existing["content_hash"] != content_hash or price_changed
            self._conn.execute(
                """
                UPDATE listings
                SET url = ?,
                    title = ?,
                    description = ?,
                    country = ?,
                    city = ?,
                    neighborhood = ?,
                    address = ?,
                    latitude = ?,
                    longitude = ?,
                    property_type = ?,
                    condition = ?,
                    construction_year = ?,
                    disposition = ?,
                    orientation = ?,
                    floor = ?,
                    bedrooms = ?,
                    bathrooms = ?,
                    area_m2 = ?,
                    currency = ?,
                    price_amount = ?,
                    common_expenses_amount = ?,
                    common_expenses_currency = ?,
                    guarantees_json = ?,
                    min_contract_months = ?,
                    amenities_json = ?,
                    image_url = COALESCE(?, image_url),
                    images_json = ?,
                    extra_json = ?,
                    summary_hash = COALESCE(?, summary_hash),
                    content_hash = ?,
                    last_seen_at = ?,
                    detail_fetched_at = ?,
                    is_active = 1
                WHERE source = ? AND external_id = ?
                """,
                (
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
                    record.condition,
                    record.construction_year,
                    record.disposition,
                    record.orientation,
                    record.floor,
                    record.bedrooms,
                    record.bathrooms,
                    record.area_m2,
                    record.currency,
                    record.price_amount,
                    record.common_expenses_amount,
                    record.common_expenses_currency,
                    guarantees_json,
                    record.min_contract_months,
                    amenities_json,
                    record.image_url,
                    images_json,
                    extra_json,
                    summary_hash,
                    content_hash,
                    ts,
                    ts,
                    record.source,
                    record.external_id,
                ),
            )

        if price_changed:
            self._conn.execute(
                """
                INSERT INTO price_snapshots (
                    run_id, source, external_id, captured_at,
                    currency, price_amount,
                    common_expenses_amount, common_expenses_currency
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    record.source,
                    record.external_id,
                    ts,
                    record.currency,
                    record.price_amount,
                    record.common_expenses_amount,
                    record.common_expenses_currency,
                ),
            )

        self._conn.commit()
        return inserted, updated, price_changed

    def get_stats(self) -> dict[str, Any]:
        """Devuelve un resumen operativo y de calidad por fuente."""
        by_source = self._conn.execute(
            """
            SELECT
                source,
                COUNT(*) AS total,
                SUM(is_active) AS active,
                ROUND(100.0 * SUM(CASE WHEN price_amount IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_price,
                ROUND(100.0 * SUM(CASE WHEN area_m2 IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_area,
                ROUND(100.0 * SUM(CASE WHEN neighborhood IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_neighborhood,
                ROUND(100.0 * SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_coords
            FROM listings
            GROUP BY source
            ORDER BY source
            """
        ).fetchall()

        snapshots_total = self._conn.execute("SELECT COUNT(*) FROM price_snapshots").fetchone()[0]
        recent_runs = self._conn.execute(
            """
            SELECT id, search_name, source, status, started_at, finished_at,
                   summaries_found, filtered_out, details_fetched, details_skipped,
                   listings_inserted, listings_updated, errors_count
            FROM scrape_runs
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()

        return {
            "database_path": str(self.db_path),
            "snapshots_total": int(snapshots_total),
            "groups": [dict(row) for row in by_source],
            "recent_runs": [dict(row) for row in recent_runs],
        }

    def list_listings(
        self,
        *,
        source: str | None = None,
        neighborhood: str | None = None,
        property_type: str | None = None,
        bedrooms: float | None = None,
        currency: str | None = None,
        max_price: float | None = None,
        search: str | None = None,
        sort: str = "recent",
        limit: int = 60,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Consulta avisos filtrados y paginados para la interfaz local o APIs."""
        clauses: list[str] = []
        params: list[Any] = []

        if source:
            clauses.append("source = ?")
            params.append(source.strip().lower())
        if neighborhood:
            clauses.append("neighborhood = ?")
            params.append(neighborhood.strip())
        if property_type:
            clauses.append("property_type = ?")
            params.append(property_type.strip())
        if bedrooms is not None:
            clauses.append("bedrooms = ?")
            params.append(float(bedrooms))
        if currency:
            clauses.append("currency = ?")
            params.append(currency.strip().upper())
        if max_price is not None:
            clauses.append("price_amount IS NOT NULL AND price_amount <= ?")
            params.append(float(max_price))
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR description LIKE ? OR neighborhood LIKE ? OR address LIKE ?)")
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        sort_map = {
            "recent": "last_seen_at DESC, external_id DESC",
            "price_asc": "price_amount IS NULL ASC, price_amount ASC",
            "price_desc": "price_amount IS NULL ASC, price_amount DESC",
            "area_desc": "area_m2 IS NULL ASC, area_m2 DESC",
        }
        order_sql = sort_map.get(sort, sort_map["recent"])
        safe_limit = max(1, min(int(limit), 10000))
        safe_offset = max(0, int(offset))

        total = int(self._conn.execute(f"SELECT COUNT(*) FROM listings {where_sql}", params).fetchone()[0])
        rows = self._conn.execute(
            f"""
            SELECT *
            FROM listings
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            [*params, safe_limit, safe_offset],
        ).fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["amenities"] = _safe_json_loads(item.pop("amenities_json", None), [])
            item["guarantees"] = _safe_json_loads(item.pop("guarantees_json", None), [])
            item["images"] = _safe_json_loads(item.pop("images_json", None), [])
            item["extra"] = _safe_json_loads(item.pop("extra_json", None), {})
            items.append(item)
        return items, total

    def get_price_history_summary(self) -> dict[tuple[str, str], dict[str, Any]]:
        """Resume cambios de precio por aviso a partir de `price_snapshots`."""
        rows = self._conn.execute(
            """
            SELECT source, external_id, currency, price_amount, captured_at
            FROM price_snapshots
            WHERE price_amount IS NOT NULL
            ORDER BY source ASC, external_id ASC, captured_at ASC, id ASC
            """
        ).fetchall()

        grouped: dict[tuple[str, str], list[tuple[str, float, str]]] = {}
        for row in rows:
            key = (str(row["source"]).lower(), str(row["external_id"]))
            grouped.setdefault(key, []).append(
                (str(row["currency"] or "UYU").upper(), float(row["price_amount"]), str(row["captured_at"] or ""))
            )

        def _to_uyu(amount: float, currency: str) -> float:
            return amount * 40.0 if currency in {"USD", "U$S"} else amount

        summary: dict[tuple[str, str], dict[str, Any]] = {}
        for key, pts in grouped.items():
            latest_curr, latest_amt, latest_at = pts[-1]
            latest_uyu = _to_uyu(latest_amt, latest_curr)
            # Comparar contra el snapshot anterior con precio distinto (o el inicial si hay varios)
            prev_curr, prev_amt = latest_curr, latest_amt
            for curr, amt, _ in reversed(pts[:-1]):
                if abs(_to_uyu(amt, curr) - latest_uyu) >= 1.0:
                    prev_curr, prev_amt = curr, amt
                    break
            prev_uyu = _to_uyu(prev_amt, prev_curr)
            diff_uyu = round(latest_uyu - prev_uyu)
            drop_uyu = -diff_uyu if diff_uyu < 0 else 0
            drop_pct = round((drop_uyu / prev_uyu) * 100.0, 1) if drop_uyu > 0 and prev_uyu > 0 else 0.0
            summary[key] = {
                "snapshots_count": len(pts),
                "previous_price_amount": prev_amt if drop_uyu > 0 or diff_uyu != 0 else None,
                "previous_currency": prev_curr if drop_uyu > 0 or diff_uyu != 0 else None,
                "latest_price_amount": latest_amt,
                "latest_captured_at": latest_at,
                "price_change_uyu": diff_uyu,
                "price_drop_uyu": drop_uyu if drop_uyu > 0 else None,
                "price_drop_pct": drop_pct if drop_uyu > 0 else None,
            }
        return summary

    def get_filter_options(self) -> dict[str, list[Any]]:
        """Devuelve valores únicos disponibles para poblar los filtros de la interfaz."""

        def _distinct(column: str) -> list[Any]:
            rows = self._conn.execute(
                f"SELECT DISTINCT {column} FROM listings WHERE {column} IS NOT NULL AND TRIM(CAST({column} AS TEXT)) != '' ORDER BY {column} ASC"
            ).fetchall()
            return [r[0] for r in rows]

        return {
            "sources": [str(v) for v in _distinct("source")],
            "neighborhoods": [str(v) for v in _distinct("neighborhood")],
            "property_types": [str(v) for v in _distinct("property_type")],
            "bedrooms": [float(v) for v in _distinct("bedrooms")],
            "currencies": [str(v) for v in _distinct("currency")],
        }

    def clear_all(self) -> None:
        """Elimina todos los registros de la base local para reiniciar pruebas."""
        self._conn.execute("DELETE FROM scrape_errors")
        self._conn.execute("DELETE FROM price_snapshots")
        self._conn.execute("DELETE FROM listings")
        self._conn.execute("DELETE FROM scrape_runs")
        self._conn.commit()

    def export_listings(
        self,
        output_path: Path,
        *,
        source: str | None = None,
        fmt: str = "csv",
    ) -> int:
        """Exporta avisos desde SQLite a CSV o JSONL."""
        where_sql = "WHERE source = ?" if source else ""
        params = [source.lower()] if source else []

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
                "source", "external_id", "url", "title", "city", "neighborhood",
                "property_type", "bedrooms", "area_m2", "currency", "price_amount",
                "common_expenses_amount", "last_seen_at",
            ]
            with output_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns)
                writer.writeheader()
                for row in rows:
                    writer.writerow(dict(row))
            return len(rows)

        raise ValueError(f"Formato no soportado: {fmt}. Usar 'csv' o 'jsonl'.")


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default
