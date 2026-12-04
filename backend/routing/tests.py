from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from django.test import SimpleTestCase
from django.test.client import Client

from routing.services.osrm import ProfilePoint, RoutedPath, interpolate_at_mile
from routing.services.risk import (
    classify_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    compute_segment_miles,
    select_recommended_route,
    summarize_route_risk,
)
from routing.services.weather import evaluate_routes_and_corridor, sample_mile_markers


class RiskClassificationTests(SimpleTestCase):
    def test_wind_thresholds_and_load_rules(self):
        # Base thresholds with light load
        self.assertEqual(classify_wind(24.9, 20000)[0], "Low")
        self.assertEqual(classify_wind(25.0, 20000)[0], "Moderate")
        self.assertEqual(classify_wind(34.9, 20000)[0], "Moderate")
        self.assertEqual(classify_wind(35.0, 40000)[0], "High")
        self.assertEqual(classify_wind(44.9, 40000)[0], "High")
        self.assertEqual(classify_wind(45.0, 30000)[0], "Severe")
        self.assertEqual(classify_wind(54.9, 30000)[0], "Severe")

        # >= 55 mph -> No Travel for any load
        self.assertEqual(classify_wind(55.0, 0)[0], "No Travel")
        self.assertEqual(classify_wind(65.0, 10000)[0], "No Travel")

        # 45-54 mph + > 30,000 lb -> No Travel
        level, rule = classify_wind(45.0, 30001)
        self.assertEqual(level, "No Travel")
        self.assertIsNotNone(rule)

        # 35-44 mph + > 40,000 lb -> Severe
        level, rule = classify_wind(35.0, 40001)
        self.assertEqual(level, "Severe")
        self.assertIsNotNone(rule)

    def test_rain_thresholds(self):
        self.assertEqual(classify_rain(0.09), "Low")
        self.assertEqual(classify_rain(0.10), "Moderate")
        self.assertEqual(classify_rain(0.25), "Moderate")
        self.assertEqual(classify_rain(0.26), "High")
        self.assertEqual(classify_rain(0.50), "High")
        self.assertEqual(classify_rain(0.51), "Severe")
        self.assertEqual(classify_rain(1.00), "Severe")
        self.assertEqual(classify_rain(1.01), "No Travel")

    def test_snow_thresholds(self):
        self.assertEqual(classify_snow(0.49), "Low")
        self.assertEqual(classify_snow(0.50), "Moderate")
        self.assertEqual(classify_snow(1.00), "Moderate")
        self.assertEqual(classify_snow(1.50), "High")
        self.assertEqual(classify_snow(2.00), "High")
        self.assertEqual(classify_snow(2.50), "Severe")
        self.assertEqual(classify_snow(3.00), "Severe")
        self.assertEqual(classify_snow(3.01), "No Travel")

    def test_combined_checkpoint_risk(self):
        risk = classify_checkpoint(wind_mph=38.0, rain_in_hr=0.30, snow_in_hr=0.0, load_weight_lb=45000)
        self.assertEqual(risk.level, "Severe")
        self.assertEqual(risk.wind_risk, "Severe")
        self.assertEqual(risk.rain_risk, "High")
        self.assertEqual(risk.drivers, ["wind"])
        self.assertIsNotNone(risk.load_rule_applied)


class RecommendationLogicTests(SimpleTestCase):
    def _make_route(self, label: str, levels: list[str], total_miles: float, duration: float) -> dict:
        step = total_miles / max(1, len(levels) - 1) if len(levels) > 1 else total_miles
        checkpoints = []
        for idx, lvl in enumerate(levels):
            score = {"Low": 1, "Moderate": 2, "High": 3, "Severe": 4, "No Travel": 5}[lvl]
            checkpoints.append(
                {
                    "index": idx,
                    "mile_marker": round(idx * step, 2) if len(levels) > 1 else 0.0,
                    "risk": {"level": lvl, "score": score},
                }
            )
        summary = summarize_route_risk(checkpoints, total_miles, duration)
        return {
            "label": label,
            "duration_minutes": duration,
            "checkpoints": checkpoints,
            "summary": summary,
        }

    def test_segment_miles_sum_to_total(self):
        segments = compute_segment_miles([0.0, 25.0, 50.0, 75.0, 100.0], 100.0)
        self.assertAlmostEqual(sum(segments), 100.0, places=4)
        self.assertEqual(segments, [12.5, 25.0, 25.0, 25.0, 12.5])

    def test_prefer_fewest_severe_miles_over_faster_route(self):
        r1 = self._make_route("Route 1", ["Low", "Severe", "Low"], 100.0, 90.0)
        r2 = self._make_route("Route 2", ["High", "High", "High"], 100.0, 120.0)
        best = select_recommended_route([r1, r2])
        self.assertEqual(best, 1)
        self.assertTrue(r2["recommended"])

    def test_prefer_fewest_high_miles_when_severe_tied(self):
        r1 = self._make_route("Route 1", ["Low", "High", "Low"], 100.0, 95.0)
        r2 = self._make_route("Route 2", ["Low", "Moderate", "Low"], 100.0, 110.0)
        best = select_recommended_route([r1, r2])
        self.assertEqual(best, 1)

    def test_prefer_lowest_avg_risk_when_severe_and_high_tied(self):
        r1 = self._make_route("Route 1", ["Moderate", "Moderate", "Moderate"], 100.0, 90.0)
        r2 = self._make_route("Route 2", ["Low", "Moderate", "Low"], 100.0, 105.0)
        best = select_recommended_route([r1, r2])
        self.assertEqual(best, 1)

    def test_prefer_shortest_time_when_weather_risk_tied(self):
        r1 = self._make_route("Route 1", ["Low", "Moderate", "Low"], 100.0, 115.0)
        r2 = self._make_route("Route 2", ["Low", "Moderate", "Low"], 100.0, 95.0)
        best = select_recommended_route([r1, r2])
        self.assertEqual(best, 1)

    def test_avoid_no_travel_over_severe(self):
        r1 = self._make_route("Route 1", ["Low", "No Travel", "Low"], 100.0, 80.0)
        r2 = self._make_route("Route 2", ["Severe", "Severe", "Severe"], 100.0, 140.0)
        best = select_recommended_route([r1, r2])
        self.assertEqual(best, 1)


class SamplingAndApiTests(SimpleTestCase):
    def test_sample_mile_markers(self):
        self.assertEqual(sample_mile_markers(50.0, 25), [0.0, 25.0, 50.0])
        self.assertEqual(sample_mile_markers(60.0, 25), [0.0, 25.0, 50.0, 60.0])
        self.assertEqual(sample_mile_markers(50.2, 25), [0.0, 25.0, 50.2])

    def test_interpolate_at_mile(self):
        profile = [
            ProfilePoint(40.0, -80.0, 0.0, 0.0),
            ProfilePoint(41.0, -81.0, 60.0, 60.0),
        ]
        lat, lon, mins = interpolate_at_mile(profile, 30.0)
        self.assertAlmostEqual(lat, 40.5)
        self.assertAlmostEqual(lon, -80.5)
        self.assertAlmostEqual(mins, 30.0)

    def test_api_validation_errors(self):
        client = Client()
        resp = client.post(
            "/api/routes/analyze/",
            data={
                "origin": {"label": "A", "lat": 41.88, "lon": -87.63},
                "destination": {"label": "B", "lat": 41.88, "lon": -87.63},
                "interval_miles": 25,
                "load_weight_lb": 40000,
            },
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)

        resp2 = client.post(
            "/api/routes/analyze/",
            data={
                "origin": {"label": "Chicago, IL", "lat": 41.88, "lon": -87.63},
                "destination": {"label": "Detroit, MI", "lat": 42.33, "lon": -83.05},
                "interval_miles": 15,
                "load_weight_lb": 40000,
            },
            content_type="application/json",
        )
        self.assertEqual(resp2.status_code, 400)

    @patch("routing.views.fetch_three_routes")
    @patch("routing.services.weather._fetch_weather_grid")
    def test_analyze_route_end_to_end_mocked(self, mock_wx_grid, mock_fetch_routes):
        dep = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        routes = []
        for idx, dur in enumerate((120.0, 140.0, 150.0)):
            profile = [
                ProfilePoint(41.88, -87.63, 0.0, 0.0),
                ProfilePoint(42.0 + idx * 0.2, -85.5, 50.0, dur / 2.0),
                ProfilePoint(42.33, -83.05, 100.0, dur),
            ]
            routes.append(
                RoutedPath(
                    route_index=idx,
                    label=f"Route {idx + 1}",
                    via_summary=f"via I-9{idx}",
                    distance_miles=100.0,
                    duration_minutes=dur,
                    profile=profile,
                    geometry=[[p.lat, p.lon] for p in profile],
                )
            )
        mock_fetch_routes.return_value = routes

        epoch_start = int(dep.timestamp() // 3600)
        epochs = [epoch_start + h for h in range(52)]

        def make_series(wind_val: float):
            return {
                "epoch_hours": epochs,
                "wind": [wind_val] * len(epochs),
                "rain": [0.0] * len(epochs),
                "snow": [0.0] * len(epochs),
                "temp": [38.0] * len(epochs),
                "code": [3] * len(epochs),
            }

        def fake_grid(coords, start_dt, end_dt):
            # Route 1 midpoint (42.0, -85.5) gets 40 mph wind (Severe for 45k lb); others calm.
            out = {}
            for c in coords:
                if abs(c[0] - 42.0) < 0.05 and abs(c[1] + 85.5) < 0.05:
                    out[c] = make_series(40.0)
                else:
                    out[c] = make_series(12.0)
            return out

        mock_wx_grid.side_effect = fake_grid

        client = Client()
        resp = client.post(
            "/api/routes/analyze/",
            data={
                "origin": {"label": "Chicago, IL", "lat": 41.88, "lon": -87.63},
                "destination": {"label": "Detroit, MI", "lat": 42.33, "lon": -83.05},
                "departure_time": dep.isoformat(),
                "load_weight_lb": 45000,
                "interval_miles": 50,
            },
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["routes"]), 3)
        # Route 1 has Severe wind at midpoint (40 mph + 45k lb), so Route 2 (shorter of remaining) wins
        self.assertEqual(data["recommended_route_index"], 1)
        self.assertEqual(len(data["heatmap"]["frames"]), 49)
        self.assertEqual(data["heatmap"]["frames"][0]["hour_offset"], 0)
        self.assertEqual(data["heatmap"]["frames"][48]["hour_offset"], 48)
