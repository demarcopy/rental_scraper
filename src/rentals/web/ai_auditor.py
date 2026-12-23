"""Auditor visual de fotos de alquileres integrado con Gemini Vision (vía API key en env/.venv/.env)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from rentals.web.exporter import AIReviewsStore, extract_json_payload

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

DEFAULT_VISUAL_CRITERIA = (
    "Evaluá exigente para vivir cómodo en Montevideo:\n"
    "1) Cocina y baño: ¿modernos/reciclados o viejos/gastados? (valorá buena mesada, muebles, mampara en ducha).\n"
    "2) Luminosidad real: ¿entra luz natural de verdad por ventanas amplias o se ve interior/oscuro/pozo de aire?\n"
    "3) Estado general y amplitud: pintura, pisos, aberturas, distribución real (espacio cómodo para cama y escritorio).\n"
    "4) Red flags visuales: humedad, cables a la vista, baño/cocina de época sin reciclar, fotos engañosas o solo renders."
)


def load_gemini_config(project_root: Path) -> dict[str, Any]:
    """Resuelve `GEMINI_API_KEY` y `GEMINI_MODEL` desde entorno activo (.venv/shell) o `.env` local."""
    root = Path(project_root)

    # 1. Prioridad: variables de entorno del proceso / .venv activado
    env_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    env_model = (os.environ.get("GEMINI_MODEL") or "").strip()
    key_source: str | None = "env" if env_key else None

    # 2. Fallback: .env en raíz del proyecto o .venv/.env
    file_vars: dict[str, str] = {}
    for candidate in (root / ".env", root / ".venv" / ".env"):
        if candidate.is_file():
            parsed = _parse_dotenv(candidate)
            for k, v in parsed.items():
                file_vars.setdefault(k, v)
            if not env_key and (parsed.get("GEMINI_API_KEY") or parsed.get("GOOGLE_API_KEY")):
                env_key = (parsed.get("GEMINI_API_KEY") or parsed.get("GOOGLE_API_KEY") or "").strip()
                key_source = str(candidate.relative_to(root).as_posix())

    model = env_model or file_vars.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    return {
        "api_key": env_key,
        "configured": bool(env_key),
        "provider": "gemini",
        "model": model,
        "key_source": key_source,
    }


def get_ai_status(project_root: Path) -> dict[str, Any]:
    """Devuelve estado seguro para la UI (nunca expone el valor de la API key)."""
    cfg = load_gemini_config(project_root)
    reviews = AIReviewsStore(project_root).load_all()
    return {
        "configured": cfg["configured"],
        "provider": cfg["provider"],
        "model": cfg["model"],
        "key_source": cfg["key_source"],
        "reviews_total": len(reviews),
        "default_criteria": DEFAULT_VISUAL_CRITERIA,
    }


async def audit_listings_with_gemini(
    items: list[dict[str, Any]],
    *,
    project_root: Path,
    api_key: str | None = None,
    model: str | None = None,
    custom_criteria: str = "",
    max_photos_per_listing: int = 5,
    skip_existing: bool = True,
    concurrency: int = 3,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Descarga fotos y evalúa cada propiedad con Gemini Vision guardando los resultados en `configs/ai_reviews.json`."""
    cfg = load_gemini_config(project_root)
    resolved_key = (api_key or cfg["api_key"] or "").strip()
    resolved_model = (model or cfg["model"] or DEFAULT_GEMINI_MODEL).strip()
    if not resolved_key:
        raise ValueError(
            "Falta configurar GEMINI_API_KEY. Agregala en tu archivo .env (en la raíz del proyecto) "
            "o en .venv\\Scripts\\Activate.ps1 como $env:GEMINI_API_KEY=\"tu-key\" y reiniciá el servidor."
        )

    store = AIReviewsStore(project_root)
    existing = store.load_all()

    to_audit: list[dict[str, Any]] = []
    skipped = 0
    for item in items:
        key = f"{item.get('source')}:{item.get('external_id')}"
        if skip_existing and key in existing and existing[key].get("visual_score") is not None:
            skipped += 1
            continue
        to_audit.append(item)

    if not to_audit:
        return {
            "ok": True,
            "model": resolved_model,
            "audited": 0,
            "skipped": skipped,
            "errors": 0,
            "error_details": [],
            "total_reviews": len(existing),
        }

    criteria = (custom_criteria or "").strip() or DEFAULT_VISUAL_CRITERIA
    sem = asyncio.Semaphore(max(1, min(concurrency, 5)))
    audited_reviews: dict[str, dict[str, Any]] = {}
    error_details: list[dict[str, str]] = []

    client_kwargs: dict[str, Any] = {
        "headers": {"User-Agent": USER_AGENT},
        "follow_redirects": True,
        "timeout": 45.0,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:

        async def _audit_one(item: dict[str, Any]) -> None:
            key = f"{item.get('source')}:{item.get('external_id')}"
            async with sem:
                try:
                    photos = await _fetch_images_as_parts(
                        client,
                        item,
                        max_photos=max(1, min(max_photos_per_listing, 6)),
                    )
                    if not photos:
                        error_details.append({"key": key, "error": "No se pudieron descargar fotos válidas."})
                        return

                    prompt = _build_single_listing_prompt(item, criteria=criteria, photo_count=len(photos))
                    review = await _call_gemini_vision(
                        client,
                        api_key=resolved_key,
                        model=resolved_model,
                        prompt=prompt,
                        image_parts=photos,
                    )
                    review["model"] = resolved_model
                    review["photos_analyzed"] = len(photos)
                    review["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                    audited_reviews[key] = review
                except Exception as exc:  # noqa: BLE001
                    error_details.append({"key": key, "error": str(exc)[:220]})

        await asyncio.gather(*(_audit_one(it) for it in to_audit))

    merged = store.upsert_reviews(audited_reviews)
    return {
        "ok": True,
        "model": resolved_model,
        "audited": len(audited_reviews),
        "skipped": skipped,
        "errors": len(error_details),
        "error_details": error_details[:10],
        "total_reviews": len(merged),
    }


async def _fetch_images_as_parts(
    client: httpx.AsyncClient,
    item: dict[str, Any],
    *,
    max_photos: int = 5,
) -> list[dict[str, Any]]:
    urls = list(item.get("images") or [])
    if not urls and item.get("image_url"):
        urls = [item["image_url"]]
    urls = [str(u).strip() for u in urls if str(u).strip()][:max_photos]
    if not urls:
        return []

    parts: list[dict[str, Any]] = []
    for url in urls:
        try:
            resp = await client.get(url, headers={"Accept": "image/*,*/*;q=0.8"})
            if resp.status_code != 200 or len(resp.content) < 800:
                continue
            # Evitar payloads gigantes (> 3.5 MB por foto)
            if len(resp.content) > 3_500_000:
                continue
            ctype = (resp.headers.get("content-type") or "image/jpeg").split(";")[0].strip().lower()
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            parts.append(
                {
                    "inline_data": {
                        "mime_type": ctype,
                        "data": base64.b64encode(resp.content).decode("ascii"),
                    }
                }
            )
        except Exception:  # noqa: BLE001
            continue
    return parts


def _build_single_listing_prompt(item: dict[str, Any], *, criteria: str, photo_count: int) -> str:
    ev = item.get("evaluation") or {}
    price = f"{item.get('currency') or 'UYU'} {item.get('price_amount')}" if item.get("price_amount") is not None else "Consultar"
    gc = (
        f"{item.get('common_expenses_currency') or 'UYU'} {item.get('common_expenses_amount')}"
        if item.get("common_expenses_amount")
        else "Sin dato"
    )
    guarantees = ", ".join(ev.get("guarantees") or []) or "Sin dato"
    desc = (item.get("description") or "")[:650]

    return (
        "Actuá como un asesor inmobiliario muy exigente evaluando este departamento en alquiler en Montevideo, Uruguay, "
        f"a partir de las {photo_count} fotos reales adjuntas y sus datos.\n\n"
        f"CRITERIOS DEL USUARIO:\n{criteria}\n\n"
        "DATOS DEL AVISO:\n"
        f"- Barrio: {item.get('neighborhood') or 'Montevideo'}\n"
        f"- Título: {item.get('title') or ''}\n"
        f"- Precio: {price} | Gastos comunes: {gc} | Total mensual UYU: {ev.get('total_monthly_uyu')}\n"
        f"- Superficie: {item.get('area_m2')} m² | Estado declarado: {item.get('condition') or 's/d'} | "
        f"Disposición: {item.get('disposition') or 's/d'} | Piso: {item.get('floor') or 's/d'} | Año: {item.get('construction_year') or 's/d'}\n"
        f"- Garantías: {guarantees}\n"
        f"- Descripción: {desc}\n\n"
        "Devolvé ÚNICAMENTE un objeto JSON válido con exactamente estas claves:\n"
        "{\n"
        '  "visual_score": <número 0.0 a 10.0, puntaje global visual real>,\n'
        '  "kitchen_bath": <número 0.0 a 10.0, calidad real de cocina y baño en fotos>,\n'
        '  "natural_light": <número 0.0 a 10.0, luminosidad real percibida en fotos>,\n'
        '  "condition_visual": <número 0.0 a 10.0, estado/terminaciones/amplitud reales>,\n'
        '  "recommendation": <"visitar" | "duda" | "descartar">,\n'
        '  "verdict": <resumen honesto en español rioplatense de máximo 220 caracteres>,\n'
        '  "red_flags": [<lista de 0 a 3 alertas visuales concretas si hay, o []>]\n'
        "}\n"
        "Sé estricto: si las fotos muestran un baño/cocina viejos, humedad, muy poca luz o solo renders sin fotos reales, bajá el puntaje y mencionalo."
    )


async def _call_gemini_vision(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model: str,
    prompt: str,
    image_parts: list[dict[str, Any]],
) -> dict[str, Any]:
    endpoint = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}, *image_parts],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    resp = await client.post(
        endpoint,
        params={"key": api_key},
        json=payload,
        headers={"Content-Type": "application/json"},
    )
    if resp.status_code != 200:
        detail = ""
        try:
            err_json = resp.json()
            detail = str((err_json.get("error") or {}).get("message") or "")
        except Exception:  # noqa: BLE001
            detail = resp.text[:200]
        raise RuntimeError(f"Gemini HTTP {resp.status_code}: {detail or 'Error en API'}")

    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini no devolvió candidatos de respuesta.")

    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
    parsed = extract_json_payload(text)
    if not isinstance(parsed, dict):
        raise RuntimeError("La respuesta de Gemini no es un objeto JSON válido.")

    score = _clamp_score(parsed.get("visual_score"), default=5.0)
    rec = str(parsed.get("recommendation") or "").strip().lower()
    if rec not in {"visitar", "duda", "descartar"}:
        rec = "visitar" if score >= 7.5 else "duda" if score >= 5.5 else "descartar"

    raw_flags = parsed.get("red_flags") or []
    if isinstance(raw_flags, str):
        raw_flags = [raw_flags] if raw_flags.strip() else []

    return {
        "visual_score": score,
        "kitchen_bath": _opt_score(parsed.get("kitchen_bath")),
        "natural_light": _opt_score(parsed.get("natural_light")),
        "condition_visual": _opt_score(parsed.get("condition_visual")),
        "recommendation": rec,
        "verdict": str(parsed.get("verdict") or "").strip()[:300],
        "red_flags": [str(f).strip()[:120] for f in raw_flags if str(f).strip()][:4],
    }


def _parse_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        if key:
            out[key] = val
    return out


def _clamp_score(val: Any, *, default: float) -> float:
    try:
        return round(max(0.0, min(10.0, float(val))), 1)
    except (TypeError, ValueError):
        return default


def _opt_score(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        return round(max(0.0, min(10.0, float(val))), 1)
    except (TypeError, ValueError):
        return None
