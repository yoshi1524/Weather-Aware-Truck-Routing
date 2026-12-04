from __future__ import annotations

from dataclasses import dataclass

RISK_LEVELS = ("Low", "Moderate", "High", "Severe", "No Travel")
RISK_SCORES: dict[str, int] = {
    "Low": 1,
    "Moderate": 2,
    "High": 3,
    "Severe": 4,
    "No Travel": 5,
}


@dataclass(frozen=True)
class CheckpointRisk:
    level: str
    score: int
    wind_risk: str
    rain_risk: str
    snow_risk: str
    drivers: list[str]
    load_rule_applied: str | None


def classify_wind(wind_mph: float, load_weight_lb: float) -> tuple[str, str | None]:
    """Classify wind risk using base thresholds and truck load rules."""
    if wind_mph >= 55.0:
        return "No Travel", "Wind >= 55 mph -> No Travel for any load"
    if wind_mph >= 45.0:
        if load_weight_lb > 30000.0:
            return "No Travel", "Wind 45-54 mph with load > 30,000 lb -> No Travel"
        return "Severe", None
    if wind_mph >= 35.0:
        if load_weight_lb > 40000.0:
            return "Severe", "Wind 35-44 mph with load > 40,000 lb -> Severe"
        return "High", None
    if wind_mph >= 25.0:
        return "Moderate", None
    return "Low", None


def classify_rain(rain_in_hr: float) -> str:
    """Classify rain intensity (in/hr)."""
    if rain_in_hr < 0.10:
        return "Low"
    if rain_in_hr <= 0.25:
        return "Moderate"
    if rain_in_hr <= 0.50:
        return "High"
    if rain_in_hr <= 1.00:
        return "Severe"
    return "No Travel"


def classify_snow(snow_in_hr: float) -> str:
    """Classify snowfall intensity (in/hr)."""
    if snow_in_hr < 0.5:
        return "Low"
    if snow_in_hr <= 1.0:
        return "Moderate"
    if snow_in_hr <= 2.0:
        return "High"
    if snow_in_hr <= 3.0:
        return "Severe"
    return "No Travel"


def classify_checkpoint(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_weight_lb: float,
) -> CheckpointRisk:
    """Combine wind (with load rules), rain, and snow into overall checkpoint risk."""
    wind_risk, load_rule = classify_wind(wind_mph, load_weight_lb)
    rain_risk = classify_rain(rain_in_hr)
    snow_risk = classify_snow(snow_in_hr)

    candidates = [
        ("wind", wind_risk),
        ("rain", rain_risk),
        ("snow", snow_risk),
    ]
    max_score = max(RISK_SCORES[level] for _, level in candidates)
    overall_level = next(lvl for lvl, sc in RISK_SCORES.items() if sc == max_score)
    drivers = [name for name, level in candidates if RISK_SCORES[level] == max_score]

    return CheckpointRisk(
        level=overall_level,
        score=max_score,
        wind_risk=wind_risk,
        rain_risk=rain_risk,
        snow_risk=snow_risk,
        drivers=drivers,
        load_rule_applied=load_rule if "wind" in drivers else None,
    )


def compute_segment_miles(mile_markers: list[float], total_miles: float) -> list[float]:
    """Partition total route miles across checkpoints via midpoint Voronoi intervals."""
    n = len(mile_markers)
    if n == 0:
        return []
    if n == 1:
        return [round(total_miles, 4)]

    segments: list[float] = []
    for i in range(n):
        left = 0.0 if i == 0 else (mile_markers[i - 1] + mile_markers[i]) / 2.0
        right = total_miles if i == n - 1 else (mile_markers[i] + mile_markers[i + 1]) / 2.0
        segments.append(max(0.0, right - left))
    return segments


def summarize_route_risk(checkpoints: list[dict], total_miles: float, duration_minutes: float) -> dict:
    """Compute risk-mile totals, weighted average risk, and ranking key for a route."""
    mile_markers = [cp["mile_marker"] for cp in checkpoints]
    segments = compute_segment_miles(mile_markers, total_miles)

    miles_by_level = {lvl: 0.0 for lvl in RISK_LEVELS}
    weighted_score_sum = 0.0

    for cp, seg_miles in zip(checkpoints, segments):
        level = cp["risk"]["level"]
        cp["segment_miles"] = round(seg_miles, 2)
        miles_by_level[level] += seg_miles
        weighted_score_sum += RISK_SCORES[level] * seg_miles

    effective_miles = sum(segments)
    if effective_miles > 0:
        avg_risk = weighted_score_sum / effective_miles
    elif checkpoints:
        avg_risk = float(checkpoints[0]["risk"]["score"])
    else:
        avg_risk = 1.0

    no_travel_miles = round(miles_by_level["No Travel"], 2)
    severe_miles = round(miles_by_level["Severe"], 2)
    high_miles = round(miles_by_level["High"], 2)
    moderate_miles = round(miles_by_level["Moderate"], 2)
    low_miles = round(miles_by_level["Low"], 2)

    worst_score = max((cp["risk"]["score"] for cp in checkpoints), default=1)
    worst_level = next(lvl for lvl, sc in RISK_SCORES.items() if sc == worst_score)

    return {
        "no_travel_miles": no_travel_miles,
        "severe_miles": severe_miles,
        "high_miles": high_miles,
        "moderate_miles": moderate_miles,
        "low_miles": low_miles,
        "avg_risk": round(avg_risk, 3),
        "worst_risk": worst_level,
        "has_no_travel": no_travel_miles > 0,
        "rank_tuple": (
            round(no_travel_miles, 2),
            round(severe_miles, 2),
            round(high_miles, 2),
            round(avg_risk, 3),
            round(duration_minutes, 2),
        ),
    }


def _format_duration(minutes: float) -> str:
    total_mins = int(round(minutes))
    hours, mins = divmod(total_mins, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m"


def select_recommended_route(routes: list[dict]) -> int:
    """Rank routes per spec (No Travel safety, Severe mi, High mi, avg risk, duration).

    Mutates each route with `rank`, `recommended`, and `recommendation_reason`.
    Returns the index of the recommended route.
    """
    if not routes:
        raise ValueError("At least one route is required")

    ordered_indices = sorted(
        range(len(routes)),
        key=lambda idx: routes[idx]["summary"]["rank_tuple"],
    )

    best_idx = ordered_indices[0]
    best_summary = routes[best_idx]["summary"]

    for rank_pos, idx in enumerate(ordered_indices, start=1):
        routes[idx]["rank"] = rank_pos
        routes[idx]["recommended"] = idx == best_idx

    if len(ordered_indices) == 1:
        reason = (
            f"Only available route ({best_summary['severe_miles']} Severe mi, "
            f"{best_summary['high_miles']} High mi, {best_summary['avg_risk']:.2f} avg risk)."
        )
    else:
        runner_up = routes[ordered_indices[1]]
        runner_summary = runner_up["summary"]
        if best_summary["has_no_travel"]:
            reason = (
                f"Warning: all routes encounter No Travel conditions. Selected route minimizes "
                f"No Travel exposure ({best_summary['no_travel_miles']} mi vs {runner_summary['no_travel_miles']} mi)."
            )
        elif runner_summary["has_no_travel"]:
            reason = (
                f"Avoids No Travel zones on alternative routes while keeping "
                f"{best_summary['severe_miles']} Severe mi and {best_summary['high_miles']} High mi."
            )
        elif best_summary["severe_miles"] < runner_summary["severe_miles"]:
            reason = (
                f"Fewest Severe miles ({best_summary['severe_miles']} mi vs "
                f"{runner_summary['severe_miles']} mi on {runner_up['label']})."
            )
        elif best_summary["high_miles"] < runner_summary["high_miles"]:
            reason = (
                f"Tied on Severe miles ({best_summary['severe_miles']} mi), with fewer High-risk miles "
                f"({best_summary['high_miles']} mi vs {runner_summary['high_miles']} mi)."
            )
        elif best_summary["avg_risk"] < runner_summary["avg_risk"]:
            reason = (
                f"Tied on Severe/High miles, with lower average risk "
                f"({best_summary['avg_risk']:.2f} vs {runner_summary['avg_risk']:.2f})."
            )
        else:
            reason = (
                f"Matched weather risk ({best_summary['avg_risk']:.2f} avg risk) with the shortest "
                f"travel time ({_format_duration(routes[best_idx]['duration_minutes'])})."
            )

    routes[best_idx]["recommendation_reason"] = reason
    for idx in ordered_indices[1:]:
        routes[idx]["recommendation_reason"] = None

    return best_idx
