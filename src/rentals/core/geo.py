"""Gestión y evaluación de zonas geográficas a evitar (puntos con radio y polígonos GeoJSON)."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AVOID_CSV_REL = Path("configs") / "geo" / "zonas_evitar.csv"
AVOID_GEOJSON_REL = Path("configs") / "geo" / "zonas_evitar.geojson"
POI_CSV_REL = Path("configs") / "geo" / "puntos_interes.csv"


@dataclass(slots=True)
class AvoidCircle:
    """Zona circular a evitar definida por punto central y radio en metros."""

    nombre: str
    latitud: float
    longitud: float
    radio_m: float = 400.0
    peso: float = 10.0
    motivo: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "circle",
            "nombre": self.nombre,
            "latitud": self.latitud,
            "longitud": self.longitud,
            "radio_m": self.radio_m,
            "peso": self.peso,
            "motivo": self.motivo,
        }


@dataclass(slots=True)
class AvoidPolygon:
    """Zona poligonal a evitar (GeoJSON Polygon/MultiPolygon)."""

    nombre: str
    rings: list[list[tuple[float, float]]]  # [(lat, lon), ...]; ring[0] exterior, ring[1:] agujeros
    peso: float = 10.0
    motivo: str = ""

    def to_dict(self) -> dict[str, Any]:
        # Para Leaflet devolvemos [[lat, lon], ...] en el anillo exterior
        return {
            "kind": "polygon",
            "nombre": self.nombre,
            "coordinates_latlon": [[lat, lon] for lat, lon in (self.rings[0] if self.rings else [])],
            "peso": self.peso,
            "motivo": self.motivo,
        }


@dataclass(slots=True)
class AvoidZoneHit:
    """Coincidencia de un inmueble con una zona a evitar."""

    nombre: str
    kind: str  # "circle" | "polygon"
    penalty: float  # 0..10
    distance_m: float | None = None
    motivo: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "nombre": self.nombre,
            "kind": self.kind,
            "penalty": round(self.penalty, 2),
            "distance_m": round(self.distance_m) if self.distance_m is not None else None,
            "motivo": self.motivo,
        }


class AvoidZonesStore:
    """Carga, guarda y evalúa zonas a evitar desde `configs/geo/`."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = Path(project_root)
        self.csv_path = self.project_root / AVOID_CSV_REL
        self.geojson_path = self.project_root / AVOID_GEOJSON_REL

    def load_all(self) -> tuple[list[AvoidCircle], list[AvoidPolygon]]:
        return self._load_circles(), self._load_polygons()

    def list_payload(self) -> dict[str, Any]:
        circles, polygons = self.load_all()
        return {
            "csv_path": str(self.csv_path),
            "geojson_path": str(self.geojson_path),
            "circles": [c.to_dict() for c in circles],
            "polygons": [p.to_dict() for p in polygons],
            "total": len(circles) + len(polygons),
        }

    def add_circle(self, circle: AvoidCircle) -> None:
        nombre = circle.nombre.strip()
        if not nombre:
            raise ValueError("El nombre de la zona no puede estar vacío.")
        if not (-90.0 <= circle.latitud <= 90.0 and -180.0 <= circle.longitud <= 180.0):
            raise ValueError("Coordenadas fuera de rango.")
        if circle.radio_m <= 0:
            raise ValueError("El radio debe ser mayor a 0 metros.")

        circles = [c for c in self._load_circles() if c.nombre.lower() != nombre.lower()]
        circles.append(
            AvoidCircle(
                nombre=nombre,
                latitud=round(float(circle.latitud), 6),
                longitud=round(float(circle.longitud), 6),
                radio_m=round(float(circle.radio_m), 1),
                peso=max(1.0, min(10.0, float(circle.peso))),
                motivo=circle.motivo.strip(),
            )
        )
        self._save_circles(circles)

    def add_polygon(
        self,
        *,
        nombre: str,
        points_latlon: list[tuple[float, float]],
        peso: float = 10.0,
        motivo: str = "",
    ) -> None:
        clean_name = nombre.strip()
        if not clean_name:
            raise ValueError("El nombre del polígono no puede estar vacío.")
        if len(points_latlon) < 3:
            raise ValueError("Un polígono requiere al menos 3 puntos.")

        # GeoJSON usa orden [longitud, latitud] y anillo cerrado (último == primero).
        ring_lonlat = [[round(float(lon), 6), round(float(lat), 6)] for lat, lon in points_latlon]
        if ring_lonlat[0] != ring_lonlat[-1]:
            ring_lonlat.append(ring_lonlat[0])

        features = self._load_raw_geojson_features()
        features = [
            f
            for f in features
            if str((f.get("properties") or {}).get("nombre") or (f.get("properties") or {}).get("name") or "").strip().lower()
            != clean_name.lower()
        ]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "nombre": clean_name,
                    "peso": max(1.0, min(10.0, float(peso))),
                    "motivo": motivo.strip(),
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [ring_lonlat],
                },
            }
        )
        self._save_geojson_features(features)

    def delete_zone(self, *, kind: str, nombre: str) -> bool:
        target = nombre.strip().lower()
        if kind == "circle":
            circles = self._load_circles()
            kept = [c for c in circles if c.nombre.lower() != target]
            if len(kept) == len(circles):
                return False
            self._save_circles(kept)
            return True

        if kind == "polygon":
            features = self._load_raw_geojson_features()
            kept = [
                f
                for f in features
                if str((f.get("properties") or {}).get("nombre") or (f.get("properties") or {}).get("name") or "").strip().lower()
                != target
            ]
            if len(kept) == len(features):
                return False
            self._save_geojson_features(kept)
            return True

        raise ValueError(f"Tipo de zona desconocido: {kind}")

    def evaluate_point(
        self,
        latitude: float | None,
        longitude: float | None,
        *,
        circles: list[AvoidCircle] | None = None,
        polygons: list[AvoidPolygon] | None = None,
    ) -> list[AvoidZoneHit]:
        """Devuelve todas las zonas a evitar que afectan a una coordenada dada."""
        if latitude is None or longitude is None:
            return []
        lat = float(latitude)
        lon = float(longitude)

        if circles is None or polygons is None:
            loaded_c, loaded_p = self.load_all()
            circles = loaded_c if circles is None else circles
            polygons = loaded_p if polygons is None else polygons

        hits: list[AvoidZoneHit] = []
        for c in circles:
            dist = haversine_meters(lat, lon, c.latitud, c.longitud)
            if dist <= c.radio_m:
                # Penalización más fuerte en el centro, suave en el borde (mínimo 50% del peso dentro del radio).
                factor = 0.5 + 0.5 * max(0.0, 1.0 - dist / max(c.radio_m, 1.0))
                hits.append(
                    AvoidZoneHit(
                        nombre=c.nombre,
                        kind="circle",
                        penalty=min(10.0, c.peso * factor),
                        distance_m=dist,
                        motivo=c.motivo,
                    )
                )

        for p in polygons:
            if point_in_polygon(lat, lon, p.rings):
                hits.append(
                    AvoidZoneHit(
                        nombre=p.nombre,
                        kind="polygon",
                        penalty=min(10.0, p.peso),
                        distance_m=0.0,
                        motivo=p.motivo,
                    )
                )

        hits.sort(key=lambda h: h.penalty, reverse=True)
        return hits

    def _load_circles(self) -> list[AvoidCircle]:
        if not self.csv_path.exists():
            return []
        out: list[AvoidCircle] = []
        with self.csv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                nombre = str(row.get("nombre") or "").strip()
                if not nombre:
                    continue
                try:
                    lat = float(row["latitud"])
                    lon = float(row["longitud"])
                except (KeyError, TypeError, ValueError):
                    continue
                if row.get("radio_m") not in (None, ""):
                    radio_m = float(row["radio_m"])
                elif row.get("radio_km") not in (None, ""):
                    radio_m = float(row["radio_km"]) * 1000.0
                else:
                    radio_m = 400.0
                peso = _float_or(row.get("peso"), 10.0)
                motivo = str(row.get("motivo") or "").strip()
                out.append(AvoidCircle(nombre=nombre, latitud=lat, longitud=lon, radio_m=radio_m, peso=peso, motivo=motivo))
        return out

    def _save_circles(self, circles: list[AvoidCircle]) -> None:
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        with self.csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["nombre", "latitud", "longitud", "radio_m", "peso", "motivo"])
            writer.writeheader()
            for c in circles:
                writer.writerow(
                    {
                        "nombre": c.nombre,
                        "latitud": c.latitud,
                        "longitud": c.longitud,
                        "radio_m": c.radio_m,
                        "peso": c.peso,
                        "motivo": c.motivo,
                    }
                )

    def _load_raw_geojson_features(self) -> list[dict[str, Any]]:
        if not self.geojson_path.exists():
            return []
        try:
            data = json.loads(self.geojson_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        features = data.get("features") if isinstance(data, dict) else []
        return [f for f in features if isinstance(f, dict)]

    def _save_geojson_features(self, features: list[dict[str, Any]]) -> None:
        self.geojson_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"type": "FeatureCollection", "features": features}
        self.geojson_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_polygons(self) -> list[AvoidPolygon]:
        polygons: list[AvoidPolygon] = []
        for feature in self._load_raw_geojson_features():
            props = feature.get("properties") or {}
            geom = feature.get("geometry") or {}
            nombre = str(props.get("nombre") or props.get("name") or "Zona a evitar").strip()
            peso = _float_or(props.get("peso"), 10.0)
            motivo = str(props.get("motivo") or "").strip()
            gtype = geom.get("type")
            coords = geom.get("coordinates")
            if gtype == "Polygon" and isinstance(coords, list):
                rings = _convert_polygon_coords(coords)
                if rings:
                    polygons.append(AvoidPolygon(nombre=nombre, rings=rings, peso=peso, motivo=motivo))
            elif gtype == "MultiPolygon" and isinstance(coords, list):
                for poly_coords in coords:
                    if isinstance(poly_coords, list):
                        rings = _convert_polygon_coords(poly_coords)
                        if rings:
                            polygons.append(AvoidPolygon(nombre=nombre, rings=rings, peso=peso, motivo=motivo))
        return polygons


@dataclass(slots=True)
class PointOfInterest:
    """Punto de referencia deseado (trabajo, estudio, rambla, transporte)."""

    nombre: str
    latitud: float
    longitud: float
    categoria: str = "Otro"
    notas: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "nombre": self.nombre,
            "latitud": self.latitud,
            "longitud": self.longitud,
            "categoria": self.categoria,
            "notas": self.notas,
        }


class PointsOfInterestStore:
    """Carga, guarda y calcula distancias a puntos de interés desde `configs/geo/puntos_interes.csv`."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = Path(project_root)
        self.csv_path = self.project_root / POI_CSV_REL

    def load_all(self) -> list[PointOfInterest]:
        if not self.csv_path.exists():
            return []
        out: list[PointOfInterest] = []
        with self.csv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                nombre = str(row.get("nombre") or "").strip()
                if not nombre:
                    continue
                try:
                    lat = float(row["latitud"])
                    lon = float(row["longitud"])
                except (KeyError, TypeError, ValueError):
                    continue
                categoria = str(row.get("categoria") or "Otro").strip() or "Otro"
                notas = str(row.get("notas") or "").strip()
                out.append(PointOfInterest(nombre=nombre, latitud=lat, longitud=lon, categoria=categoria, notas=notas))
        return out

    def list_payload(self) -> dict[str, Any]:
        pois = self.load_all()
        return {
            "csv_path": str(self.csv_path),
            "points": [p.to_dict() for p in pois],
            "total": len(pois),
        }

    def add_point(self, poi: PointOfInterest) -> None:
        nombre = poi.nombre.strip()
        if not nombre:
            raise ValueError("El nombre del punto clave no puede estar vacío.")
        if not (-90.0 <= poi.latitud <= 90.0 and -180.0 <= poi.longitud <= 180.0):
            raise ValueError("Coordenadas fuera de rango.")

        pois = [p for p in self.load_all() if p.nombre.lower() != nombre.lower()]
        pois.append(
            PointOfInterest(
                nombre=nombre,
                latitud=round(float(poi.latitud), 6),
                longitud=round(float(poi.longitud), 6),
                categoria=(poi.categoria or "Otro").strip() or "Otro",
                notas=poi.notas.strip(),
            )
        )
        self._save_all(pois)

    def delete_point(self, nombre: str) -> bool:
        target = nombre.strip().lower()
        pois = self.load_all()
        kept = [p for p in pois if p.nombre.lower() != target]
        if len(kept) == len(pois):
            return False
        self._save_all(kept)
        return True

    def compute_distances(
        self,
        latitude: float | None,
        longitude: float | None,
        *,
        pois: list[PointOfInterest] | None = None,
    ) -> list[dict[str, Any]]:
        """Calcula distancia en metros y tiempo estimado caminando a cada punto clave."""
        if latitude is None or longitude is None:
            return []
        points = self.load_all() if pois is None else pois
        if not points:
            return []

        lat = float(latitude)
        lon = float(longitude)
        results: list[dict[str, Any]] = []
        for p in points:
            dist = haversine_meters(lat, lon, p.latitud, p.longitud)
            # Factor urbano 1.25 sobre distancia lineal a ~4.7 km/h (78 m/min)
            walk_min = max(1, int(round((dist * 1.25) / 78.0)))
            results.append(
                {
                    "nombre": p.nombre,
                    "categoria": p.categoria,
                    "distance_m": int(round(dist)),
                    "distance_km": round(dist / 1000.0, 2),
                    "walk_min": walk_min,
                }
            )
        results.sort(key=lambda r: r["distance_m"])
        return results

    def _save_all(self, pois: list[PointOfInterest]) -> None:
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        with self.csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["nombre", "latitud", "longitud", "categoria", "notas"])
            writer.writeheader()
            for p in pois:
                writer.writerow(
                    {
                        "nombre": p.nombre,
                        "latitud": p.latitud,
                        "longitud": p.longitud,
                        "categoria": p.categoria,
                        "notas": p.notas,
                    }
                )


def _convert_polygon_coords(coords: list[Any]) -> list[list[tuple[float, float]]]:
    rings: list[list[tuple[float, float]]] = []
    for ring in coords:
        if not isinstance(ring, list):
            continue
        pts: list[tuple[float, float]] = []
        for pt in ring:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                lon, lat = float(pt[0]), float(pt[1])
                pts.append((lat, lon))
        if len(pts) >= 3:
            rings.append(pts)
    return rings


def point_in_polygon(lat: float, lon: float, rings: list[list[tuple[float, float]]]) -> bool:
    """Evalúa pertenencia en polígono (con soporte para agujeros interiores)."""
    if not rings:
        return False
    if not _point_in_ring(lat, lon, rings[0]):
        return False
    return not any(_point_in_ring(lat, lon, hole) for hole in rings[1:])


def _point_in_ring(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i, (lat_i, lon_i) in enumerate(ring):
        lat_j, lon_j = ring[j]
        if (lon_i > lon) != (lon_j > lon):
            intersect_lat = (lat_j - lat_i) * (lon - lon_i) / (lon_j - lon_i) + lat_i
            if lat < intersect_lat:
                inside = not inside
        j = i
    return inside


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(min(1.0, h)))


def _float_or(value: Any, default: float) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
