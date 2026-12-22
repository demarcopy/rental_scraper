"""Servidor HTTP local liviano para gestionar perfiles y probar la plataforma."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import asdict
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from rentals.core.config import delete_search_profile, load_config, save_search_profile
from rentals.core.dedup import deduplicate_listings
from rentals.core.geo import AvoidCircle, AvoidZonesStore, PointOfInterest, PointsOfInterestStore
from rentals.core.models import SearchFilters, SearchQuery
from rentals.core.runner import IncrementalRunner
from rentals.core.storage import SQLiteRepository
from rentals.sources.registry import SourceRegistry, build_default_registry
from rentals.web.evaluation import evaluate_listings


class WebAppContext:
    """Estado compartido por los handlers del servidor local."""

    def __init__(
        self,
        *,
        project_root: Path,
        config_path: Path,
        registry: SourceRegistry | None = None,
    ) -> None:
        self.project_root = project_root
        self.config_path = config_path
        self.registry = registry or build_default_registry()
        self.run_lock = threading.Lock()


class RentalsWebHandler(SimpleHTTPRequestHandler):
    """Sirve la interfaz estática en `web/` y expone endpoints JSON en `/api/*`."""

    context: WebAppContext

    def __init__(self, *args: Any, directory: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if path == "/api/config":
            self._handle_get_config()
            return
        if path == "/api/stats":
            self._handle_get_stats()
            return
        if path == "/api/filters":
            self._handle_get_filters()
            return
        if path == "/api/listings":
            self._handle_get_listings(params)
            return
        if path == "/api/geo/avoid":
            self._handle_get_avoid_zones()
            return
        if path == "/api/geo/poi":
            self._handle_get_pois()
            return
        if path == "/api/filter-presets":
            self._handle_get_filter_presets()
            return

        if path in {"/", "/index.html", "/styles.css", "/app.js"} or path.startswith("/vendor/"):
            super().do_GET()
            return

        self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/runs":
            self._handle_post_run()
            return
        if path == "/api/runs/all":
            self._handle_post_run_all()
            return
        if path == "/api/profiles":
            self._handle_post_profile()
            return
        if path == "/api/profiles/delete":
            self._handle_delete_profile()
            return
        if path == "/api/db/clear":
            self._handle_post_clear()
            return
        if path == "/api/geo/avoid":
            self._handle_post_avoid_zone()
            return
        if path == "/api/geo/avoid/delete":
            self._handle_delete_avoid_zone()
            return
        if path == "/api/geo/poi":
            self._handle_post_poi()
            return
        if path == "/api/geo/poi/delete":
            self._handle_delete_poi()
            return
        if path == "/api/filter-presets":
            self._handle_post_filter_preset()
            return
        if path == "/api/filter-presets/delete":
            self._handle_delete_filter_preset()
            return

        self._send_json(404, {"error": f"Ruta no encontrada: {path}"})

    def _handle_get_config(self) -> None:
        try:
            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            sources = [{"name": adapter.name} for adapter in self.context.registry.list_sources()]
            registered_names = {s["name"] for s in sources}
            searches = [
                {
                    "name": s.name,
                    "source": s.source,
                    "enabled": s.enabled,
                    "available": s.source in registered_names,
                    "params": s.params,
                    "filters": s.filters.to_dict(),
                }
                for s in cfg.searches
            ]
            self._send_json(
                200,
                {
                    "database_path": str(cfg.database_path),
                    "sources": sources,
                    "searches": searches,
                    "run_in_progress": self.context.run_lock.locked(),
                },
            )
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_get_stats(self) -> None:
        try:
            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            with SQLiteRepository(cfg.database_path) as repo:
                stats = repo.get_stats()
            self._send_json(200, stats)
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_get_filters(self) -> None:
        try:
            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            with SQLiteRepository(cfg.database_path) as repo:
                options = repo.get_filter_options()
            self._send_json(200, options)
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_get_listings(self, params: dict[str, list[str]]) -> None:
        try:
            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            max_price_raw = _first_param(params, "max_price")
            max_price = float(max_price_raw) if max_price_raw else None
            bedrooms_raw = _first_param(params, "bedrooms")
            bedrooms = float(bedrooms_raw) if bedrooms_raw else None
            tier_filter = (_first_param(params, "tier") or "").lower() or None
            dedupe_raw = (_first_param(params, "dedupe") or "1").lower()
            dedupe_enabled = dedupe_raw not in {"0", "false", "no"}
            sort_key = _first_param(params, "sort") or "score"
            limit = max(1, min(int(_first_param(params, "limit") or 40), 500))
            offset = max(0, int(_first_param(params, "offset") or 0))

            with SQLiteRepository(cfg.database_path) as repo:
                # Evaluamos sobre toda la base para calcular medianas reales por barrio.
                all_items, _ = repo.list_listings(limit=5000, offset=0)
                price_history = repo.get_price_history_summary()

            if dedupe_enabled:
                corpus, dedup_stats = deduplicate_listings(all_items)
            else:
                corpus = [
                    {
                        **item,
                        "duplicate_count": 1,
                        "sources_present": [item.get("source")] if item.get("source") else [],
                        "duplicates": [
                            {
                                "source": item.get("source"),
                                "external_id": item.get("external_id"),
                                "url": item.get("url"),
                                "title": item.get("title"),
                                "currency": item.get("currency"),
                                "price_amount": item.get("price_amount"),
                                "common_expenses_amount": item.get("common_expenses_amount"),
                            }
                        ],
                    }
                    for item in all_items
                ]
                dedup_stats = {
                    "raw_count": len(all_items),
                    "unique_count": len(all_items),
                    "duplicates_removed": 0,
                    "clusters_merged": 0,
                }

            avoid_store = AvoidZonesStore(self.context.project_root)
            poi_store = PointsOfInterestStore(self.context.project_root)
            evaluated = evaluate_listings(
                corpus,
                avoid_store=avoid_store,
                poi_store=poi_store,
                price_history=price_history,
            )

            # Aplicar filtros de consulta sobre el conjunto ya evaluado.
            source_f = (_first_param(params, "source") or "").lower() or None
            neigh_f = _first_param(params, "neighborhood")
            prop_f = _first_param(params, "property_type")
            curr_f = (_first_param(params, "currency") or "").upper() or None
            query_f = (_first_param(params, "q") or "").strip().lower() or None

            filtered: list[dict[str, Any]] = []
            tier_counts = {"optimo": 0, "bueno": 0, "aceptable": 0, "revisar": 0}
            for item in evaluated:
                sources_here = {str(s).lower() for s in (item.get("sources_present") or [item.get("source")]) if s}
                if source_f and source_f not in sources_here:
                    continue
                if neigh_f and item.get("neighborhood") != neigh_f:
                    continue
                if prop_f and item.get("property_type") != prop_f:
                    continue
                if bedrooms is not None and item.get("bedrooms") != bedrooms:
                    continue
                if curr_f and (item.get("currency") or "").upper() != curr_f:
                    continue
                if max_price is not None:
                    total_uyu = item["evaluation"].get("total_monthly_uyu")
                    price_val = item.get("price_amount")
                    comparable = total_uyu if curr_f in (None, "UYU") else price_val
                    if comparable is None or float(comparable) > max_price:
                        continue
                if query_f:
                    blob = " ".join(
                        str(item.get(k) or "")
                        for k in ("title", "description", "neighborhood", "address")
                    ).lower()
                    if query_f not in blob:
                        continue

                t_key = item["evaluation"]["tier"]
                if t_key in tier_counts:
                    tier_counts[t_key] += 1

                if tier_filter and t_key != tier_filter:
                    continue
                filtered.append(item)

            if sort_key == "score":
                filtered.sort(key=lambda x: (-x["evaluation"]["overall_score"], x["evaluation"].get("total_monthly_uyu") or 1e12))
            elif sort_key == "price_asc":
                filtered.sort(key=lambda x: (x["evaluation"].get("total_monthly_uyu") is None, x["evaluation"].get("total_monthly_uyu") or 1e12))
            elif sort_key == "price_desc":
                filtered.sort(key=lambda x: (x["evaluation"].get("total_monthly_uyu") is None, -(x["evaluation"].get("total_monthly_uyu") or 0)))
            elif sort_key == "area_desc":
                filtered.sort(key=lambda x: (x.get("area_m2") is None, -(x.get("area_m2") or 0)))
            else:
                filtered.sort(key=lambda x: (x.get("last_seen_at") or "", x.get("external_id") or ""), reverse=True)

            total = len(filtered)
            page_items = filtered[offset : offset + limit]
            self._send_json(
                200,
                {
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "tier_counts": tier_counts,
                    "dedup_stats": dedup_stats,
                    "avoid_zones_configured": avoid_store.list_payload()["total"],
                    "pois_configured": poi_store.list_payload()["total"],
                    "items": page_items,
                },
            )
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_post_profile(self) -> None:
        try:
            body = self._read_json_body()
            name = str(body.get("name") or "").strip()
            source = str(body.get("source") or "infocasas").strip().lower()
            if not name:
                self._send_json(400, {"error": "El nombre del perfil es obligatorio."})
                return

            params: dict[str, Any] = {"city": "montevideo"}
            prop_type_param = str(body.get("property_type") or "inmuebles").strip().lower()
            params["property_type"] = prop_type_param or "inmuebles"

            bedrooms_raw = body.get("bedrooms")
            bedrooms_int = int(bedrooms_raw) if bedrooms_raw is not None and str(bedrooms_raw).strip() != "" else None
            if bedrooms_int is not None:
                params["bedrooms"] = bedrooms_int

            neighborhood_raw = str(body.get("neighborhood") or "").strip()
            include_neigh = [item.strip() for item in neighborhood_raw.split(",") if item.strip()]
            if len(include_neigh) == 1:
                params["neighborhood"] = include_neigh[0]

            max_pages_raw = body.get("max_pages")
            params["max_pages"] = max(1, int(max_pages_raw)) if max_pages_raw else 5

            filter_prop_types: list[str] = []
            if prop_type_param == "apartamentos":
                filter_prop_types = ["Apartamento"]
            elif prop_type_param == "casas":
                filter_prop_types = ["Casa"]

            max_price_raw = body.get("max_price_uyu")
            max_price_uyu = float(max_price_raw) if max_price_raw is not None and str(max_price_raw).strip() != "" else None

            exclude_neigh_raw = body.get("exclude_neighborhoods") or []
            if isinstance(exclude_neigh_raw, str):
                exclude_neigh = [item.strip() for item in exclude_neigh_raw.split(",") if item.strip()]
            else:
                exclude_neigh = [str(item).strip() for item in exclude_neigh_raw if str(item).strip()]

            filters = SearchFilters(
                cities=["Montevideo"],
                neighborhoods=include_neigh,
                property_types=filter_prop_types,
                bedrooms_min=bedrooms_int,
                bedrooms_max=bedrooms_int,
                max_price_uyu=max_price_uyu,
                exclude_neighborhoods=exclude_neigh,
            )

            profile = SearchQuery(
                name=name,
                source=source,
                enabled=bool(body.get("enabled", True)),
                params=params,
                filters=filters,
            )
            save_search_profile(self.context.config_path, profile)
            self._send_json(200, {"ok": True, "profile": profile.to_dict()})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_delete_profile(self) -> None:
        try:
            body = self._read_json_body()
            name = str(body.get("name") or "").strip()
            if not name:
                self._send_json(400, {"error": "Falta el nombre del perfil a eliminar."})
                return
            deleted = delete_search_profile(self.context.config_path, name)
            if not deleted:
                self._send_json(404, {"error": f"No existe el perfil '{name}'."})
                return
            self._send_json(200, {"ok": True})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_post_run(self) -> None:
        if not self.context.run_lock.acquire(blocking=False):
            self._send_json(409, {"error": "Ya hay una corrida en ejecución. Esperá a que termine."})
            return

        try:
            body = self._read_json_body()
            search_name = str(body.get("search") or "").strip()
            max_pages_raw = body.get("max_pages")
            force_refresh = bool(body.get("force_refresh", False))

            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            matched = next((s for s in cfg.searches if s.name == search_name), None)
            if matched is None:
                self._send_json(404, {"error": f"Perfil '{search_name}' no encontrado en searches.yaml."})
                return

            params = dict(matched.params)
            if max_pages_raw is not None and str(max_pages_raw).strip() != "":
                params["max_pages"] = max(1, int(max_pages_raw))

            query = SearchQuery(
                name=matched.name,
                source=matched.source,
                params=params,
                filters=matched.filters,
                enabled=matched.enabled,
            )

            with SQLiteRepository(cfg.database_path) as repo:
                runner = IncrementalRunner(
                    repo,
                    self.context.registry,
                    http_config=cfg.http,
                    incremental_config=cfg.incremental,
                )
                stats = asyncio.run(runner.run_search(query, force_refresh=force_refresh))

            self._send_json(200, asdict(stats))
        except KeyError as exc:
            self._send_json(400, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": f"Error durante la corrida: {exc}"})
        finally:
            self.context.run_lock.release()

    def _handle_post_run_all(self) -> None:
        if not self.context.run_lock.acquire(blocking=False):
            self._send_json(409, {"error": "Ya hay una corrida en ejecución. Esperá a que termine."})
            return

        try:
            body = self._read_json_body()
            max_pages_raw = body.get("max_pages")
            force_refresh = bool(body.get("force_refresh", False))

            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            registered = {adapter.name for adapter in self.context.registry.list_sources()}
            targets = [s for s in cfg.searches if s.enabled and s.source in registered]
            if not targets:
                self._send_json(400, {"error": "No hay perfiles habilitados con conector activo."})
                return

            results: list[dict[str, Any]] = []
            totals = {
                "profiles_run": 0,
                "summaries_found": 0,
                "filtered_out": 0,
                "listings_inserted": 0,
                "listings_updated": 0,
                "errors_count": 0,
            }
            with SQLiteRepository(cfg.database_path) as repo:
                runner = IncrementalRunner(
                    repo,
                    self.context.registry,
                    http_config=cfg.http,
                    incremental_config=cfg.incremental,
                )
                for matched in targets:
                    params = dict(matched.params)
                    if max_pages_raw is not None and str(max_pages_raw).strip() != "":
                        params["max_pages"] = max(1, int(max_pages_raw))
                    query = SearchQuery(
                        name=matched.name,
                        source=matched.source,
                        params=params,
                        filters=matched.filters,
                        enabled=matched.enabled,
                    )
                    stats = asyncio.run(runner.run_search(query, force_refresh=force_refresh))
                    stats_dict = asdict(stats)
                    results.append(stats_dict)
                    totals["profiles_run"] += 1
                    totals["summaries_found"] += stats.summaries_found
                    totals["filtered_out"] += stats.filtered_out
                    totals["listings_inserted"] += stats.listings_inserted
                    totals["listings_updated"] += stats.listings_updated
                    totals["errors_count"] += stats.errors_count

            self._send_json(200, {"ok": True, **totals, "runs": results})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": f"Error durante la corrida masiva: {exc}"})
        finally:
            self.context.run_lock.release()

    def _handle_post_clear(self) -> None:
        if not self.context.run_lock.acquire(blocking=False):
            self._send_json(409, {"error": "No se puede limpiar la base mientras hay una corrida activa."})
            return

        try:
            cfg = load_config(self.context.config_path, project_root=self.context.project_root)
            with SQLiteRepository(cfg.database_path) as repo:
                repo.clear_all()
            self._send_json(200, {"ok": True})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})
        finally:
            self.context.run_lock.release()

    def _handle_get_avoid_zones(self) -> None:
        try:
            store = AvoidZonesStore(self.context.project_root)
            self._send_json(200, store.list_payload())
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_post_avoid_zone(self) -> None:
        try:
            body = self._read_json_body()
            kind = str(body.get("kind") or "circle").strip().lower()
            nombre = str(body.get("nombre") or "").strip()
            peso = float(body.get("peso", 10.0))
            motivo = str(body.get("motivo") or "").strip()
            store = AvoidZonesStore(self.context.project_root)

            if kind == "circle":
                store.add_circle(
                    AvoidCircle(
                        nombre=nombre,
                        latitud=float(body["latitud"]),
                        longitud=float(body["longitud"]),
                        radio_m=float(body.get("radio_m", 400.0)),
                        peso=peso,
                        motivo=motivo,
                    )
                )
            elif kind == "polygon":
                raw_pts = body.get("points") or []
                points = [(float(pt[0]), float(pt[1])) for pt in raw_pts if isinstance(pt, (list, tuple)) and len(pt) >= 2]
                store.add_polygon(nombre=nombre, points_latlon=points, peso=peso, motivo=motivo)
            else:
                self._send_json(400, {"error": f"Tipo de zona inválido: {kind}"})
                return

            self._send_json(200, {"ok": True, **store.list_payload()})
        except (KeyError, TypeError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_delete_avoid_zone(self) -> None:
        try:
            body = self._read_json_body()
            kind = str(body.get("kind") or "").strip().lower()
            nombre = str(body.get("nombre") or "").strip()
            store = AvoidZonesStore(self.context.project_root)
            deleted = store.delete_zone(kind=kind, nombre=nombre)
            if not deleted:
                self._send_json(404, {"error": f"Zona '{nombre}' no encontrada."})
                return
            self._send_json(200, {"ok": True, **store.list_payload()})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_get_pois(self) -> None:
        try:
            store = PointsOfInterestStore(self.context.project_root)
            self._send_json(200, store.list_payload())
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_post_poi(self) -> None:
        try:
            body = self._read_json_body()
            store = PointsOfInterestStore(self.context.project_root)
            store.add_point(
                PointOfInterest(
                    nombre=str(body.get("nombre") or "").strip(),
                    latitud=float(body["latitud"]),
                    longitud=float(body["longitud"]),
                    categoria=str(body.get("categoria") or "Otro").strip() or "Otro",
                    notas=str(body.get("notas") or "").strip(),
                )
            )
            self._send_json(200, {"ok": True, **store.list_payload()})
        except (KeyError, TypeError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_delete_poi(self) -> None:
        try:
            body = self._read_json_body()
            nombre = str(body.get("nombre") or "").strip()
            store = PointsOfInterestStore(self.context.project_root)
            deleted = store.delete_point(nombre)
            if not deleted:
                self._send_json(404, {"error": f"Punto clave '{nombre}' no encontrado."})
                return
            self._send_json(200, {"ok": True, **store.list_payload()})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _presets_path(self) -> Path:
        return self.context.project_root / "configs" / "filter_presets.json"

    def _load_filter_presets_list(self) -> list[dict[str, Any]]:
        path = self._presets_path()
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        presets = raw.get("presets") if isinstance(raw, dict) else []
        return [p for p in presets if isinstance(p, dict) and str(p.get("name") or "").strip()]

    def _save_filter_presets_list(self, presets: list[dict[str, Any]]) -> None:
        path = self._presets_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"presets": presets}, ensure_ascii=False, indent=2), encoding="utf-8")

    def _handle_get_filter_presets(self) -> None:
        try:
            presets = self._load_filter_presets_list()
            self._send_json(200, {"presets": presets, "total": len(presets)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_post_filter_preset(self) -> None:
        try:
            body = self._read_json_body()
            name = str(body.get("name") or "").strip()
            if not name:
                self._send_json(400, {"error": "El nombre del perfil de filtros es obligatorio."})
                return

            is_default = bool(body.get("is_default", False))
            preset = {
                "name": name,
                "is_default": is_default,
                "activePrefs": list(body.get("activePrefs") or []),
                "filters": dict(body.get("filters") or {}),
                "extraFilters": dict(body.get("extraFilters") or {}),
            }
            presets = self._load_filter_presets_list()
            if is_default:
                for p in presets:
                    p["is_default"] = False
            presets = [p for p in presets if str(p.get("name") or "").strip().lower() != name.lower()]
            presets.append(preset)
            self._save_filter_presets_list(presets)
            self._send_json(200, {"ok": True, "presets": presets, "total": len(presets)})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _handle_delete_filter_preset(self) -> None:
        try:
            body = self._read_json_body()
            name = str(body.get("name") or "").strip().lower()
            presets = self._load_filter_presets_list()
            kept = [p for p in presets if str(p.get("name") or "").strip().lower() != name]
            if len(kept) == len(presets):
                self._send_json(404, {"error": "Perfil de filtros no encontrado."})
                return
            self._save_filter_presets_list(kept)
            self._send_json(200, {"ok": True, "presets": kept, "total": len(kept)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        parsed = json.loads(raw) if raw.strip() else {}
        if not isinstance(parsed, dict):
            raise ValueError("El cuerpo JSON debe ser un objeto.")
        return parsed

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def create_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    config_path: Path,
    project_root: Path,
    registry: SourceRegistry | None = None,
) -> ThreadingHTTPServer:
    """Crea la instancia del servidor local lista para servir `web/` y `/api/*`."""
    web_dir = project_root / "web"
    if not web_dir.exists():
        raise FileNotFoundError(f"No existe la carpeta web: {web_dir}")

    context = WebAppContext(
        project_root=project_root,
        config_path=config_path,
        registry=registry,
    )

    class _BoundHandler(RentalsWebHandler):
        pass

    _BoundHandler.context = context

    return ThreadingHTTPServer(
        (host, port),
        lambda *args, **kwargs: _BoundHandler(*args, directory=str(web_dir), **kwargs),
    )


def _first_param(params: dict[str, list[str]], key: str) -> str | None:
    values = params.get(key)
    if not values:
        return None
    val = values[0].strip()
    return val or None
