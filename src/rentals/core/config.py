"""Carga, validación y persistencia de perfiles de búsqueda en YAML."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from rentals.core.models import SearchFilters, SearchQuery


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
    """Configuración completa de ingesta y perfiles guardados."""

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
                source=str(item["source"]),
                enabled=bool(item.get("enabled", True)),
                params=dict(item.get("params") or {}),
                filters=SearchFilters.from_dict(item.get("filters")),
            )
        )

    return AppConfig(
        database_path=db_path,
        http=http,
        incremental=incremental,
        searches=searches,
    )


def save_search_profile(config_path: Path, profile: SearchQuery) -> None:
    """Crea o actualiza un perfil de búsqueda dentro de `configs/searches.yaml`."""
    raw: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {} if config_path.exists() else {}
    searches: list[dict[str, Any]] = list(raw.get("searches") or [])

    serialized = profile.to_dict()
    replaced = False
    for idx, existing in enumerate(searches):
        if str(existing.get("name", "")).strip() == profile.name:
            searches[idx] = serialized
            replaced = True
            break
    if not replaced:
        searches.append(serialized)

    raw["searches"] = searches
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def delete_search_profile(config_path: Path, name: str) -> bool:
    """Elimina un perfil por nombre desde `configs/searches.yaml`."""
    if not config_path.exists():
        return False
    raw: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    searches: list[dict[str, Any]] = list(raw.get("searches") or [])
    new_searches = [item for item in searches if str(item.get("name", "")).strip() != name.strip()]
    if len(new_searches) == len(searches):
        return False

    raw["searches"] = new_searches
    config_path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return True


def set_search_profile_enabled(config_path: Path, name: str, enabled: bool) -> bool:
    """Activa o pausa un perfil de búsqueda en `configs/searches.yaml`."""
    if not config_path.exists():
        return False
    raw: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    searches: list[dict[str, Any]] = list(raw.get("searches") or [])
    target = name.strip()
    found = False
    for item in searches:
        if str(item.get("name", "")).strip() == target:
            item["enabled"] = bool(enabled)
            found = True
            break
    if not found:
        return False

    raw["searches"] = searches
    config_path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return True
