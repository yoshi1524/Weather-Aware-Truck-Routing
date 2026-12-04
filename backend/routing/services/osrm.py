from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
import requests
from django.core.cache import cache

OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344
USER_AGENT = "WeatherAwareTruckRouting/1.0"


class RoutingError(Exception):
    pass


@dataclass
class ProfilePoint:
    lat: float
    lon: float
    cum_miles: float
    cum_minutes: float


@dataclass
class RoutedPath:
    route_index: int
    label: str
    via_summary: str
    distance_miles: float
    duration_minutes: float
    profile: list[ProfilePoint]
    geometry: list[list[float]]  # [[lat, lon], ...]


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1_r, lon1_r, lat2_r, lon2_r = map(math.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    return 2.0 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def interpolate_at_mile(profile: list[ProfilePoint], target_mile: float) -> tuple[float, float, float]:
    """Return (lat, lon, elapsed_minutes) at a cumulative distance along the route."""
    if not profile:
        raise ValueError("Empty route profile")
    if target_mile <= 0.0:
        p = profile[0]
        return p.lat, p.lon, p.cum_minutes
    if target_mile >= profile[-1].cum_miles:
        p = profile[-1]
        return p.lat, p.lon, p.cum_minutes

    lo, hi = 0, len(profile) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if profile[mid].cum_miles <= target_mile:
            lo = mid
        else:
            hi = mid

    p0 = profile[lo]
    p1 = profile[hi]
    span = p1.cum_miles - p0.cum_miles
    t = 0.0 if span <= 1e-9 else (target_mile - p0.cum_miles) / span
    lat = p0.lat + t * (p1.lat - p0.lat)
    lon = p0.lon + t * (p1.lon - p0.lon)
    minutes = p0.cum_minutes + t * (p1.cum_minutes - p0.cum_minutes)
    return lat, lon, minutes


def _simplify_coords(coords: list[list[float]], max_points: int = 900) -> list[list[float]]:
    if len(coords) <= max_points:
        return coords
    step = (len(coords) - 1) / (max_points - 1)
    sampled = [coords[int(round(i * step))] for i in range(max_points - 1)]
    sampled.append(coords[-1])
    return sampled


def _extract_via_summary(legs: list[dict]) -> str:
    distance_by_ref: dict[str, float] = {}
    for leg in legs:
        for step in leg.get("steps", []):
            dist = float(step.get("distance", 0.0))
            ref = (step.get("ref") or "").split(";")[0].strip()
            name = (step.get("name") or "").strip()
            key = ref or name
            if key and dist > 0:
                distance_by_ref[key] = distance_by_ref.get(key, 0.0) + dist

    if not distance_by_ref:
        return "Local highways"
    top = sorted(distance_by_ref.items(), key=lambda kv: kv[1], reverse=True)[:2]
    return "via " + ", ".join(name for name, _ in top)


def _build_profile_from_route(raw_route: dict) -> tuple[list[ProfilePoint], float, float, str]:
    legs = raw_route.get("legs", [])
    profile: list[ProfilePoint] = []
    cum_miles = 0.0
    cum_minutes = 0.0

    for leg in legs:
        for step in leg.get("steps", []):
            step_coords = step.get("geometry", {}).get("coordinates", [])
            if not step_coords:
                continue
            step_miles = float(step.get("distance", 0.0)) / METERS_PER_MILE
            step_minutes = float(step.get("duration", 0.0)) / 60.0

            latlon = [(float(c[1]), float(c[0])) for c in step_coords]
            if len(latlon) == 1:
                if not profile:
                    profile.append(ProfilePoint(latlon[0][0], latlon[0][1], cum_miles, cum_minutes))
                cum_miles += step_miles
                cum_minutes += step_minutes
                continue

            seg_lengths = [
                haversine_miles(latlon[i][0], latlon[i][1], latlon[i + 1][0], latlon[i + 1][1])
                for i in range(len(latlon) - 1)
            ]
            geo_sum = sum(seg_lengths)

            if not profile:
                profile.append(ProfilePoint(latlon[0][0], latlon[0][1], cum_miles, cum_minutes))

            for i, seg_len in enumerate(seg_lengths):
                frac = (seg_len / geo_sum) if geo_sum > 1e-9 else (1.0 / len(seg_lengths))
                cum_miles += step_miles * frac
                cum_minutes += step_minutes * frac
                profile.append(ProfilePoint(latlon[i + 1][0], latlon[i + 1][1], cum_miles, cum_minutes))

    if not profile:
        coords = raw_route.get("geometry", {}).get("coordinates", [])
        total_miles = float(raw_route.get("distance", 0.0)) / METERS_PER_MILE
        total_minutes = float(raw_route.get("duration", 0.0)) / 60.0
        if not coords:
            raise RoutingError("OSRM returned a route without geometry.")
        latlon = [(float(c[1]), float(c[0])) for c in coords]
        seg_lengths = [
            haversine_miles(latlon[i][0], latlon[i][1], latlon[i + 1][0], latlon[i + 1][1])
            for i in range(len(latlon) - 1)
        ]
        geo_sum = sum(seg_lengths) or 1.0
        profile.append(ProfilePoint(latlon[0][0], latlon[0][1], 0.0, 0.0))
        for i, seg_len in enumerate(seg_lengths):
            frac = seg_len / geo_sum
            cum_miles += total_miles * frac
            cum_minutes += total_minutes * frac
            profile.append(ProfilePoint(latlon[i + 1][0], latlon[i + 1][1], cum_miles, cum_minutes))

    total_miles = float(raw_route.get("distance", 0.0)) / METERS_PER_MILE or profile[-1].cum_miles
    total_minutes = float(raw_route.get("duration", 0.0)) / 60.0 or profile[-1].cum_minutes
    via_summary = _extract_via_summary(legs)
    return profile, total_miles, total_minutes, via_summary


def _query_osrm(waypoints: list[tuple[float, float]], alternatives: int = 1) -> list[dict]:
    coord_str = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in waypoints)
    url = f"{OSRM_BASE_URL}/{coord_str}"
    last_exc: Exception | None = None
    for _ in range(2):
        try:
            resp = requests.get(
                url,
                params={
                    "alternatives": str(alternatives) if alternatives > 1 else "false",
                    "overview": "full",
                    "geometries": "geojson",
                    "steps": "true",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != "Ok":
                return []
            return payload.get("routes", [])
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def _is_distinct_route(candidate: RoutedPath, existing: list[RoutedPath]) -> bool:
    """Check that a candidate route takes a meaningfully different corridor."""
    if not existing:
        return True
    sample_fracs = (0.25, 0.50, 0.75)
    cand_pts = [
        interpolate_at_mile(candidate.profile, candidate.distance_miles * f)[:2]
        for f in sample_fracs
    ]
    min_corridor_sep = min(45.0, max(0.08, candidate.distance_miles * 0.04))
    for other in existing:
        other_pts = [
            interpolate_at_mile(other.profile, other.distance_miles * f)[:2]
            for f in sample_fracs
        ]
        max_sep = max(
            haversine_miles(a[0], a[1], b[0], b[1])
            for a, b in zip(cand_pts, other_pts)
        )
        if max_sep < min_corridor_sep:
            return False
    return True


def _perpendicular_waypoints(
    o_lat: float,
    o_lon: float,
    d_lat: float,
    d_lon: float,
) -> list[tuple[float, float]]:
    mid_lat_rad = math.radians((o_lat + d_lat) / 2.0)
    cos_lat = max(0.2, math.cos(mid_lat_rad))
    dx = (d_lon - o_lon) * cos_lat
    dy = d_lat - o_lat
    chord = math.hypot(dx, dy)
    if chord < 1e-4:
        return []

    ux, uy = -dy / chord, dx / chord  # unit perpendicular in scaled planar coords
    candidates: list[tuple[float, float]] = []
    for along, offset_frac in (
        (0.50, 0.16),
        (0.50, -0.16),
        (0.50, 0.28),
        (0.50, -0.28),
        (0.35, 0.22),
        (0.65, -0.22),
    ):
        base_lat = o_lat + along * (d_lat - o_lat)
        base_lon = o_lon + along * (d_lon - o_lon)
        wp_lat = max(-85.0, min(85.0, base_lat + uy * chord * offset_frac))
        wp_lon = ((base_lon + (ux * chord * offset_frac) / cos_lat + 180.0) % 360.0) - 180.0
        candidates.append((wp_lat, wp_lon))
    return candidates


def fetch_three_routes(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> list[RoutedPath]:
    cache_key = f"osrm3:{origin_lat:.4f},{origin_lon:.4f}:{dest_lat:.4f},{dest_lon:.4f}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        primary_raw = _query_osrm([(origin_lat, origin_lon), (dest_lat, dest_lon)], alternatives=3)
    except Exception as exc:
        raise RoutingError(f"Routing service request failed: {exc}") from exc

    if not primary_raw:
        raise RoutingError("No drivable route found between the specified origin and destination.")

    accepted: list[RoutedPath] = []

    def try_accept(raw_route: dict) -> None:
        profile, dist_mi, dur_min, via = _build_profile_from_route(raw_route)
        coords = [[round(p.lat, 5), round(p.lon, 5)] for p in profile]
        candidate = RoutedPath(
            route_index=len(accepted),
            label=f"Route {len(accepted) + 1}",
            via_summary=via,
            distance_miles=round(dist_mi, 2),
            duration_minutes=round(dur_min, 2),
            profile=profile,
            geometry=_simplify_coords(coords),
        )
        if _is_distinct_route(candidate, accepted):
            accepted.append(candidate)

    for raw in primary_raw:
        try_accept(raw)
        if len(accepted) == 3:
            break

    # If OSRM returned fewer than 3 alternatives, generate real detoured routes via OSRM waypoints.
    if len(accepted) < 3 and accepted:
        baseline_duration = accepted[0].duration_minutes
        waypoints = _perpendicular_waypoints(origin_lat, origin_lon, dest_lat, dest_lon)
        extra_batches: list[list[dict]] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(_query_osrm, [(origin_lat, origin_lon), wp, (dest_lat, dest_lon)], 1)
                for wp in waypoints
            ]
            for fut in futures:
                try:
                    extra_batches.append(fut.result())
                except Exception:
                    continue

        extra_candidates: list[RoutedPath] = []
        for batch in extra_batches:
            for raw in batch:
                profile, dist_mi, dur_min, via = _build_profile_from_route(raw)
                if dur_min > baseline_duration * 1.85:
                    continue
                coords = [[round(p.lat, 5), round(p.lon, 5)] for p in profile]
                extra_candidates.append(
                    RoutedPath(
                        route_index=0,
                        label="",
                        via_summary=via,
                        distance_miles=round(dist_mi, 2),
                        duration_minutes=round(dur_min, 2),
                        profile=profile,
                        geometry=_simplify_coords(coords),
                    )
                )

        extra_candidates.sort(key=lambda r: r.duration_minutes)
        for cand in extra_candidates:
            if _is_distinct_route(cand, accepted):
                cand.route_index = len(accepted)
                cand.label = f"Route {len(accepted) + 1}"
                accepted.append(cand)
                if len(accepted) == 3:
                    break

        # Fallback: if corridor is geographically constrained, accept distinct secondary variants
        if len(accepted) < 3:
            seen_distances = {round(r.distance_miles, 2) for r in accepted}
            for cand in extra_candidates:
                if round(cand.distance_miles, 2) in seen_distances:
                    continue
                seen_distances.add(round(cand.distance_miles, 2))
                cand.route_index = len(accepted)
                cand.label = f"Route {len(accepted) + 1}"
                accepted.append(cand)
                if len(accepted) == 3:
                    break

    cache.set(cache_key, accepted, timeout=60 * 15)
    return accepted
