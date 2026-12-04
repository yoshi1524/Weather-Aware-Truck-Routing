from __future__ import annotations

import hashlib
import logging
import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_URL = "https://photon.komoot.io/api/"
USER_AGENT = "WeatherAwareTruckRouting/1.0 (dispatch-routing-app)"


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

    results: list[dict] = []
    try:
        results = _search_nominatim(cleaned, limit)
    except Exception as exc:
        logger.warning("Nominatim lookup failed for %r: %s", cleaned, exc)

    if not results:
        try:
            results = _search_photon(cleaned, limit)
        except Exception as exc:
            logger.warning("Photon lookup failed for %r: %s", cleaned, exc)
            if not results:
                raise GeocodingError(f"Unable to geocode {cleaned!r}: geocoding services unavailable.") from exc

    cache.set(cache_key, results, timeout=60 * 30)
    return results


def resolve_location(query: str) -> dict:
    results = search_places(query, limit=1)
    if not results:
        raise GeocodingError(f"Could not find location: {query!r}")
    return results[0]
