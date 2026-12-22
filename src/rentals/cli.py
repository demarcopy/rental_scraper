"""CLI principal de la plataforma de ingesta de alquileres."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Sequence

from rentals.core.config import load_config
from rentals.core.models import Vertical
from rentals.core.runner import IncrementalRunner
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import build_default_registry


def _default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _cmd_sources(_: argparse.Namespace) -> int:
    registry = build_default_registry()
    sources = registry.list_sources()
    if not sources:
        print("No hay conectores registrados todavía. Se agregarán a partir del Step 2.")
        return 0

    for adapter in sources:
        verticals = ", ".join(sorted(v.value for v in adapter.supported_verticals))
        print(f"- {adapter.name} (verticales: {verticals})")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    root = _default_project_root()
    cfg = load_config(Path(args.config), project_root=root)
    with SQLiteRepository(cfg.database_path) as repo:
        stats = repo.get_stats()

    if args.json:
        print(json.dumps(stats, indent=2, ensure_ascii=False))
        return 0

    print(f"Base de datos: {stats['database_path']}")
    print(f"Snapshots de precio totales: {stats['snapshots_total']}")
    if not stats["groups"]:
        print("Sin avisos cargados todavía.")
    else:
        print("\nResumen por vertical y fuente:")
        for group in stats["groups"]:
            print(
                f"  - [{group['vertical']}] {group['source']}: "
                f"{group['total']} total ({group['active']} activos) | "
                f"precio {group['pct_price']}% | m2 {group['pct_area']}% | "
                f"barrio {group['pct_neighborhood']}% | coords {group['pct_coords']}%"
            )

    if stats["recent_runs"]:
        print("\nÚltimas corridas:")
        for run in stats["recent_runs"]:
            print(
                f"  #{run['id']} {run['search_name']} [{run['source']}/{run['vertical']}] "
                f"status={run['status']} encontrados={run['summaries_found']} "
                f"descargados={run['details_fetched']} omitidos={run['details_skipped']} "
                f"errores={run['errors_count']}"
            )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    root = _default_project_root()
    cfg = load_config(Path(args.config), project_root=root)
    registry = build_default_registry()

    selected = [
        search
        for search in cfg.searches
        if (args.include_disabled or search.enabled)
        and (args.search is None or search.name == args.search)
        and (args.source is None or search.source == args.source.lower())
        and (args.vertical is None or search.vertical == Vertical(args.vertical))
    ]

    if not selected:
        print("No se encontraron búsquedas habilitadas que coincidan con los filtros.")
        return 0

    async def _run_all() -> None:
        with SQLiteRepository(cfg.database_path) as repo:
            runner = IncrementalRunner(
                repo,
                registry,
                http_config=cfg.http,
                incremental_config=cfg.incremental,
            )
            for query in selected:
                if args.max_pages is not None:
                    query.params["max_pages"] = args.max_pages
                print(f"Ejecutando búsqueda '{query.name}' ({query.source} / {query.vertical.value})...")
                stats = await runner.run_search(query, force_refresh=args.force_refresh)
                print(
                    f"  OK run #{stats.run_id} | status={stats.status} | "
                    f"listados={stats.summaries_found} | fichas={stats.details_fetched} | "
                    f"omitidos={stats.details_skipped} | nuevos={stats.listings_inserted} | "
                    f"actualizados={stats.listings_updated} | snapshots={stats.snapshots_created} | "
                    f"errores={stats.errors_count}"
                )

    asyncio.run(_run_all())
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    root = _default_project_root()
    cfg = load_config(Path(args.config), project_root=root)
    vertical = Vertical(args.vertical) if args.vertical else None
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = root / output_path

    with SQLiteRepository(cfg.database_path) as repo:
        count = repo.export_listings(
            output_path,
            vertical=vertical,
            source=args.source,
            fmt=args.format,
        )

    print(f"Exportados {count} registros en: {output_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    default_config = str(_default_project_root() / "configs" / "searches.yaml")
    parser = argparse.ArgumentParser(
        prog="rentals",
        description="Plataforma de ingesta multi-fuente para alquileres permanentes y vacacionales.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    sources_parser = subparsers.add_parser("sources", help="Lista los conectores registrados.")
    sources_parser.set_defaults(handler=_cmd_sources)

    stats_parser = subparsers.add_parser("stats", help="Muestra estadísticas de la base SQLite.")
    stats_parser.add_argument("--config", default=default_config, help="Ruta a searches.yaml.")
    stats_parser.add_argument("--json", action="store_true", help="Imprime salida en JSON.")
    stats_parser.set_defaults(handler=_cmd_stats)

    run_parser = subparsers.add_parser("run", help="Ejecuta búsquedas configuradas.")
    run_parser.add_argument("--config", default=default_config, help="Ruta a searches.yaml.")
    run_parser.add_argument("--search", help="Nombre exacto de una búsqueda en searches.yaml.")
    run_parser.add_argument("--source", help="Filtrar por conector.")
    run_parser.add_argument("--vertical", choices=[v.value for v in Vertical], help="Filtrar por vertical.")
    run_parser.add_argument("--include-disabled", action="store_true", help="Incluir búsquedas con enabled: false.")
    run_parser.add_argument("--force-refresh", action="store_true", help="Ignorar caché incremental y bajar fichas.")
    run_parser.add_argument("--max-pages", type=int, help="Sobrescribe el límite máximo de páginas de listado.")
    run_parser.set_defaults(handler=_cmd_run)

    export_parser = subparsers.add_parser("export", help="Exporta avisos desde SQLite a CSV o JSONL.")
    export_parser.add_argument("--config", default=default_config, help="Ruta a searches.yaml.")
    export_parser.add_argument("--vertical", choices=[v.value for v in Vertical], help="Filtrar por vertical.")
    export_parser.add_argument("--source", help="Filtrar por conector.")
    export_parser.add_argument("--format", choices=["csv", "jsonl"], default="csv", help="Formato de salida.")
    export_parser.add_argument("--output", required=True, help="Archivo de destino.")
    export_parser.set_defaults(handler=_cmd_export)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
