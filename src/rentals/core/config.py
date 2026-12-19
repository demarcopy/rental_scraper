"""Carga y validación de configuración YAML del proyecto."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from rentals.core.models import SearchQuery, Vertical


@dataclass(slots=True)
class HttpConfig:
    """Parámetros de concurrencia, cortesía y reintentos HTTP."""

    max_concurrency_per_domain: int = 4
    min_delay_seconds: float = 0.4
    jitter_seconds: float = 0.3
    timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_backoff_seconds: float = 2.0


@dataclass(slots=True)
class IncrementalConfig:
    """Reglas para evitar descargas repetidas de fichas sin cambios."""

    detail_refresh_days: int = 7


@dataclass(slots=True)
class AppConfig:
    """Configuración completa de ingesta."""

    database_path: Path = Path("data/rentals.db")
    http: HttpConfig = field(default_factory=HttpConfig)
    incremental: IncrementalConfig = field(default_factory=IncrementalConfig)
    searches: list[SearchQuery] = field(default_factory=list)


def load_config(config_path: Path, project_root: Path | None = None) -> AppConfig:
    """Lee un archivo YAML de configuración y resuelve rutas relativas."""
    if not config_path.exists():
        raise FileNotFoundError(f"No existe el archivo de configuración: {config_path}")

    raw: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    root = project_root or config_path.resolve().parents[1]

    db_raw = Path(raw.get("database_path", "data/rentals.db"))
    db_path = db_raw if db_raw.is_absolute() else (root / db_raw)

    http_raw = raw.get("http") or {}
    http = HttpConfig(
        max_concurrency_per_domain=int(http_raw.get("max_concurrency_per_domain", 4)),
        min_delay_seconds=float(http_raw.get("min_delay_seconds", 0.4)),
        jitter_seconds=float(http_raw.get("jitter_seconds", 0.3)),
        timeout_seconds=float(http_raw.get("timeout_seconds", 30.0)),
        max_retries=int(http_raw.get("max_retries", 3)),
        retry_backoff_seconds=float(http_raw.get("retry_backoff_seconds", 2.0)),
    )

    inc_raw = raw.get("incremental") or {}
    incremental = IncrementalConfig(
        detail_refresh_days=int(inc_raw.get("detail_refresh_days", 7)),
    )

    searches: list[SearchQuery] = []
    for item in raw.get("searches") or []:
        searches.append(
            SearchQuery(
                name=str(item["name"]),
                vertical=Vertical(item["vertical"]),
                source=str(item["source"]),
                enabled=bool(item.get("enabled", True)),
                params=dict(item.get("params") or {}),
            )
        )

    return AppConfig(
        database_path=db_path,
        http=http,
        incremental=incremental,
        searches=searches,
    )
