"""Mapa y coordenadas aproximadas de la zona asociada a un número.

Importante: estas coordenadas son **aproximadas** y describen la zona
geográfica asociada al número (país, región o localidad según los metadatos y,
opcionalmente, OpenStreetMap). Nunca representan la ubicación del dispositivo
ni de la persona usuaria.

Funcionamiento:
  1. Siempre hay un punto offline de respaldo: el centroide del país obtenido
     de ``geo_data.COUNTRY_CENTROIDS`` (con un radio de incertidumbre estimado
     a partir de la superficie del país).
  2. Si ``phonenumbers`` aporta una localidad o región concreta, se afina
     offline con el gazetteer de localidades de GeoNames
     (``geo_places.lookup_place``).
  3. Si se activa el modo online (``online=True``), se consulta la API pública
     de Nominatim (OpenStreetMap) con la descripción de la ubicación que da
     ``phonenumbers`` (p. ej. "San Francisco, CA" o "Buenos Aires"). Se elige
     el mejor candidato, se calcula el radio a partir del polígono/área del
     lugar, se respeta el límite de 1 petición por segundo y se cachean los
     resultados. Si la consulta falla o no devuelve resultados, se usa el
     gazetteer offline o el centroide del país.
"""

from __future__ import annotations

import math
import re
import time
from typing import Any

import requests

from .geo_data import COUNTRY_CENTROIDS
from .geo_places import lookup_place

USER_AGENT = "numero-osint/1.0 (herramienta OSINT pasiva; geocodificacion aproximada)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
MIN_INTERVAL_SECONDS = 1.1

_last_request = 0.0
_geo_cache: dict[tuple[str, str, str], dict[str, Any] | None] = {}

MAP_NOTE = (
    "Coordenadas aproximadas de la zona asociada al número (no es la ubicación "
    "del dispositivo ni una posición exacta)."
)


# ---------------------------------------------------------------------------
# Geometría y enlaces de mapa
# ---------------------------------------------------------------------------


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _bbox_from_radius(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """Devuelve (oeste, sur, este, norte) para un radio aproximado en km."""
    radius = max(radius_km, 1.0)
    dlat = radius / 111.32
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    dlon = radius / (111.32 * cos_lat)
    south = _clamp(lat - dlat, -90.0, 90.0)
    north = _clamp(lat + dlat, -90.0, 90.0)
    west = _clamp(lon - dlon, -180.0, 180.0)
    east = _clamp(lon + dlon, -180.0, 180.0)
    return west, south, east, north


def _zoom_for_radius(radius_km: float) -> int:
    if radius_km >= 1000:
        return 4
    if radius_km >= 400:
        return 5
    if radius_km >= 150:
        return 6
    if radius_km >= 60:
        return 8
    if radius_km >= 25:
        return 9
    if radius_km >= 10:
        return 11
    if radius_km >= 4:
        return 12
    return 13


def build_map_links(latitude: float, longitude: float, radius_km: float) -> dict[str, Any]:
    """Genera URLs de OpenStreetMap (normal e incrustable) y Google Maps."""
    west, south, east, north = _bbox_from_radius(latitude, longitude, radius_km)
    zoom = _zoom_for_radius(radius_km)
    lat = round(latitude, 4)
    lon = round(longitude, 4)
    osm_url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map={zoom}/{lat}/{lon}"
    embed_url = (
        "https://www.openstreetmap.org/export/embed.html?"
        f"bbox={west:.4f}%2C{south:.4f}%2C{east:.4f}%2C{north:.4f}"
        f"&layer=mapnik&marker={lat}%2C{lon}"
    )
    google_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
    return {
        "bbox": [round(west, 4), round(south, 4), round(east, 4), round(north, 4)],
        "zoom": zoom,
        "openstreetmap_url": osm_url,
        "embed_url": embed_url,
        "google_maps_url": google_url,
    }


def _radius_from_bbox(bbox: list[Any], lat: float) -> float:
    """Radio aproximado (km) a partir del bounding box de Nominatim."""
    try:
        south, north, west, east = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return 15.0
    half_lat_km = abs(north - south) * 111.32 / 2.0
    half_lon_km = (
        abs(east - west) * 111.32 * max(0.05, math.cos(math.radians(lat))) / 2.0
    )
    radius = math.hypot(half_lat_km, half_lon_km)
    return max(1.0, radius)


def _precision_label(addresstype: str) -> str:
    kind = (addresstype or "").lower()
    if kind == "country":
        return "país"
    if kind in {"state", "region", "province", "county", "state_district", "territory"}:
        return "región"
    if kind in {
        "city",
        "town",
        "village",
        "hamlet",
        "municipality",
        "city_district",
        "suburb",
        "borough",
        "quarter",
        "neighbourhood",
    }:
        return "ciudad / localidad"
    return "aproximada"


def _ring_area_km2(ring: list[Any]) -> float:
    """Área aproximada (km²) de un anillo GeoJSON [lon, lat]."""
    points: list[tuple[float, float]] = []
    for coord in ring or []:
        try:
            points.append((float(coord[0]), float(coord[1])))
        except (TypeError, ValueError, IndexError):
            continue
    if len(points) < 3:
        return 0.0
    mean_lat = sum(lat for _, lat in points) / len(points)
    cos_lat = max(0.05, math.cos(math.radians(mean_lat)))
    projected = [
        (lon * 111.32 * cos_lat, lat * 110.574) for lon, lat in points
    ]
    area = 0.0
    for i, (x1, y1) in enumerate(projected):
        x2, y2 = projected[(i + 1) % len(projected)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _radius_from_geojson(geometry: Any) -> float | None:
    """Radio equivalente (km) a partir del área de un polígono GeoJSON."""
    if not isinstance(geometry, dict):
        return None
    kind = str(geometry.get("type") or "").lower()
    coords = geometry.get("coordinates")
    if kind == "polygon":
        polygons = [coords]
    elif kind == "multipolygon":
        polygons = coords or []
    else:
        return None
    total = 0.0
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            continue
        exterior = _ring_area_km2(polygon[0])
        holes = sum(_ring_area_km2(ring) for ring in polygon[1:])
        if exterior > holes:
            total += exterior - holes
    if total <= 0:
        return None
    return math.sqrt(total / math.pi)


_SETTLEMENT_TYPES = {"city", "town", "village", "hamlet", "municipality"}


def _candidate_score(item: dict[str, Any], index: int) -> tuple[float, int, int]:
    """Puntuación para elegir el mejor resultado de Nominatim.

    Evita que un suburbio homónimo (p. ej. «São Paulo» en Pará) gane a la
    ciudad o municipio correcto, sin descartar estados/regiones cuando la
    consulta realmente los describe.
    """
    kind = str(item.get("addresstype") or item.get("type") or "").lower()
    if kind in _SETTLEMENT_TYPES:
        priority = 5
    elif kind == "borough":
        priority = 4
    elif kind in {"state", "region", "province", "territory"}:
        priority = 3
    elif kind in {"county", "state_district"}:
        priority = 2
    elif kind == "country":
        priority = 0
    else:
        priority = 1
    try:
        importance = float(item.get("importance") or 0.0)
    except (TypeError, ValueError):
        importance = 0.0
    return (priority * 0.15 + importance, priority, -index)


# ---------------------------------------------------------------------------
# Geocodificación online (Nominatim, opcional)
# ---------------------------------------------------------------------------


def geocode_online(
    query: str,
    region_code: str | None = None,
    lang: str = "es",
    timeout: float = 6.0,
) -> dict[str, Any] | None:
    """Geocodifica una descripción de lugar con Nominatim (OpenStreetMap).

    Devuelve ``None`` si no hay resultados o si falla la red. Respeta el límite
    de 1 petición por segundo y cachea por consulta/región/idioma.
    """
    global _last_request
    q = (query or "").strip()
    if not q:
        return None
    country = (region_code or "").lower()
    key = (q.lower(), country, lang)
    if key in _geo_cache:
        return _geo_cache[key]

    elapsed = time.monotonic() - _last_request
    if elapsed < MIN_INTERVAL_SECONDS:
        time.sleep(MIN_INTERVAL_SECONDS - elapsed)

    params: dict[str, Any] = {
        "q": q,
        "format": "jsonv2",
        "limit": 5,
        "addressdetails": 0,
        "accept-language": lang,
        "polygon_geojson": 1,
        "polygon_threshold": 0.01,
    }
    if country:
        params["countrycodes"] = country

    result: dict[str, Any] | None = None
    try:
        _last_request = time.monotonic()
        response = requests.get(
            NOMINATIM_URL,
            params=params,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, list):
                candidates = [
                    item
                    for item in payload
                    if isinstance(item, dict) and "lat" in item and "lon" in item
                ]
                if candidates:
                    top = max(
                        enumerate(candidates),
                        key=lambda pair: _candidate_score(pair[1], pair[0]),
                    )[1]
                    lat = float(top["lat"])
                    lon = float(top["lon"])
                    bbox = top.get("boundingbox") or []
                    radius: float | None = None
                    if len(bbox) == 4:
                        radius = _radius_from_bbox(bbox, lat)
                    area_radius = _radius_from_geojson(top.get("geojson"))
                    if area_radius is not None:
                        radius = (
                            max(1.0, min(area_radius, radius))
                            if radius is not None
                            else max(1.0, area_radius)
                        )
                    if radius is None:
                        radius = 15.0
                    addresstype = str(top.get("addresstype") or top.get("type") or "")
                    result = {
                        "latitude": round(lat, 4),
                        "longitude": round(lon, 4),
                        "radius_km": round(radius, 1),
                        "precision": _precision_label(addresstype),
                        "display_name": str(top.get("display_name") or q),
                    }
    except (requests.RequestException, ValueError, KeyError, TypeError):
        result = None

    _geo_cache[key] = result
    return result


def _online_query(location: str) -> str:
    """Simplifica descripciones compuestas antes de consultar Nominatim.

    ``phonenumbers`` a veces devuelve listas como
    ``"Bangkok/Nonthaburi/Pathum Thani/Samut Prakan"`` o
    ``"Bucharest and Ilfov County"`` que Nominatim no resuelve; para la
    consulta online se usa el primer lugar de la lista.
    """
    q = (location or "").strip()
    head = q.split(",", 1)[0]
    if "/" in head:
        q = re.split(r"\s*/\s*", q, maxsplit=1)[0].strip()
    elif re.search(r"\s+and\s+", head, flags=re.IGNORECASE):
        q = re.split(r"\s+and\s+", q, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    return q or location


# ---------------------------------------------------------------------------
# API principal
# ---------------------------------------------------------------------------


def approx_location(
    analysis: dict[str, Any],
    *,
    online: bool = False,
    lang: str = "es",
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Calcula coordenadas y enlaces de mapa aproximados para un análisis."""
    if not analysis.get("parsed"):
        return {
            "available": False,
            "reason": "El número no se pudo interpretar; no hay coordenadas aproximadas.",
        }

    region = str(analysis.get("region_code") or "").upper()
    if len(region) != 2 or not region.isalpha():
        return {
            "available": False,
            "reason": (
                "Número no geográfico o sin región asociada (toll-free, VoIP, "
                "internacional…): no se puede situar en un mapa."
            ),
        }

    centroid = COUNTRY_CENTROIDS.get(region)
    if centroid is None:
        return {
            "available": False,
            "reason": f"Sin coordenadas de referencia para la región {region}.",
        }

    lat, lon, radius = centroid
    country = str(analysis.get("country") or region)
    location = str(analysis.get("location") or "").strip()
    specific = bool(location) and location.casefold() != country.casefold()

    data: dict[str, Any] = {
        "available": True,
        "label": country,
        "requested_location": location or country,
        "latitude": round(float(lat), 4),
        "longitude": round(float(lon), 4),
        "radius_km": round(float(radius), 1),
        "precision": "país",
        "source": "Centroide de país (offline)",
        "online": False,
        "note": MAP_NOTE,
    }

    # 1) Afinado offline con el gazetteer de localidades (GeoNames).
    gazetteer_note = ""
    if specific:
        place = lookup_place(location, region)
        if place:
            data.update(
                {
                    "label": place.get("label") or location,
                    "latitude": place["latitude"],
                    "longitude": place["longitude"],
                    "radius_km": place["radius_km"],
                    "precision": place["precision"],
                    "source": place["source"],
                }
            )
            gazetteer_note = str(
                place.get("radius_note")
                or " Radio estimado a partir de los datos del gazetteer."
            )
            data["note"] = MAP_NOTE + gazetteer_note
    else:
        data["note"] = (
            MAP_NOTE
            + " El número no aporta una localidad o región más concreta, "
            "por lo que no se puede afinar más."
        )

    # 2) Afinado opcional con OpenStreetMap si la ubicación aporta más detalle
    # que el propio país (p. ej. "San Francisco, CA" o "Buenos Aires").
    if online and specific:
        geo = geocode_online(_online_query(location), region, lang, timeout)
        if geo:
            data.update(
                {
                    "label": geo.get("display_name") or location,
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "radius_km": geo["radius_km"],
                    "precision": geo["precision"],
                    "source": "OpenStreetMap Nominatim",
                    "online": True,
                    "note": MAP_NOTE,
                }
            )
        else:
            if data["source"].startswith("Gazetteer"):
                data["note"] = (
                    MAP_NOTE
                    + gazetteer_note
                    + " No se pudo afinar con OpenStreetMap; se muestra la "
                    "localidad aproximada del gazetteer offline."
                )
            else:
                data["note"] = (
                    MAP_NOTE
                    + " No se pudo afinar la ubicación con OpenStreetMap; se "
                    "muestra el centroide aproximado del país."
                )

    links = build_map_links(data["latitude"], data["longitude"], data["radius_km"])
    data.update(links)
    return data
