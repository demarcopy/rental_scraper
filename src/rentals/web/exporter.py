"""Exportador de shortlist (HTML comparativo + paquete de fotos/JSON/prompt para IA) e importador de evaluación visual IA."""

from __future__ import annotations

import asyncio
import html
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def build_export_bundle(
    items: list[dict[str, Any]],
    *,
    exports_dir: Path,
    label: str = "favoritas",
    notes: dict[str, dict[str, Any]] | None = None,
    ai_reviews: dict[str, dict[str, Any]] | None = None,
    download_photos: bool = True,
    max_photos_per_listing: int = 5,
    photo_downloader: Any | None = None,
) -> dict[str, Any]:
    """Genera carpeta y archivo `.zip` con `comparativo.html`, `datos.json`, `prompt_evaluacion.md` y `fotos/`."""
    if not items:
        raise ValueError("No hay avisos seleccionados para exportar.")

    safe_label = re.sub(r"[^a-z0-9_-]+", "_", label.lower()).strip("_") or "shortlist"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    folder_name = f"{safe_label}_{stamp}"
    bundle_dir = exports_dir / folder_name
    bundle_dir.mkdir(parents=True, exist_ok=True)

    notes_map = notes or {}
    reviews_map = ai_reviews or {}

    photo_map: dict[str, list[str]] = {}
    photos_downloaded = 0
    if download_photos:
        photos_dir = bundle_dir / "fotos"
        if photo_downloader is not None:
            photo_map, photos_downloaded = photo_downloader(items, photos_dir, max_photos_per_listing)
        else:
            photo_map, photos_downloaded = asyncio.run(
                _download_listing_photos(items, photos_dir, max_per_listing=max_photos_per_listing)
            )

    structured = _build_structured_records(items, notes_map, reviews_map, photo_map)

    # 1. datos.json
    datos_path = bundle_dir / "datos.json"
    datos_path.write_text(json.dumps(structured, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2. prompt_evaluacion.md
    prompt_path = bundle_dir / "prompt_evaluacion.md"
    prompt_path.write_text(_build_ai_prompt_markdown(structured), encoding="utf-8")

    # 3. comparativo.html (autocontenido para abrir en celular o compartir)
    html_path = bundle_dir / "comparativo.html"
    html_path.write_text(
        _build_comparative_html(structured, title=f"Comparativo {label} ({len(structured)} propiedades)"),
        encoding="utf-8",
    )

    # 4. Empaquetar en .zip para descarga directa desde el navegador
    zip_filename = f"{folder_name}.zip"
    zip_path = exports_dir / zip_filename
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arcname = f"{folder_name}/{file_path.relative_to(bundle_dir).as_posix()}"
                zf.write(file_path, arcname=arcname)

    return {
        "ok": True,
        "folder_name": folder_name,
        "folder_path": str(bundle_dir),
        "zip_filename": zip_filename,
        "html_filename": f"{folder_name}/comparativo.html",
        "listings_count": len(structured),
        "photos_downloaded": photos_downloaded,
        "download_zip_url": f"/api/exports/{zip_filename}",
        "open_html_url": f"/api/exports/{folder_name}/comparativo.html",
    }


async def _download_listing_photos(
    items: list[dict[str, Any]],
    photos_root: Path,
    *,
    max_per_listing: int = 5,
) -> tuple[dict[str, list[str]], int]:
    """Descarga concurrentemente hasta `max_per_listing` fotos por propiedad."""
    photos_root.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(8)
    photo_map: dict[str, list[str]] = {}
    downloaded = 0

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*;q=0.8"},
        follow_redirects=True,
        timeout=15.0,
    ) as client:

        async def _fetch_one(key: str, folder_slug: str, idx: int, url: str) -> tuple[str, int, str | None]:
            async with sem:
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200 or len(resp.content) < 1000:
                        return key, idx, None
                    ctype = (resp.headers.get("content-type") or "").lower()
                    ext = ".webp" if "webp" in ctype else ".png" if "png" in ctype else ".jpg"
                    dest_dir = photos_root / folder_slug
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest = dest_dir / f"{idx:02d}{ext}"
                    dest.write_bytes(resp.content)
                    return key, idx, f"fotos/{folder_slug}/{dest.name}"
                except Exception:  # noqa: BLE001
                    return key, idx, None

        tasks = []
        for item in items:
            key = f"{item.get('source')}:{item.get('external_id')}"
            slug = _safe_folder_slug(key, item.get("neighborhood"))
            urls = list(item.get("images") or [])
            if not urls and item.get("image_url"):
                urls = [item["image_url"]]
            photo_map[key] = []
            for idx, url in enumerate(urls[: max(1, min(max_per_listing, 8))], start=1):
                tasks.append(_fetch_one(key, slug, idx, str(url)))

        results = await asyncio.gather(*tasks)
        grouped: dict[str, list[tuple[int, str]]] = {}
        for key, idx, rel in results:
            if rel:
                grouped.setdefault(key, []).append((idx, rel))
                downloaded += 1

        for key, pairs in grouped.items():
            pairs.sort(key=lambda x: x[0])
            photo_map[key] = [rel for _, rel in pairs]

    return photo_map, downloaded


def _build_structured_records(
    items: list[dict[str, Any]],
    notes_map: dict[str, dict[str, Any]],
    reviews_map: dict[str, dict[str, Any]],
    photo_map: dict[str, list[str]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for item in items:
        key = f"{item.get('source')}:{item.get('external_id')}"
        ev = item.get("evaluation") or {}
        note_entry = notes_map.get(key) or {}
        ai_entry = reviews_map.get(key) or None
        remote_photos = list(item.get("images") or ([] if not item.get("image_url") else [item["image_url"]]))
        records.append(
            {
                "key": key,
                "source": item.get("source"),
                "sources_present": item.get("sources_present") or [item.get("source")],
                "url": item.get("url"),
                "title": item.get("title"),
                "neighborhood": item.get("neighborhood"),
                "address": item.get("address"),
                "property_type": item.get("property_type"),
                "bedrooms": item.get("bedrooms"),
                "bathrooms": item.get("bathrooms"),
                "area_m2": item.get("area_m2"),
                "condition": item.get("condition"),
                "construction_year": item.get("construction_year"),
                "disposition": item.get("disposition"),
                "orientation": item.get("orientation"),
                "floor": item.get("floor"),
                "currency": item.get("currency"),
                "price_amount": item.get("price_amount"),
                "common_expenses_currency": item.get("common_expenses_currency"),
                "common_expenses_amount": item.get("common_expenses_amount"),
                "total_monthly_uyu": ev.get("total_monthly_uyu"),
                "cost_per_m2_uyu": ev.get("cost_per_m2_uyu"),
                "overall_score": ev.get("overall_score"),
                "tier": ev.get("tier"),
                "tier_badge": ev.get("tier_badge"),
                "scores": ev.get("scores") or {},
                "guarantees": ev.get("guarantees") or [],
                "detected_amenities": ev.get("detected_amenities") or [],
                "pros": ev.get("pros") or [],
                "alerts": ev.get("alerts") or [],
                "poi_distances": ev.get("poi_distances") or [],
                "latitude": item.get("latitude"),
                "longitude": item.get("longitude"),
                "user_status": note_entry.get("status") or "",
                "user_note": note_entry.get("note") or "",
                "ai_review": ai_entry,
                "local_photos": photo_map.get(key) or [],
                "remote_photos": remote_photos[:8],
                "description": (item.get("description") or "")[:900],
            }
        )
    return records


def _build_ai_prompt_markdown(records: list[dict[str, Any]]) -> str:
    lines = [
        "# Prompt de Evaluación Visual de Alquileres (Montevideo)",
        "",
        "Adjuntá este archivo junto con `datos.json` y la carpeta `fotos/` en tu IA con visión (Gemini, ChatGPT o Claude).",
        "",
        "---",
        "",
        "## Instrucciones para la IA",
        "",
        "Actuá como un asesor inmobiliario muy exigente evaluando departamentos en alquiler en Montevideo a partir de sus **fotos reales** y sus datos duros (`datos.json`).",
        "No te dejes engañar por el precio bajo: priorizá cómo se ve realmente el departamento para vivir cómodo.",
        "",
        "Para cada propiedad (`key` en `datos.json` y su carpeta en `fotos/`), evaluá de **0 a 10**:",
        "1. **Cocina y baño**: ¿se ven modernos/reciclados o viejos/gastados?",
        "2. **Luminosidad real**: ¿entra luz natural de verdad o se ven ventanas chicas/pozo de aire/oscuro?",
        "3. **Estado general y terminaciones**: pintura, pisos, aberturas, sensación de amplitud y mantenimiento.",
        "4. **Red flags visuales**: humedad, cables a la vista, baño de época, fotos engañosas o render sin fotos reales.",
        "",
        "### Formato de respuesta esperado",
        "1. Primero hacé un **ranking ordenado del mejor al peor** con una tabla clara y recomendá cuáles **agendar visita** y cuáles **descartar**.",
        "2. Al final de tu respuesta, incluí **exactamente este bloque JSON** (para poder importarlo de vuelta a la app con 1 clic):",
        "",
        "```json",
        "[",
        "  {",
        f'    "key": "{records[0]["key"] if records else "infocasas:12345"}",',
        '    "visual_score": 8.6,',
        '    "kitchen_bath": 8.5,',
        '    "natural_light": 9.0,',
        '    "condition_visual": 8.5,',
        '    "recommendation": "visitar",',
        '    "verdict": "Cocina moderna integrada y excelente entrada de sol; baño prolijo.",',
        '    "red_flags": []',
        "  }",
        "]",
        "```",
        "",
        "Valores posibles para `recommendation`: `\"visitar\"`, `\"duda\"` o `\"descartar\"`.",
        "",
        "---",
        "",
        f"## Propiedades incluidas ({len(records)})",
        "",
    ]
    for idx, r in enumerate(records, start=1):
        price = _fmt_price(r.get("price_amount"), r.get("currency"))
        gc = _fmt_price(r.get("common_expenses_amount"), r.get("common_expenses_currency") or "UYU") if r.get("common_expenses_amount") else "GC s/d"
        photos_info = f"{len(r['local_photos'])} fotos locales" if r["local_photos"] else f"{len(r['remote_photos'])} URLs"
        lines.append(
            f"{idx}. **`{r['key']}`** — {r.get('neighborhood') or 'Montevideo'} · {price} (+ {gc}) · "
            f"{int(round(r['area_m2'])) if r.get('area_m2') else '?'} m² · {r.get('condition') or 's/d'} ({photos_info})"
        )
        if r.get("user_note"):
            lines.append(f"   - Nota personal: {r['user_note']}")
    return "\n".join(lines) + "\n"


def _build_comparative_html(records: list[dict[str, Any]], *, title: str) -> str:
    cards_html: list[str] = []
    for idx, r in enumerate(records, start=1):
        photos = r["local_photos"] or r["remote_photos"]
        cover = photos[0] if photos else ""
        thumbs = photos[:5]
        price = _fmt_price(r.get("price_amount"), r.get("currency"))
        gc = f"+ {_fmt_price(r.get('common_expenses_amount'), r.get('common_expenses_currency') or 'UYU')} GC" if r.get("common_expenses_amount") else "GC sin dato"
        total = f"Total $ {int(r['total_monthly_uyu']):,}".replace(",", ".") if r.get("total_monthly_uyu") else ""
        m2_txt = f"{int(round(r['area_m2']))} m²" if r.get("area_m2") else ""
        meta = " · ".join(
            p
            for p in [
                r.get("condition"),
                r.get("disposition"),
                f"Piso {r['floor']}" if r.get("floor") else None,
                str(r["construction_year"]) if r.get("construction_year") else None,
                m2_txt or None,
            ]
            if p
        )
        scores = r.get("scores") or {}
        guarantees = "".join(f'<span class="pill g">{html.escape(g)}</span>' for g in (r.get("guarantees") or []))
        pois = "".join(
            f'<span class="pill poi">⭐ {html.escape(p["nombre"])}: {p["distance_m"]} m (~{p["walk_min"]} min)</span>'
            for p in (r.get("poi_distances") or [])[:2]
        )
        ai = r.get("ai_review") or {}
        ai_html = ""
        if ai.get("visual_score") is not None:
            rf = "".join(f"<li>⚠ {html.escape(str(f))}</li>" for f in (ai.get("red_flags") or []))
            ai_html = (
                f'<div class="ai-box"><strong>🤖 Visual IA: {float(ai["visual_score"]):.1f}/10</strong>'
                f' ({html.escape(str(ai.get("recommendation") or ""))})'
                f'<div>{html.escape(str(ai.get("verdict") or ""))}</div>'
                f'{f"<ul>{rf}</ul>" if rf else ""}</div>'
            )

        note_html = (
            f'<div class="note-box">📝 <strong>Tu nota:</strong> {html.escape(str(r["user_note"]))}</div>'
            if r.get("user_note")
            else ""
        )

        wa_msg = (
            f"Hola! Vi el apartamento en {r.get('neighborhood') or 'Montevideo'} "
            f"publicado a {price} ({gc}): {r.get('url')}. "
            "¿Sigue disponible? ¿Qué garantías aceptan y se podría coordinar visita?"
        )
        wa_href = f"https://wa.me/?text={quote(wa_msg)}"

        thumbs_html = "".join(
            f'<img src="{html.escape(u)}" loading="lazy" referrerpolicy="no-referrer" alt="" />'
            for u in thumbs[1:]
        )
        maps_btn = (
            f'<a class="btn sec" href="https://www.google.com/maps?q={r["latitude"]},{r["longitude"]}" target="_blank">📍 Mapa</a>'
            if r.get("latitude") is not None and r.get("longitude") is not None
            else ""
        )

        cards_html.append(
            f"""
            <article class="card">
              <div class="media">
                {f'<img class="cover" src="{html.escape(cover)}" referrerpolicy="no-referrer" alt="" />' if cover else '<div class="no-img">Sin fotos</div>'}
                <span class="badge">{html.escape(str(r.get("tier_badge") or "Opción"))} · #{idx}</span>
                <span class="score-pill">{int(r.get("overall_score") or 0)}/100</span>
              </div>
              {f'<div class="thumbs">{thumbs_html}</div>' if thumbs_html else ''}
              <div class="body">
                <div class="zone">{html.escape(str(r.get("neighborhood") or "Montevideo"))} · {html.escape(str(r.get("source") or ""))} · <code>{html.escape(r["key"])}</code></div>
                <h2>{html.escape(str(r.get("title") or "Sin título"))}</h2>
                <div class="meta">{html.escape(meta)}</div>
                <div class="price-row">
                  <strong>{html.escape(price)}</strong>
                  <span>{html.escape(gc)}</span>
                  {f'<span class="total">{html.escape(total)}</span>' if total else ''}
                </div>
                <div class="bars">
                  {_html_bar("Estado", scores.get("estado"))}
                  {_html_bar("Luz", scores.get("luz"))}
                  {_html_bar("Precio", scores.get("precio_barrio"))}
                  {_html_bar("Gastos", scores.get("gastos"))}
                </div>
                {f'<div class="pills">{pois}{guarantees}</div>' if (pois or guarantees) else ''}
                {ai_html}
                {note_html}
                <div class="actions">
                  <a class="btn pri" href="{html.escape(str(r.get("url") or "#"))}" target="_blank">Abrir aviso ↗</a>
                  <a class="btn wa" href="{html.escape(wa_href)}" target="_blank">💬 WhatsApp</a>
                  {maps_btn}
                </div>
              </div>
            </article>
            """
        )

    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  :root {{ --bg:#f6f3ee; --card:#fff; --ink:#102438; --muted:#516579; --navy:#0e2a47; --ocean:#0c7b93; --border:#e4ddd2; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); }}
  header {{ background:linear-gradient(135deg,#0b2239,#0e4a63); color:#fff; padding:26px 20px; }}
  header .inner {{ max-width:1200px; margin:0 auto; }}
  header h1 {{ margin:0 0 6px; font-size:24px; }}
  header p {{ margin:0; opacity:.85; font-size:13.5px; }}
  main {{ max-width:1200px; margin:22px auto 50px; padding:0 16px; display:grid; grid-template-columns:repeat(auto-fill,minmax(340px,1fr)); gap:18px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:16px; overflow:hidden; display:flex; flex-direction:column; box-shadow:0 4px 16px rgba(16,36,56,.06); }}
  .media {{ position:relative; height:215px; background:#dce5ec; }}
  .cover {{ width:100%; height:100%; object-fit:cover; display:block; }}
  .no-img {{ height:100%; display:grid; place-items:center; color:var(--muted); font-weight:700; }}
  .badge,.score-pill {{ position:absolute; top:10px; padding:4px 10px; border-radius:999px; font-size:12px; font-weight:800; }}
  .badge {{ left:10px; background:rgba(14,42,71,.88); color:#fff; }}
  .score-pill {{ right:10px; background:rgba(255,255,255,.94); color:var(--navy); }}
  .thumbs {{ display:grid; grid-template-columns:repeat(4,1fr); gap:4px; padding:6px 8px 0; }}
  .thumbs img {{ width:100%; height:56px; object-fit:cover; border-radius:6px; }}
  .body {{ padding:14px 16px 16px; display:flex; flex-direction:column; gap:9px; flex:1; }}
  .zone {{ font-size:11px; font-weight:800; text-transform:uppercase; color:var(--ocean); }}
  .zone code {{ text-transform:none; background:#eef3f7; padding:1px 5px; border-radius:4px; color:var(--navy); }}
  h2 {{ margin:0; font-size:16px; color:var(--navy); line-height:1.3; }}
  .meta {{ font-size:12.5px; color:var(--muted); }}
  .price-row {{ display:flex; flex-wrap:wrap; align-items:baseline; gap:8px; background:#faf7f2; border:1px solid var(--border); border-radius:10px; padding:8px 10px; }}
  .price-row strong {{ font-size:18px; color:var(--navy); }}
  .price-row span {{ font-size:12.5px; color:var(--muted); }}
  .price-row .total {{ margin-left:auto; font-weight:700; color:#16794f; }}
  .bars {{ display:grid; grid-template-columns:1fr 1fr; gap:6px 10px; }}
  .bar-row {{ font-size:11.5px; display:flex; justify-content:space-between; margin-bottom:2px; color:var(--muted); }}
  .track {{ height:6px; background:#e7e1d7; border-radius:999px; overflow:hidden; }}
  .fill {{ height:100%; border-radius:999px; }}
  .fill.hi {{ background:#16794f; }} .fill.md {{ background:#c98a12; }} .fill.lo {{ background:#be2e3e; }}
  .pills {{ display:flex; flex-wrap:wrap; gap:5px; }}
  .pill {{ padding:3px 8px; border-radius:7px; font-size:11.5px; font-weight:700; }}
  .pill.g {{ background:#eef3fb; color:#1c447a; }}
  .pill.poi {{ background:#fef8e4; color:#7c5206; }}
  .ai-box {{ background:#eef2ff; border:1px solid #c7d2fe; border-radius:10px; padding:8px 10px; font-size:12.5px; color:#1e1b4b; }}
  .ai-box ul {{ margin:4px 0 0; padding-left:16px; }}
  .note-box {{ background:#fdf0ea; border:1px solid #f2cab8; border-radius:9px; padding:7px 10px; font-size:12.5px; }}
  .actions {{ margin-top:auto; padding-top:8px; display:flex; flex-wrap:wrap; gap:7px; }}
  .btn {{ text-decoration:none; font-size:12.5px; font-weight:700; padding:7px 11px; border-radius:8px; }}
  .btn.pri {{ background:var(--navy); color:#fff; }}
  .btn.wa {{ background:#1b8f4d; color:#fff; }}
  .btn.sec {{ background:#efe6d7; color:var(--navy); }}
</style>
</head>
<body>
<header><div class="inner"><h1>{html.escape(title)}</h1><p>Generado el {generated} · Alquileres Montevideo</p></div></header>
<main>{''.join(cards_html)}</main>
</body>
</html>
"""


def _html_bar(label: str, value: Any) -> str:
    num = float(value if value is not None else 5.0)
    cls = "hi" if num >= 7.8 else "md" if num >= 5.8 else "lo"
    pct = min(100, max(5, num * 10))
    return (
        f'<div><div class="bar-row"><span>{html.escape(label)}</span><strong>{num:.1f}</strong></div>'
        f'<div class="track"><div class="fill {cls}" style="width:{pct:.0f}%"></div></div></div>'
    )


def _fmt_price(amount: Any, currency: Any) -> str:
    if amount is None:
        return "Consultar"
    prefix = "$" if str(currency or "UYU").upper() == "UYU" else str(currency)
    return f"{prefix} {int(round(float(amount))):,}".replace(",", ".")


def _safe_folder_slug(key: str, neighborhood: str | None) -> str:
    base = f"{neighborhood or 'mvd'}_{key}"
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_")[:60]


class AIReviewsStore:
    """Persiste evaluaciones visuales de IA por `source:external_id` en `configs/ai_reviews.json`."""

    def __init__(self, project_root: Path) -> None:
        self.path = Path(project_root) / "configs" / "ai_reviews.json"

    def load_all(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        reviews = raw.get("reviews") if isinstance(raw, dict) else {}
        return dict(reviews) if isinstance(reviews, dict) else {}

    def import_raw_text(self, raw_text: str) -> tuple[int, dict[str, dict[str, Any]]]:
        """Extrae un bloque JSON (o texto plano JSON) desde la respuesta de una IA y lo fusiona."""
        parsed = extract_json_payload(raw_text)
        entries = parsed if isinstance(parsed, list) else (parsed.get("reviews") if isinstance(parsed, dict) else None)
        if isinstance(entries, dict):
            entries = [{"key": k, **v} for k, v in entries.items() if isinstance(v, dict)]
        if not isinstance(entries, list) or not entries:
            raise ValueError("No se encontró una lista JSON válida con evaluaciones (se espera campo 'key' y 'visual_score').")

        current = self.load_all()
        imported = 0
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        for row in entries:
            if not isinstance(row, dict):
                continue
            key = str(row.get("key") or "").strip()
            if not key or ":" not in key:
                continue
            score_raw = row.get("visual_score")
            if score_raw is None:
                continue
            score = round(max(0.0, min(10.0, float(score_raw))), 1)
            rec = str(row.get("recommendation") or "").strip().lower()
            if rec not in {"visitar", "duda", "descartar"}:
                rec = "visitar" if score >= 7.5 else "duda" if score >= 5.5 else "descartar"
            red_flags = row.get("red_flags") or []
            if isinstance(red_flags, str):
                red_flags = [red_flags] if red_flags.strip() else []
            current[key] = {
                "visual_score": score,
                "kitchen_bath": _opt_score(row.get("kitchen_bath")),
                "natural_light": _opt_score(row.get("natural_light")),
                "condition_visual": _opt_score(row.get("condition_visual")),
                "recommendation": rec,
                "verdict": str(row.get("verdict") or "").strip()[:320],
                "red_flags": [str(x).strip()[:120] for x in red_flags if str(x).strip()][:5],
                "updated_at": now_str,
            }
            imported += 1

        if imported == 0:
            raise ValueError("Ningún ítem tenía 'key' (ej. infocasas:12345) y 'visual_score' válidos.")

        self._save(current)
        return imported, current

    def clear_all(self) -> None:
        self._save({})

    def upsert_reviews(self, updates: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        current = self.load_all()
        for key, review in updates.items():
            if key and isinstance(review, dict):
                current[key] = review
        self._save(current)
        return current

    def _save(self, reviews: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"reviews": reviews}, ensure_ascii=False, indent=2), encoding="utf-8")


def extract_json_payload(raw_text: str) -> Any:
    """Soporta pegar tanto JSON puro como una respuesta entera en Markdown con ```json ... ```."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Pegá la respuesta JSON de la IA antes de importar.")

    # Buscar bloques ```json ... ``` (tomar el último por si la IA puso un ejemplo antes)
    blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
    for block in reversed(blocks):
        try:
            return json.loads(block.strip())
        except json.JSONDecodeError:
            continue

    # Intentar parsear directo o localizar primer '[' ... último ']'
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON inválido en la respuesta pegada: {exc}") from exc
        raise ValueError("No se pudo parsear JSON en el texto pegado. Asegurate de incluir el bloque JSON de la IA.")


def _opt_score(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        return round(max(0.0, min(10.0, float(val))), 1)
    except (TypeError, ValueError):
        return None
