"""Gazetteer offline de localidades y regiones para afinar el mapa.

Los datos se guardan comprimidos en ``geo_places.json.gz`` y proceden de:

- GeoNames ``cities15000`` (CC BY 4.0, https://www.geonames.org/): lista de
  localidades ``[lat, lon, población, código admin1]`` e índice de nombres
  normalizados (incluye alternativos en alfabeto latino).
- Natural Earth ``admin_1_states_provinces`` (dominio público,
  https://www.naturalearthdata.com/): regiones de primer nivel
  ``[lat, lon, radio_km]`` calculadas a partir de su área, con nombres en
  varios idiomas.

El radio de las localidades se estima a partir de su población y el de las
regiones a partir de su área: son aproximaciones orientativas, nunca medidas
exactas. Si la ubicación no está en el gazetteer se devuelve ``None`` y se
mantiene el centroide del país.
"""

from __future__ import annotations

import gzip
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

_DATA_FILE = Path(__file__).with_name("geo_places.json.gz")
_COUNTRIES: dict[str, Any] | None = None
_ADMIN1: dict[str, Any] | None = None

# Si una localidad comparte nombre con una región y su población es pequeña,
# lo más probable es que el número describa la región (p. ej. «Oregon»).
_CITY_OVERRIDES_REGION_POPULATION = 200_000

_REGION_SUFFIXES = (" state", " province", " region", " department", " county")
_REGION_PREFIXES = (
    "state of ",
    "estado de ",
    "community of ",
    "comunidad de ",
    "region of ",
    "region de ",
    "province of ",
    "province de ",
    "provincia de ",
    "provincia ",
    "department of ",
    "departamento de ",
)


def normalize_place(text: str) -> str:
    """Normaliza un nombre de lugar: minúsculas, sin acentos ni signos."""
    value = unicodedata.normalize("NFKD", text or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-zA-Z0-9]+", " ", value).lower()
    return " ".join(value.split())


def _load_data() -> None:
    global _COUNTRIES, _ADMIN1
    if _COUNTRIES is not None and _ADMIN1 is not None:
        return
    countries: dict[str, Any] = {}
    admin1: dict[str, Any] = {}
    try:
        with gzip.open(_DATA_FILE, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
        if isinstance(payload, dict):
            if isinstance(payload.get("countries"), dict):
                countries = payload["countries"]
            if isinstance(payload.get("admin1"), dict):
                admin1 = payload["admin1"]
    except (OSError, ValueError, TypeError):
        pass
    _COUNTRIES = countries
    _ADMIN1 = admin1


def _radius_from_population(population: int) -> float:
    """Radio orientativo (km) a partir de la población de la localidad."""
    pop = max(int(population or 0), 1)
    radius = 4.0 + 8.0 * (pop / 1_000_000) ** 0.3
    return round(min(40.0, max(4.0, radius)), 1)


def _as_indices(value: Any) -> list[int]:
    if isinstance(value, int):
        return [value]
    if isinstance(value, list):
        return [idx for idx in value if isinstance(idx, int)]
    return []


def _first_resolved(
    names: dict[str, Any], variants: list[str]
) -> list[int]:
    for variant in variants:
        if variant and variant in names:
            indices = _as_indices(names[variant])
            if indices:
                return indices
    return []


def _build_variants(location: str) -> tuple[list[str], list[str]]:
    """Devuelve variantes normales y variantes sin sufijos de región."""
    parts = [part.strip() for part in location.split(",") if part.strip()]
    if not parts:
        return [], []
    primary = parts[0]
    raw_variants: list[str] = [primary]
    for piece in re.split(r"\s*/\s*", primary):
        if piece.strip():
            raw_variants.append(piece)
    if re.search(r"\s+and\s+", primary, flags=re.IGNORECASE):
        raw_variants.append(re.split(r"\s+and\s+", primary, maxsplit=1, flags=re.IGNORECASE)[0])

    normal_variants: list[str] = []
    for value in raw_variants:
        normalized = normalize_place(value)
        if normalized and normalized not in normal_variants:
            normal_variants.append(normalized)

    region_variants = list(normal_variants)
    for value in normal_variants:
        for suffix in _REGION_SUFFIXES:
            if value.endswith(suffix) and len(value) > len(suffix) + 2:
                stripped = value[: -len(suffix)].strip()
                if stripped and stripped not in region_variants:
                    region_variants.append(stripped)
        for prefix in _REGION_PREFIXES:
            if value.startswith(prefix) and len(value) > len(prefix) + 2:
                stripped = value[len(prefix) :].strip()
                if stripped and stripped not in region_variants:
                    region_variants.append(stripped)
    return normal_variants, region_variants


def _pick_city(
    country: dict[str, Any],
    variants: list[str],
    suffix_parts: list[str],
) -> tuple[float, float, int, str] | None:
    """Devuelve (lat, lon, población, admin1) de la mejor localidad."""
    places = country.get("p") or []
    names = country.get("n") or {}
    if not places or not names:
        return None
    indices = _first_resolved(names, variants)
    indices = [idx for idx in indices if 0 <= idx < len(places)]
    if not indices:
        return None

    suffix_tokens: set[str] = set()
    for part in suffix_parts:
        normalized = normalize_place(part)
        if not normalized:
            continue
        suffix_tokens.add(normalized)
        suffix_tokens.add(normalized.replace(" ", ""))
        suffix_tokens.add(part.strip().lower())

    def rank(idx: int) -> tuple[int, int]:
        entry = places[idx]
        admin1 = str(entry[3] if len(entry) > 3 and entry[3] is not None else "").lower()
        admin_match = 0
        if admin1 and (
            admin1 in suffix_tokens or normalize_place(admin1) in suffix_tokens
        ):
            admin_match = 1
        try:
            population = int(entry[2] or 0)
        except (TypeError, ValueError):
            population = 0
        return admin_match, population

    best = max(indices, key=rank)
    entry = places[best]
    try:
        lat = float(entry[0])
        lon = float(entry[1])
        population = int(entry[2] or 0)
    except (TypeError, ValueError, IndexError):
        return None
    admin1 = str(entry[3] if len(entry) > 3 and entry[3] is not None else "")
    return lat, lon, population, admin1


def lookup_place(location: str, region_code: str | None) -> dict[str, Any] | None:
    """Busca una localidad o región en el gazetteer offline dentro de un país.

    ``location`` es la descripción de ``phonenumbers`` (p. ej. ``"San
    Francisco, CA"``, ``"Oregon"`` o ``"Ciudad de México, CDMX"``). Si hay
    varias ciudades con el mismo nombre se prefieren las que coinciden con el
    sufijo administrativo (``CA``, ``NY``…) y, si no, la de mayor población.
    Si el nombre coincide con una región y la ciudad homónima es pequeña, se
    usa la región (p. ej. «Oregon»).
    """
    region = str(region_code or "").upper()
    if len(region) != 2 or not location:
        return None
    _load_data()
    assert _COUNTRIES is not None and _ADMIN1 is not None
    country = _COUNTRIES.get(region)
    admin_country = _ADMIN1.get(region)
    if not country and not admin_country:
        return None

    parts = [part.strip() for part in location.split(",") if part.strip()]
    if not parts:
        return None
    suffix_parts = parts[1:]
    normal_variants, region_variants = _build_variants(location)
    if not normal_variants:
        return None

    city = _pick_city(country, normal_variants, suffix_parts) if country else None

    admin_entry: tuple[float, float, float] | None = None
    admin_indices: list[int] = []
    if admin_country:
        admin_places = admin_country.get("r") or []
        admin_names = admin_country.get("n") or {}
        admin_indices = _first_resolved(admin_names, region_variants)
        admin_indices = [idx for idx in admin_indices if 0 <= idx < len(admin_places)]
        if admin_indices:
            entry = admin_places[admin_indices[0]]
            try:
                admin_entry = (float(entry[0]), float(entry[1]), float(entry[2]))
            except (TypeError, ValueError, IndexError):
                admin_entry = None

    explicit_region = any(
        " and " not in variant and variant.endswith(_REGION_SUFFIXES)
        for variant in normal_variants
    )

    if admin_entry is not None:
        population = city[2] if city is not None else 0
        if (
            city is None
            or explicit_region
            or population < _CITY_OVERRIDES_REGION_POPULATION
        ):
            lat, lon, radius = admin_entry
            return {
                "latitude": round(lat, 4),
                "longitude": round(lon, 4),
                "radius_km": round(radius, 1),
                "label": location,
                "precision": "región",
                "source": "Gazetteer offline (Natural Earth)",
                "radius_note": " Radio estimado a partir del área de la región.",
            }

    if city is not None:
        lat, lon, population, _admin1 = city
        return {
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "radius_km": _radius_from_population(population),
            "label": location,
            "precision": "ciudad / localidad",
            "source": "Gazetteer offline (GeoNames)",
            "radius_note": " Radio estimado a partir de la población de la localidad.",
        }
    return None
