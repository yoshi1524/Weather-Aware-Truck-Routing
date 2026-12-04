from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import math
import requests
from django.core.cache import cache

from .osrm import RoutedPath, haversine_miles, interpolate_at_mile
from .risk import classify_checkpoint, summarize_route_risk

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
BATCH_SIZE = 55
USER_AGENT = "WeatherAwareTruckRouting/1.0"


class WeatherError(Exception):
    pass


def sample_mile_markers(total_miles: float, interval_miles: int) -> list[float]:
    if total_miles <= 0:
        return [0.0]
    markers: list[float] = [0.0]
    current = float(interval_miles)
    while current < total_miles:
        markers.append(round(current, 2))
        current += interval_miles
    if total_miles - markers[-1] < 0.5 and len(markers) > 1:
        markers[-1] = round(total_miles, 2)
    else:
        markers.append(round(total_miles, 2))
    return markers


def _build_corridor_points(routes: list[RoutedPath], max_points: int = 75) -> list[tuple[float, float]]:
    """Build a spatial grid covering the trip corridor across all route options."""
    route_samples: list[tuple[float, float]] = []
    for route in routes:
        geom = route.geometry
        stride = max(1, len(geom) // 60)
        for pt in geom[::stride]:
            route_samples.append((pt[0], pt[1]))
        if geom:
            route_samples.append((geom[-1][0], geom[-1][1]))

    if not route_samples:
        return []

    lats = [p[0] for p in route_samples]
    lons = [p[1] for p in route_samples]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    max_dist = max(r.distance_miles for r in routes)
    corridor_radius = max(18.0, min(65.0, max_dist * 0.12))
    pad_lat = corridor_radius / 69.0
    mid_lat_cos = max(0.25, math.cos(math.radians((min_lat + max_lat) / 2.0)))
    pad_lon = corridor_radius / (69.0 * mid_lat_cos)

    min_lat -= pad_lat
    max_lat += pad_lat
    min_lon -= pad_lon
    max_lon += pad_lon

    lat_span = max(0.2, max_lat - min_lat)
    lon_span = max(0.2, max_lon - min_lon)
    aspect = (lon_span * mid_lat_cos) / lat_span
    rows = max(6, min(14, int(round(math.sqrt(160 / max(0.25, aspect))))))
    cols = max(6, min(16, int(round(rows * aspect))))

    corridor: list[tuple[float, float]] = []
    for r in range(rows):
        lat = min_lat + (r + 0.5) * (lat_span / rows)
        for c in range(cols):
            lon = min_lon + (c + 0.5) * (lon_span / cols)
            if any(haversine_miles(lat, lon, s_lat, s_lon) <= corridor_radius for s_lat, s_lon in route_samples):
                corridor.append((round(lat, 3), round(lon, 3)))

    if len(corridor) > max_points:
        step = len(corridor) / max_points
        corridor = [corridor[int(i * step)] for i in range(max_points)]

    if not corridor:
        corridor = [(round(lat, 3), round(lon, 3)) for lat, lon in route_samples[:: max(1, len(route_samples) // 20)]]

    return corridor


def _fetch_open_meteo_batch(
    coords: list[tuple[float, float]],
    start_date: str,
    end_date: str,
) -> list[dict]:
    lat_str = ",".join(f"{c[0]:.3f}" for c in coords)
    lon_str = ",".join(f"{c[1]:.3f}" for c in coords)
    cache_key = "wx:" + hashlib.sha256(f"{lat_str}|{lon_str}|{start_date}|{end_date}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    last_exc: Exception | None = None
    payload = None
    for _ in range(2):
        try:
            resp = requests.get(
                OPEN_METEO_URL,
                params={
                    "latitude": lat_str,
                    "longitude": lon_str,
                    "hourly": "wind_speed_10m,rain,snowfall,temperature_2m,weather_code",
                    "wind_speed_unit": "mph",
                    "precipitation_unit": "inch",
                    "temperature_unit": "fahrenheit",
                    "timezone": "UTC",
                    "start_date": start_date,
                    "end_date": end_date,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
            resp.raise_for_status()
            payload = resp.json()
            break
        except Exception as exc:
            last_exc = exc
    if payload is None:
        assert last_exc is not None
        raise last_exc
    items = payload if isinstance(payload, list) else [payload]
    cache.set(cache_key, items, timeout=60 * 10)
    return items


def _parse_hourly_series(item: dict) -> dict:
    hourly = item.get("hourly") or {}
    units = item.get("hourly_units") or {}
    times = hourly.get("time") or []

    wind_raw = hourly.get("wind_speed_10m") or []
    rain_raw = hourly.get("rain") or []
    snow_raw = hourly.get("snowfall") or []
    temp_raw = hourly.get("temperature_2m") or []
    code_raw = hourly.get("weather_code") or []

    wind_unit = (units.get("wind_speed_10m") or "").lower()
    rain_unit = (units.get("rain") or "").lower()
    snow_unit = (units.get("snowfall") or "").lower()

    wind_factor = 0.621371 if "km" in wind_unit else (2.23694 if "m/s" in wind_unit else 1.0)
    rain_factor = (1.0 / 25.4) if rain_unit == "mm" else 1.0
    snow_factor = (1.0 / 2.54) if snow_unit == "cm" else 1.0

    epoch_hours: list[int] = []
    for t_str in times:
        dt = datetime.fromisoformat(t_str).replace(tzinfo=timezone.utc)
        epoch_hours.append(int(dt.timestamp() // 3600))

    def clean_list(values: list, factor: float = 1.0) -> list[float]:
        return [float(v or 0.0) * factor for v in values]

    return {
        "epoch_hours": epoch_hours,
        "wind": clean_list(wind_raw, wind_factor),
        "rain": clean_list(rain_raw, rain_factor),
        "snow": clean_list(snow_raw, snow_factor),
        "temp": clean_list(temp_raw, 1.0),
        "code": [int(c or 0) for c in code_raw],
    }


def _interpolate_series(series: dict, target_dt: datetime) -> tuple[float, float, float, float, int]:
    hours = series["epoch_hours"]
    if not hours:
        return 0.0, 0.0, 0.0, 60.0, 0

    target_epoch = target_dt.timestamp() / 3600.0
    base_hour = hours[0]
    idx_float = target_epoch - base_hour

    if idx_float <= 0:
        return (
            series["wind"][0],
            series["rain"][0],
            series["snow"][0],
            series["temp"][0],
            series["code"][0],
        )
    max_idx = len(hours) - 1
    if idx_float >= max_idx:
        return (
            series["wind"][max_idx],
            series["rain"][max_idx],
            series["snow"][max_idx],
            series["temp"][max_idx],
            series["code"][max_idx],
        )

    i0 = int(math.floor(idx_float))
    i1 = min(max_idx, i0 + 1)
    frac = idx_float - i0

    def lerp(arr: list[float]) -> float:
        return arr[i0] + frac * (arr[i1] - arr[i0])

    return (
        lerp(series["wind"]),
        lerp(series["rain"]),
        lerp(series["snow"]),
        lerp(series["temp"]),
        series["code"][i0 if frac < 0.5 else i1],
    )


def _fetch_weather_grid(
    unique_coords: list[tuple[float, float]],
    start_dt: datetime,
    end_dt: datetime,
) -> dict[tuple[float, float], dict]:
    now_utc = datetime.now(timezone.utc)
    min_allowed = (now_utc - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    max_allowed = (now_utc + timedelta(days=15)).replace(hour=23, minute=0, second=0, microsecond=0)

    clamped_start = max(min_allowed, start_dt)
    clamped_end = min(max_allowed, max(clamped_start + timedelta(hours=1), end_dt))

    start_date = clamped_start.strftime("%Y-%m-%d")
    end_date = clamped_end.strftime("%Y-%m-%d")

    batches = [
        unique_coords[i : i + BATCH_SIZE]
        for i in range(0, len(unique_coords), BATCH_SIZE)
    ]

    results_map: dict[tuple[float, float], dict] = {}
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                (batch, pool.submit(_fetch_open_meteo_batch, batch, start_date, end_date))
                for batch in batches
            ]
            for batch, fut in futures:
                items = fut.result()
                for coord, item in zip(batch, items):
                    results_map[coord] = _parse_hourly_series(item)
    except Exception as exc:
        raise WeatherError(f"Weather forecast service failed: {exc}") from exc

    return results_map


def evaluate_routes_and_corridor(
    routes: list[RoutedPath],
    departure_dt: datetime,
    interval_miles: int,
    load_weight_lb: float,
) -> tuple[list[dict], dict]:
    """Sample checkpoints, fetch weather, score routes, and build 0-48h corridor heatmap."""
    departure_utc = departure_dt.astimezone(timezone.utc)

    # 1. Sample checkpoint coordinates & ETAs for all routes.
    sampled_per_route: list[list[dict]] = []
    coord_keys_needed: set[tuple[float, float]] = set()
    max_eta_utc = departure_utc

    for route in routes:
        markers = sample_mile_markers(route.distance_miles, interval_miles)
        pts: list[dict] = []
        for idx, mile in enumerate(markers):
            lat, lon, elapsed_min = interpolate_at_mile(route.profile, mile)
            eta_utc = departure_utc + timedelta(minutes=elapsed_min)
            if eta_utc > max_eta_utc:
                max_eta_utc = eta_utc
            key = (round(lat, 2), round(lon, 2))
            coord_keys_needed.add(key)
            pts.append(
                {
                    "index": idx,
                    "mile_marker": round(mile, 1),
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "coord_key": key,
                    "elapsed_minutes": round(elapsed_min, 1),
                    "eta": eta_utc,
                }
            )
        sampled_per_route.append(pts)

    # 2. Build corridor grid points for 0-48h heatmap.
    corridor_points = _build_corridor_points(routes)
    corridor_keys = [(round(lat, 2), round(lon, 2)) for lat, lon in corridor_points]
    coord_keys_needed.update(corridor_keys)

    heatmap_start = departure_utc.replace(minute=0, second=0, microsecond=0)
    heatmap_end = heatmap_start + timedelta(hours=48)
    fetch_end = max(max_eta_utc + timedelta(hours=1), heatmap_end + timedelta(hours=1))

    weather_by_key = _fetch_weather_grid(list(coord_keys_needed), heatmap_start, fetch_end)

    # 3. Classify checkpoints and summarize each route.
    evaluated_routes: list[dict] = []
    for route, raw_pts in zip(routes, sampled_per_route):
        checkpoints_out: list[dict] = []
        for pt in raw_pts:
            series = weather_by_key[pt["coord_key"]]
            wind_mph, rain_in, snow_in, temp_f, wx_code = _interpolate_series(series, pt["eta"])
            risk = classify_checkpoint(wind_mph, rain_in, snow_in, load_weight_lb)
            checkpoints_out.append(
                {
                    "index": pt["index"],
                    "mile_marker": pt["mile_marker"],
                    "lat": pt["lat"],
                    "lon": pt["lon"],
                    "elapsed_minutes": pt["elapsed_minutes"],
                    "eta": pt["eta"].isoformat(),
                    "weather": {
                        "wind_mph": round(wind_mph, 1),
                        "rain_in_hr": round(rain_in, 2),
                        "snow_in_hr": round(snow_in, 2),
                        "temp_f": round(temp_f, 1),
                        "weather_code": wx_code,
                    },
                    "risk": {
                        "level": risk.level,
                        "score": risk.score,
                        "wind_risk": risk.wind_risk,
                        "rain_risk": risk.rain_risk,
                        "snow_risk": risk.snow_risk,
                        "drivers": risk.drivers,
                        "load_rule_applied": risk.load_rule_applied,
                    },
                }
            )

        summary = summarize_route_risk(checkpoints_out, route.distance_miles, route.duration_minutes)
        evaluated_routes.append(
            {
                "route_index": route.route_index,
                "label": route.label,
                "via_summary": route.via_summary,
                "distance_miles": route.distance_miles,
                "duration_minutes": route.duration_minutes,
                "eta": (departure_utc + timedelta(minutes=route.duration_minutes)).isoformat(),
                "geometry": route.geometry,
                "checkpoints": checkpoints_out,
                "summary": summary,
            }
        )

    # 4. Build 0-48h hourly heatmap frames.
    frames: list[dict] = []
    for hour_offset in range(49):
        frame_dt = heatmap_start + timedelta(hours=hour_offset)
        winds: list[float] = []
        rains: list[float] = []
        snows: list[float] = []
        risks: list[int] = []
        for key in corridor_keys:
            series = weather_by_key[key]
            w, r, s, _, _ = _interpolate_series(series, frame_dt)
            risk = classify_checkpoint(w, r, s, load_weight_lb)
            winds.append(round(w, 1))
            rains.append(round(r, 2))
            snows.append(round(s, 2))
            risks.append(risk.score)
        frames.append(
            {
                "hour_offset": hour_offset,
                "timestamp": frame_dt.isoformat(),
                "wind": winds,
                "rain": rains,
                "snow": snows,
                "risk": risks,
            }
        )

    heatmap = {
        "points": [[lat, lon] for lat, lon in corridor_points],
        "start_timestamp": heatmap_start.isoformat(),
        "frames": frames,
    }
    return evaluated_routes, heatmap
