from __future__ import annotations

from datetime import datetime, timezone
import json
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from .services.geocoding import GeocodingError, resolve_location, search_places
from .services.osrm import RoutingError, fetch_three_routes
from .services.risk import select_recommended_route
from .services.weather import WeatherError, evaluate_routes_and_corridor

ALLOWED_INTERVALS = {10, 25, 50}


@require_GET
def health_view(request):
    return JsonResponse({"status": "ok"})


@require_GET
def geocode_view(request):
    query = request.GET.get("q", "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})
    try:
        results = search_places(query, limit=5)
    except GeocodingError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    return JsonResponse({"results": results})


def _parse_location(raw, field_name: str) -> dict:
    if isinstance(raw, dict) and "lat" in raw and "lon" in raw:
        return {
            "label": str(raw.get("label") or f"{raw['lat']}, {raw['lon']}"),
            "lat": float(raw["lat"]),
            "lon": float(raw["lon"]),
        }
    if isinstance(raw, str) and raw.strip():
        return resolve_location(raw.strip())
    raise ValueError(f"{field_name} is required.")


@require_POST
def analyze_route_view(request):
    try:
        body = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    try:
        origin = _parse_location(body.get("origin"), "Origin")
        destination = _parse_location(body.get("destination"), "Destination")
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except GeocodingError as exc:
        return JsonResponse({"error": str(exc)}, status=404)

    if abs(origin["lat"] - destination["lat"]) < 1e-4 and abs(origin["lon"] - destination["lon"]) < 1e-4:
        return JsonResponse({"error": "Origin and destination must be different locations."}, status=400)

    dep_raw = body.get("departure_time")
    if not dep_raw:
        departure_dt = datetime.now(timezone.utc)
    else:
        try:
            departure_dt = datetime.fromisoformat(str(dep_raw).replace("Z", "+00:00"))
            if departure_dt.tzinfo is None:
                departure_dt = departure_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return JsonResponse({"error": "Invalid departure_time ISO datetime."}, status=400)

    try:
        load_weight_lb = float(body.get("load_weight_lb", 0))
    except (TypeError, ValueError):
        return JsonResponse({"error": "load_weight_lb must be a number."}, status=400)

    if load_weight_lb < 0 or load_weight_lb > 150000:
        return JsonResponse({"error": "load_weight_lb must be between 0 and 150,000 lb."}, status=400)

    try:
        interval_miles = int(body.get("interval_miles", 25))
    except (TypeError, ValueError):
        return JsonResponse({"error": "interval_miles must be 10, 25, or 50."}, status=400)

    if interval_miles not in ALLOWED_INTERVALS:
        return JsonResponse({"error": "interval_miles must be 10, 25, or 50."}, status=400)

    try:
        routes = fetch_three_routes(
            origin["lat"],
            origin["lon"],
            destination["lat"],
            destination["lon"],
        )
        evaluated_routes, heatmap = evaluate_routes_and_corridor(
            routes=routes,
            departure_dt=departure_dt,
            interval_miles=interval_miles,
            load_weight_lb=load_weight_lb,
        )
    except RoutingError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    except WeatherError as exc:
        return JsonResponse({"error": str(exc)}, status=502)

    recommended_idx = select_recommended_route(evaluated_routes)

    # Remove internal rank_tuple before serializing.
    for r in evaluated_routes:
        r["summary"].pop("rank_tuple", None)

    return JsonResponse(
        {
            "origin": origin,
            "destination": destination,
            "departure_time": departure_dt.astimezone(timezone.utc).isoformat(),
            "load_weight_lb": load_weight_lb,
            "interval_miles": interval_miles,
            "recommended_route_index": recommended_idx,
            "routes": evaluated_routes,
            "heatmap": heatmap,
        }
    )
