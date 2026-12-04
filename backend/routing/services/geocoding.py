from __future__ import annotations

import hashlib
import logging
import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)

ARCGIS_URL = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
OPEN_METEO_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_URL = "https://photon.komoot.io/api/"
USER_AGENT = "WeatherAwareTruckRouting/1.0"


class GeocodingError(Exception):
    pass


def _format_nominatim_label(item: dict) -> str:
    addr = item.get("address") or {}
    city = (
        addr.get("city")
        or addr.get("town")
        or addr.get("village")
        or addr.get("hamlet")
        or addr.get("county")
    )
    state = addr.get("state") or addr.get("region")
    country = addr.get("country_code", "").upper()
    road = addr.get("road")
    house = addr.get("house_number")

    parts: list[str] = []
    if road:
        parts.append(f"{house} {road}".strip() if house else road)
    if city and city not in parts:
        parts.append(city)
    if state:
        parts.append(state)
    if country and country != "US":
        parts.append(country)

    if parts:
        return ", ".join(parts)
    display = item.get("display_name", "")
    return ", ".join(p.strip() for p in display.split(",")[:3])


def _format_photon_label(props: dict) -> str:
    parts: list[str] = []
    name = props.get("name")
    street = props.get("street")
    housenumber = props.get("housenumber")
    city = props.get("city") or props.get("town") or props.get("village") or props.get("county")
    state = props.get("state")
    country = props.get("countrycode") or props.get("country")

    if street:
        parts.append(f"{housenumber} {street}".strip() if housenumber else street)
    elif name:
        parts.append(name)
    if city and city not in parts:
        parts.append(city)
    if state and state not in parts:
        parts.append(state)
    if country and country not in ("US", "United States"):
        parts.append(str(country))
    return ", ".join(parts) or "Unknown location"


def _search_arcgis(query: str, limit: int) -> list[dict]:
    resp = requests.get(
        ARCGIS_URL,
        params={
            "SingleLine": query,
            "f": "json",
            "maxLocations": limit,
            "outFields": "Match_addr,LongLabel,ShortLabel",
        },
        headers={"User-Agent": USER_AGENT},
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    results: list[dict] = []
    for cand in data.get("candidates", []):
        loc = cand.get("location") or {}
        if "x" not in loc or "y" not in loc:
            continue
        attrs = cand.get("attributes") or {}
        label = cand.get("address") or attrs.get("Match_addr") or attrs.get("ShortLabel") or query
        full_name = attrs.get("LongLabel") or attrs.get("Match_addr") or label
        results.append(
            {
                "label": str(label),
                "full_name": str(full_name),
                "lat": float(loc["y"]),
                "lon": float(loc["x"]),
            }
        )
    return results


def _search_open_meteo(query: str, limit: int) -> list[dict]:
    city_part = query.split(",")[0].strip()
    if len(city_part) < 2:
        return []
    resp = requests.get(
        OPEN_METEO_GEO_URL,
        params={"name": city_part, "count": limit, "language": "en", "format": "json"},
        headers={"User-Agent": USER_AGENT},
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    results: list[dict] = []
    for item in data.get("results", []):
        parts = [item.get("name"), item.get("admin1"), item.get("country_code")]
        label = ", ".join(str(p) for p in parts if p)
        results.append(
            {
                "label": label,
                "full_name": label,
                "lat": float(item["latitude"]),
                "lon": float(item["longitude"]),
            }
        )
    return results


def _search_nominatim(query: str, limit: int) -> list[dict]:
    resp = requests.get(
        NOMINATIM_URL,
        params={
            "q": query,
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": limit,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=8,
    )
    resp.raise_for_status()
    rows = resp.json()
    results: list[dict] = []
    for row in rows:
        results.append(
            {
                "label": _format_nominatim_label(row),
                "full_name": row.get("display_name", ""),
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
            }
        )
    return results


def _search_photon(query: str, limit: int) -> list[dict]:
    resp = requests.get(
        PHOTON_URL,
        params={"q": query, "limit": limit},
        headers={"User-Agent": USER_AGENT},
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    results: list[dict] = []
    for feat in data.get("features", []):
        coords = feat.get("geometry", {}).get("coordinates")
        props = feat.get("properties", {})
        if not coords or len(coords) < 2:
            continue
        results.append(
            {
                "label": _format_photon_label(props),
                "full_name": _format_photon_label(props),
                "lat": float(coords[1]),
                "lon": float(coords[0]),
            }
        )
    return results


def search_places(query: str, limit: int = 5) -> list[dict]:
    cleaned = query.strip()
    if len(cleaned) < 2:
        return []

    cache_key = "geo:" + hashlib.sha256(f"{cleaned.lower()}:{limit}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    providers = (
        ("ArcGIS", _search_arcgis),
        ("Nominatim", _search_nominatim),
        ("Photon", _search_photon),
        ("Open-Meteo", _search_open_meteo),
    )

    results: list[dict] = []
    any_succeeded = False
    for name, fn in providers:
        try:
            results = fn(cleaned, limit)
            any_succeeded = True
            if results:
                break
        except Exception as exc:
            logger.warning("%s geocoding failed for %r: %s", name, cleaned, exc)

    if not any_succeeded:
        raise GeocodingError(f"Unable to geocode {cleaned!r}: geocoding services unavailable.")

    cache.set(cache_key, results, timeout=60 * 30)
    return results


def resolve_location(query: str) -> dict:
    results = search_places(query, limit=1)
    if not results:
        raise GeocodingError(f"Could not find location: {query!r}")
    return results[0]
