from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse

from config.settings import _resolve_secret_key, _split_csv

from routing.services.checkpoints import sample_route_checkpoints
from routing.services.exceptions import ForecastCoverageError
from routing.services.heatmap import (
    build_48h_heatmap_frames,
    build_route_corridor_points,
)
from routing.services.risk_engine import (
    evaluate_checkpoint_risk,
    select_recommended_route,
    summarize_route_risk,
)
from routing.services.weather import (
    fetch_open_meteo_batch,
    match_checkpoint_weather,
    validate_departure_against_forecast,
)


def _mock_open_meteo_for_request(params, wind: float = 10.0, rain: float = 0.0, snow: float = 0.0):
    count = len((params or {}).get("latitude", "").split(","))
    return _mock_open_meteo_for_coords(count, wind=wind, rain=rain, snow=snow)


def _mock_open_meteo_for_coords(count: int, wind: float = 10.0, rain: float = 0.0, snow: float = 0.0):
    item = {
        "hourly_units": {
            "wind_speed_10m": "mph",
            "rain": "inch",
            "snowfall": "inch",
            "precipitation": "inch",
        },
        "hourly": {
            "time": ["2026-12-14T18:00", "2026-12-14T19:00", "2026-12-14T20:00"],
            "wind_speed_10m": [wind, wind, wind],
            "rain": [rain, rain, rain],
            "snowfall": [snow, snow, snow],
            "precipitation": [rain + snow, rain + snow, rain + snow],
            "temperature_2m": [40.0, 40.0, 40.0],
        },
    }
    resp = MagicMock(ok=True, status_code=200)
    resp.json.return_value = item if count == 1 else [item for _ in range(count)]
    return resp


class HealthViewTests(TestCase):
    def test_health_endpoint_returns_ok(self):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("tomtom_configured", data)


class GeocodeViewTests(TestCase):
    def test_short_query_returns_empty_without_calling_tomtom(self):
        response = self.client.get(reverse("geocode"), {"q": "C"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"results": []})

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("routing.services.geocoding.requests.get")
    def test_geocode_returns_normalized_results(self, mock_get):
        mock_resp = MagicMock(ok=True, status_code=200)
        mock_resp.json.return_value = {
            "results": [
                {
                    "position": {"lat": 41.8781, "lon": -87.6298},
                    "address": {
                        "freeformAddress": "Chicago, IL",
                        "countryCode": "US",
                        "countrySubdivision": "IL",
                    },
                    "timeZone": {"ianaId": "America/Chicago"},
                }
            ]
        }
        mock_get.return_value = mock_resp

        response = self.client.get(reverse("geocode"), {"q": "Chicago"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["label"], "Chicago, IL")
        self.assertEqual(data["results"][0]["lat"], 41.8781)
        self.assertEqual(data["results"][0]["timezone"], "America/Chicago")
        self.assertEqual(mock_get.call_args.kwargs["params"]["timeZone"], "iana")


class AnalyzeRoutesViewTests(TestCase):
    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_analyze_omits_vehicle_weight_when_gross_weight_not_provided(self, mock_get):
        route_resp = MagicMock(ok=True, status_code=200)
        route_resp.json.return_value = {
            "routes": [
                {
                    "summary": {
                        "lengthInMeters": 160934,
                        "travelTimeInSeconds": 7200,
                        "departureTime": "2026-12-14T18:00:00Z",
                        "arrivalTime": "2026-12-14T20:00:00Z",
                    },
                    "legs": [
                        {
                            "points": [
                                {"latitude": 41.8781, "longitude": -87.6298},
                                {"latitude": 43.0389, "longitude": -87.9065},
                            ]
                        }
                    ],
                    "guidance": {
                        "instructions": [
                            {
                                "routeOffsetInMeters": 0,
                                "travelTimeInSeconds": 0,
                                "roadNumbers": ["I-94"],
                            },
                            {
                                "routeOffsetInMeters": 160934,
                                "travelTimeInSeconds": 7200,
                                "roadNumbers": ["I-94"],
                            },
                        ]
                    },
                }
            ]
        }
        captured_route_params = {}

        def _dispatch(url, params=None, **kwargs):
            if "calculateRoute" in url:
                captured_route_params.update(params or {})
                return route_resp
            return _mock_open_meteo_for_request(params)

        mock_get.side_effect = _dispatch

        payload = {
            "origin": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"},
            "destination": {"lat": 43.0389, "lon": -87.9065, "label": "Milwaukee, WI"},
            "departure_time": "2026-12-14T18:00:00Z",
            "cargo_load_weight_lb": 32000,
            "checkpoint_interval_miles": 25,
        }
        response = self.client.post(
            reverse("analyze-routes"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data["gross_weight_applied"])
        self.assertIsNone(data["gross_vehicle_weight_lb"])
        self.assertEqual(data["routes"][0]["name"], "Primary Route (via I-94)")
        self.assertEqual(data["routes"][0]["safety_status"], "SAFE")
        self.assertEqual(data["recommendation_status"], "RECOMMENDED")
        self.assertNotIn("heatmap", data)
        self.assertIn("heatmap", data["routes"][0])
        self.assertEqual(len(data["routes"][0]["heatmap"]["frames"]), 49)

        self.assertEqual(captured_route_params["travelMode"], "truck")
        self.assertEqual(captured_route_params["maxAlternatives"], 2)
        self.assertNotIn("vehicleWeight", captured_route_params)

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_analyze_sends_converted_kg_when_gross_weight_provided(self, mock_get):
        route_resp = MagicMock(ok=True, status_code=200)
        route_resp.json.return_value = {
            "routes": [
                {
                    "summary": {"lengthInMeters": 16093, "travelTimeInSeconds": 900},
                    "legs": [{"points": [{"latitude": 41.8, "longitude": -87.6}, {"latitude": 41.9, "longitude": -87.7}]}],
                }
            ]
        }
        captured_route_params = {}

        def _dispatch(url, params=None, **kwargs):
            if "calculateRoute" in url:
                captured_route_params.update(params or {})
                return route_resp
            return _mock_open_meteo_for_request(params)

        mock_get.side_effect = _dispatch

        payload = {
            "origin": {"lat": 41.8, "lon": -87.6},
            "destination": {"lat": 41.9, "lon": -87.7},
            "departure_time": "2026-12-14T18:00:00Z",
            "cargo_load_weight_lb": 35000,
            "gross_vehicle_weight_lb": 70000,
            "checkpoint_interval_miles": 10,
        }
        response = self.client.post(
            reverse("analyze-routes"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured_route_params["vehicleWeight"], round(70000 * 0.45359237))
        self.assertTrue(response.json()["gross_weight_applied"])

    def test_rejects_gross_weight_less_than_cargo_weight(self):
        payload = {
            "origin": {"lat": 41.8, "lon": -87.6},
            "destination": {"lat": 41.9, "lon": -87.7},
            "departure_time": "2026-12-14T18:00:00Z",
            "cargo_load_weight_lb": 40000,
            "gross_vehicle_weight_lb": 35000,
        }
        response = self.client.post(
            reverse("analyze-routes"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)


class CheckpointSamplingTests(TestCase):
    def test_checkpoints_conserve_total_mileage_and_interpolate_etas(self):
        route = {
            "total_miles": 60.0,
            "total_meters": 60.0 * 1609.344,
            "travel_time_seconds": 3600,
            "points": [
                {"lat": 41.0, "lon": -88.0},
                {"lat": 41.868, "lon": -88.0},
            ],
            "guidance_offsets": [
                {"offset_meters": 0.0, "travel_time_seconds": 0.0},
                {"offset_meters": 30.0 * 1609.344, "travel_time_seconds": 1200.0},
                {"offset_meters": 60.0 * 1609.344, "travel_time_seconds": 3600.0},
            ],
        }
        depart = datetime(2026, 12, 14, 18, 0, 0, tzinfo=timezone.utc)
        cps = sample_route_checkpoints(route, interval_miles=25, departure_dt=depart)

        # Markers: 0, 25, 50, 60
        self.assertEqual([c["mile_marker"] for c in cps], [0.0, 25.0, 50.0, 60.0])
        self.assertAlmostEqual(sum(c["segment_miles"] for c in cps), 60.0, places=3)
        self.assertEqual(cps[0]["segment_start_mile"], 0.0)
        self.assertEqual(cps[0]["segment_end_mile"], 12.5)
        self.assertEqual(cps[1]["segment_start_mile"], 12.5)
        self.assertEqual(cps[1]["segment_end_mile"], 37.5)
        self.assertEqual(cps[-1]["segment_start_mile"], 55.0)
        self.assertEqual(cps[-1]["segment_end_mile"], 60.0)
        self.assertEqual(cps[0]["eta_utc"], "2026-12-14T18:00:00Z")
        self.assertEqual(cps[-1]["eta_utc"], "2026-12-14T19:00:00Z")
        # 25 miles should be 25/30 * 1200 = 1000s => 18:16:40Z
        self.assertEqual(cps[1]["elapsed_seconds"], 1000)


class WeatherBatchTests(TestCase):
    @patch("routing.services.weather.requests.get")
    def test_open_meteo_converts_fallback_metric_units_and_validates_horizon(self, mock_get):
        mock_resp = MagicMock(ok=True, status_code=200)
        mock_resp.json.return_value = {
            "hourly_units": {
                "wind_speed_10m": "km/h",
                "rain": "mm",
                "snowfall": "cm",
                "precipitation": "mm",
            },
            "hourly": {
                "time": ["2026-12-14T18:00", "2026-12-14T19:00"],
                "wind_speed_10m": [100.0, None],
                "rain": [25.4, 0.0],
                "snowfall": [2.54, 0.0],
                "precipitation": [25.4, 0.0],
                "temperature_2m": [32.0, 31.0],
            },
        }
        mock_get.return_value = mock_resp

        forecasts = fetch_open_meteo_batch([(41.8, -87.6)])
        self.assertEqual(len(forecasts), 1)
        loc = forecasts[0]

        matched = match_checkpoint_weather("2026-12-14T18:10:00Z", loc)
        self.assertTrue(matched["weather_available"])
        self.assertAlmostEqual(matched["wind_mph"], 62.14, places=1)
        self.assertAlmostEqual(matched["rain_in_hr"], 1.0, places=3)
        self.assertAlmostEqual(matched["snow_in_hr"], 1.0, places=3)

        # Missing null hour must report weather_available=False
        missing_slot = match_checkpoint_weather("2026-12-14T19:00:00Z", loc)
        self.assertFalse(missing_slot["weather_available"])

        # Beyond horizon must report weather_available=False
        beyond = match_checkpoint_weather("2026-12-14T22:00:00Z", loc)
        self.assertFalse(beyond["weather_available"])

        # Departure outside forecast window raises ForecastCoverageError
        with self.assertRaises(ForecastCoverageError):
            validate_departure_against_forecast(
                datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc),
                loc,
            )


class RiskEngineAndRecommendationTests(TestCase):
    def _cp(self, wind=10.0, rain=0.0, snow=0.0, seg=25.0, available=True):
        if not available:
            return {
                "weather_available": False,
                "segment_miles": seg,
                "unavailable_reason": "Beyond horizon",
            }
        return {
            "weather_available": True,
            "segment_miles": seg,
            "wind_mph": wind,
            "rain_in_hr": rain,
            "snow_in_hr": snow,
        }

    def test_wind_rain_snow_and_load_thresholds(self):
        # Wind 45-54 + load > 30,000 => No Travel
        r1 = evaluate_checkpoint_risk(self._cp(wind=48.0), cargo_load_weight_lb=30001)
        self.assertEqual(r1["risk_status"], "No Travel")

        # Wind 45-54 + load <= 30,000 => Severe
        r2 = evaluate_checkpoint_risk(self._cp(wind=48.0), cargo_load_weight_lb=30000)
        self.assertEqual(r2["risk_status"], "Severe")

        # Wind 35-44 + load > 40,000 => Severe
        r3 = evaluate_checkpoint_risk(self._cp(wind=38.0), cargo_load_weight_lb=41000)
        self.assertEqual(r3["risk_status"], "Severe")

        # Wind 35-44 + load <= 40,000 => High
        r4 = evaluate_checkpoint_risk(self._cp(wind=38.0), cargo_load_weight_lb=40000)
        self.assertEqual(r4["risk_status"], "High")

        # Wind >= 55 => No Travel for any load
        r5 = evaluate_checkpoint_risk(self._cp(wind=55.0), cargo_load_weight_lb=5000)
        self.assertEqual(r5["risk_status"], "No Travel")

        # Rain boundaries
        self.assertEqual(evaluate_checkpoint_risk(self._cp(rain=0.09), 10000)["risk_status"], "Low")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(rain=0.25), 10000)["risk_status"], "Moderate")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(rain=0.50), 10000)["risk_status"], "High")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(rain=1.00), 10000)["risk_status"], "Severe")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(rain=1.01), 10000)["risk_status"], "No Travel")

        # Snow boundaries
        self.assertEqual(evaluate_checkpoint_risk(self._cp(snow=0.49), 10000)["risk_status"], "Low")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(snow=1.0), 10000)["risk_status"], "Moderate")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(snow=2.0), 10000)["risk_status"], "High")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(snow=3.0), 10000)["risk_status"], "Severe")
        self.assertEqual(evaluate_checkpoint_risk(self._cp(snow=3.1), 10000)["risk_status"], "No Travel")

    def test_route_priority_fewest_severe_then_high_then_avg_risk_then_time(self):
        # Route A: faster, but 10 Severe miles
        ra = summarize_route_risk(
            {"route_id": "route-1", "name": "R1", "total_miles": 100.0, "travel_time_seconds": 3000},
            [
                evaluate_checkpoint_risk(self._cp(wind=46.0, seg=10.0), 10000),
                evaluate_checkpoint_risk(self._cp(wind=10.0, seg=90.0), 10000),
            ],
        )
        # Route B: 0 Severe miles, 30 High miles
        rb = summarize_route_risk(
            {"route_id": "route-2", "name": "R2", "total_miles": 100.0, "travel_time_seconds": 3600},
            [
                evaluate_checkpoint_risk(self._cp(wind=36.0, seg=30.0), 10000),
                evaluate_checkpoint_risk(self._cp(wind=10.0, seg=70.0), 10000),
            ],
        )
        # Route C: 0 Severe miles, 15 High miles, longer time => MUST WIN
        rc = summarize_route_risk(
            {"route_id": "route-3", "name": "R3", "total_miles": 100.0, "travel_time_seconds": 4500},
            [
                evaluate_checkpoint_risk(self._cp(wind=36.0, seg=15.0), 10000),
                evaluate_checkpoint_risk(self._cp(wind=10.0, seg=85.0), 10000),
            ],
        )
        result = select_recommended_route([ra, rb, rc])
        self.assertEqual(result["recommendation_status"], "RECOMMENDED")
        self.assertEqual(result["recommended_route_id"], "route-3")
        self.assertEqual(rc["safety_status"], "CAUTION")

    def test_prefers_complete_coverage_and_marks_provisional_when_all_incomplete(self):
        # Incomplete route has lower severe_miles, complete route has 10 severe_miles
        incomplete_better_metrics = summarize_route_risk(
            {"route_id": "route-1", "name": "Incomplete", "total_miles": 100.0, "travel_time_seconds": 3000},
            [
                evaluate_checkpoint_risk(self._cp(wind=10.0, seg=60.0), 10000),
                evaluate_checkpoint_risk(self._cp(seg=40.0, available=False), 10000),
            ],
        )
        complete_route = summarize_route_risk(
            {"route_id": "route-2", "name": "Complete", "total_miles": 100.0, "travel_time_seconds": 4000},
            [
                evaluate_checkpoint_risk(self._cp(wind=46.0, seg=10.0), 10000),
                evaluate_checkpoint_risk(self._cp(wind=10.0, seg=90.0), 10000),
            ],
        )
        self.assertEqual(incomplete_better_metrics["safety_status"], "CAUTION")
        self.assertFalse(incomplete_better_metrics["forecast_coverage_complete"])

        res_complete = select_recommended_route([incomplete_better_metrics, complete_route])
        self.assertEqual(res_complete["recommended_route_id"], "route-2")
        self.assertFalse(res_complete["is_provisional"])

        # When only incomplete navigable routes exist => provisional recommendation
        res_prov = select_recommended_route([incomplete_better_metrics])
        self.assertEqual(res_prov["recommendation_status"], "PROVISIONAL_RECOMMENDATION")
        self.assertTrue(res_prov["is_provisional"])
        self.assertIn("40.0", res_prov["recommendation_reason"])

    def test_all_routes_no_travel_returns_no_recommendation(self):
        r1 = summarize_route_risk(
            {"route_id": "route-1", "name": "R1", "total_miles": 50.0, "travel_time_seconds": 2000},
            [evaluate_checkpoint_risk(self._cp(wind=60.0, seg=50.0), 10000)],
        )
        r2 = summarize_route_risk(
            {"route_id": "route-2", "name": "R2", "total_miles": 50.0, "travel_time_seconds": 2500},
            [evaluate_checkpoint_risk(self._cp(rain=1.2, seg=50.0), 10000)],
        )
        res = select_recommended_route([r1, r2])
        self.assertEqual(res["recommendation_status"], "ALL_ROUTES_UNSAFE")
        self.assertIsNone(res["recommended_route_id"])
        self.assertEqual(r1["safety_status"], "NO_TRAVEL")
        self.assertEqual(r2["safety_status"], "NO_TRAVEL")


class HeatmapTests(TestCase):
    def test_adaptive_corridor_sampling_scales_along_long_route(self):
        long_route = {
            "points": [
                {"lat": 41.8781, "lon": -87.6298},   # Chicago
                {"lat": 41.2565, "lon": -95.9345},   # Omaha
                {"lat": 39.7392, "lon": -104.9903},  # Denver (~1,000 miles)
            ]
        }
        coords = build_route_corridor_points(long_route)
        # 14 spine points * up to 3 lateral points => <= 42 points, >= 20 points
        self.assertGreaterEqual(len(coords), 20)
        self.assertLessEqual(len(coords), 42)
        # Every sample stays within reasonable corridor latitude range (no far corner points)
        for lat, _ in coords:
            self.assertGreaterEqual(lat, 39.0)
            self.assertLessEqual(lat, 42.5)

    def test_48h_heatmap_preserves_risk_status_and_handles_partial_and_missing_hours(self):
        depart = datetime(2026, 12, 14, 18, 25, tzinfo=timezone.utc)
        h0 = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)
        h1 = datetime(2026, 12, 14, 19, 0, tzinfo=timezone.utc)

        c1 = (41.0, -88.0)
        c2 = (42.0, -87.0)
        forecast_lookup = {
            c1: {
                "by_hour": {
                    h0: {"wind_mph": 15.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
                    h1: {"wind_mph": 48.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
                }
            },
            c2: {
                "by_hour": {
                    h0: {"wind_mph": 20.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
                    # h1 missing for c2 -> partial coverage at +1h, must NOT default to Low
                }
            },
        }

        heatmap = build_48h_heatmap_frames(
            corridor_coords=[c1, c2],
            forecast_lookup=forecast_lookup,
            departure_dt=depart,
            cargo_load_weight_lb=35000,
        )
        self.assertEqual(heatmap["reference_time_utc"], "2026-12-14T18:00:00Z")
        self.assertEqual(len(heatmap["frames"]), 49)

        # +0h: both valid Low
        f0 = heatmap["frames"][0]
        self.assertTrue(f0["available"])
        self.assertFalse(f0["partial"])
        self.assertEqual(f0["valid_count"], 2)
        self.assertEqual(f0["points"][0]["risk_status"], "Low")

        # +1h: c1 valid No Travel (48 mph + 35k lb), c2 missing => partial=True, 1 valid point
        f1 = heatmap["frames"][1]
        self.assertTrue(f1["available"])
        self.assertTrue(f1["partial"])
        self.assertEqual(f1["valid_count"], 1)
        self.assertEqual(f1["unavailable_count"], 1)
        self.assertEqual(f1["points"][0]["risk_status"], "No Travel")
        self.assertEqual(f1["points"][0]["risk_score"], 5)

        # +2h..+48h: all missing => available=False, empty points
        f2 = heatmap["frames"][2]
        self.assertFalse(f2["available"])
        self.assertEqual(f2["points"], [])
        self.assertEqual(f2["unavailable_count"], 2)


class TimezoneHandlingTests(TestCase):
    def _mock_route_payload(self):
        resp = MagicMock(ok=True, status_code=200)
        resp.json.return_value = {
            "routes": [
                {
                    "summary": {
                        "lengthInMeters": 160934,
                        "travelTimeInSeconds": 7200,
                    },
                    "legs": [
                        {
                            "points": [
                                {"latitude": 41.8781, "longitude": -87.6298},
                                {"latitude": 43.0389, "longitude": -87.9065},
                            ]
                        }
                    ],
                }
            ]
        }
        return resp

    def _mock_open_meteo_dec15(self, count: int):
        item = {
            "timezone": "America/Chicago",
            "hourly_units": {
                "wind_speed_10m": "mph",
                "rain": "inch",
                "snowfall": "inch",
                "precipitation": "inch",
            },
            "hourly": {
                "time": [
                    "2026-12-15T12:00",
                    "2026-12-15T13:00",
                    "2026-12-15T14:00",
                    "2026-12-15T15:00",
                    "2026-12-15T16:00",
                ],
                "wind_speed_10m": [10.0, 12.0, 18.0, 14.0, 15.0],
                "rain": [0.0, 0.0, 0.0, 0.0, 0.0],
                "snowfall": [0.0, 0.0, 0.0, 0.0, 0.0],
                "precipitation": [0.0, 0.0, 0.0, 0.0, 0.0],
                "temperature_2m": [28.0, 29.0, 30.0, 31.0, 32.0],
            },
        }
        resp = MagicMock(ok=True, status_code=200)
        resp.json.return_value = item if count == 1 else [item for _ in range(count)]
        return resp

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_chicago_naive_0800_departure_converts_to_1400_utc_dec15(self, mock_get):
        captured_depart_at = None

        def _dispatch(url, params=None, **kwargs):
            nonlocal captured_depart_at
            if "/search/2/search/" in url:
                resp = MagicMock(ok=True, status_code=200)
                if "Chicago" in url:
                    resp.json.return_value = {
                        "results": [
                            {
                                "position": {"lat": 41.8781, "lon": -87.6298},
                                "address": {"freeformAddress": "Chicago, IL"},
                                "timeZone": {"ianaId": "America/Chicago"},
                            }
                        ]
                    }
                else:
                    resp.json.return_value = {
                        "results": [
                            {
                                "position": {"lat": 43.0389, "lon": -87.9065},
                                "address": {"freeformAddress": "Milwaukee, WI"},
                                "timeZone": {"ianaId": "America/Chicago"},
                            }
                        ]
                    }
                return resp
            if "calculateRoute" in url:
                captured_depart_at = (params or {}).get("departAt")
                return self._mock_route_payload()
            count = len((params or {}).get("latitude", "").split(","))
            return self._mock_open_meteo_dec15(count)

        mock_get.side_effect = _dispatch

        payload = {
            "origin": "Chicago, IL",
            "destination": "Milwaukee, WI",
            "departure_time": "2026-12-15T08:00",
            "cargo_load_weight_lb": 30000,
            "checkpoint_interval_miles": 50,
        }
        response = self.client.post(
            reverse("analyze-routes"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["origin_timezone"], "America/Chicago")
        self.assertEqual(data["departure_time_utc"], "2026-12-15T14:00:00Z")
        self.assertEqual(captured_depart_at, "2026-12-15T14:00:00Z")
        first_cp = data["routes"][0]["checkpoints"][0]
        self.assertEqual(first_cp["eta_utc"], "2026-12-15T14:00:00Z")
        self.assertEqual(first_cp["forecast_time_utc"], "2026-12-15T14:00:00Z")
        self.assertEqual(first_cp["wind_mph"], 18.0)

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_coordinates_only_origin_resolves_timezone_and_preserves_explicit_offset(self, mock_get):
        captured_depart_at = None

        def _dispatch(url, params=None, **kwargs):
            nonlocal captured_depart_at
            if "calculateRoute" in url:
                captured_depart_at = (params or {}).get("departAt")
                return self._mock_route_payload()
            if (params or {}).get("timezone") == "auto":
                resp = MagicMock(ok=True, status_code=200)
                resp.json.return_value = {"timezone": "America/Chicago"}
                return resp
            count = len((params or {}).get("latitude", "").split(","))
            return self._mock_open_meteo_dec15(count)

        mock_get.side_effect = _dispatch

        # Naive time with coordinates-only origin (no timezone field supplied)
        naive_payload = {
            "origin": {"lat": 41.8781, "lon": -87.6298},
            "destination": {"lat": 43.0389, "lon": -87.9065},
            "departure_time": "2026-12-15T08:00",
            "cargo_load_weight_lb": 25000,
            "checkpoint_interval_miles": 50,
        }
        res_naive = self.client.post(
            reverse("analyze-routes"),
            data=naive_payload,
            content_type="application/json",
        )
        self.assertEqual(res_naive.status_code, 200)
        self.assertEqual(res_naive.json()["origin_timezone"], "America/Chicago")
        self.assertEqual(res_naive.json()["departure_time_utc"], "2026-12-15T14:00:00Z")
        self.assertEqual(captured_depart_at, "2026-12-15T14:00:00Z")

        # Explicitly timezone-aware timestamp (-05:00) must NOT be overridden by America/Chicago
        aware_payload = {
            **naive_payload,
            "departure_time": "2026-12-15T08:00:00-05:00",
        }
        res_aware = self.client.post(
            reverse("analyze-routes"),
            data=aware_payload,
            content_type="application/json",
        )
        self.assertEqual(res_aware.status_code, 200)
        self.assertEqual(res_aware.json()["departure_time_utc"], "2026-12-15T13:00:00Z")
        self.assertEqual(captured_depart_at, "2026-12-15T13:00:00Z")


class ForecastCoverageViewTests(TestCase):
    def _mock_open_meteo_window(self, count: int, times: list[str], wind_val: float = 12.0):
        item = {
            "timezone": "America/Chicago",
            "hourly_units": {
                "wind_speed_10m": "mph",
                "rain": "inch",
                "snowfall": "inch",
                "precipitation": "inch",
            },
            "hourly": {
                "time": times,
                "wind_speed_10m": [wind_val for _ in times],
                "rain": [0.0 for _ in times],
                "snowfall": [0.0 for _ in times],
                "precipitation": [0.0 for _ in times],
                "temperature_2m": [35.0 for _ in times],
            },
        }
        resp = MagicMock(ok=True, status_code=200)
        resp.json.return_value = item if count == 1 else [item for _ in range(count)]
        return resp

    def _mock_4h_route(self):
        resp = MagicMock(ok=True, status_code=200)
        resp.json.return_value = {
            "routes": [
                {
                    "summary": {
                        "lengthInMeters": 160934,  # 100 miles
                        "travelTimeInSeconds": 14400,  # 4 hours
                    },
                    "legs": [
                        {
                            "points": [
                                {"latitude": 41.8781, "longitude": -87.6298},
                                {"latitude": 43.0389, "longitude": -87.9065},
                            ]
                        }
                    ],
                }
            ]
        }
        return resp

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_departure_within_forecast_coverage_succeeds(self, mock_get):
        times = ["2026-12-14T18:00", "2026-12-14T20:00", "2026-12-14T22:00"]

        def _dispatch(url, params=None, **kwargs):
            if "calculateRoute" in url:
                return self._mock_4h_route()
            if (params or {}).get("timezone") == "auto":
                r = MagicMock(ok=True, status_code=200)
                r.json.return_value = {"timezone": "America/Chicago"}
                return r
            count = len((params or {}).get("latitude", "").split(","))
            return self._mock_open_meteo_window(count, times)

        mock_get.side_effect = _dispatch
        payload = {
            "origin": {"lat": 41.8781, "lon": -87.6298, "timezone": "America/Chicago"},
            "destination": {"lat": 43.0389, "lon": -87.9065, "timezone": "America/Chicago"},
            "departure_time": "2026-12-14T12:00",  # 18:00 UTC
            "cargo_load_weight_lb": 20000,
            "checkpoint_interval_miles": 50,
        }
        res = self.client.post(reverse("analyze-routes"), data=payload, content_type="application/json")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["routes"][0]["forecast_coverage_complete"])
        self.assertEqual(data["routes"][0]["safety_status"], "SAFE")

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_departure_beyond_forecast_coverage_fails_before_route_analysis(self, mock_get):
        times = ["2026-12-14T00:00", "2026-12-29T23:00"]
        tomtom_routing_called = False

        def _dispatch(url, params=None, **kwargs):
            nonlocal tomtom_routing_called
            if "calculateRoute" in url:
                tomtom_routing_called = True
                return self._mock_4h_route()
            count = len((params or {}).get("latitude", "").split(","))
            return self._mock_open_meteo_window(count, times)

        mock_get.side_effect = _dispatch
        payload = {
            "origin": {"lat": 41.8781, "lon": -87.6298, "timezone": "America/Chicago"},
            "destination": {"lat": 43.0389, "lon": -87.9065, "timezone": "America/Chicago"},
            "departure_time": "2027-01-17T02:00:00Z",
            "cargo_load_weight_lb": 20000,
            "checkpoint_interval_miles": 50,
        }
        res = self.client.post(reverse("analyze-routes"), data=payload, content_type="application/json")
        self.assertEqual(res.status_code, 400)
        self.assertFalse(tomtom_routing_called)
        detail = res.json()["detail"]
        self.assertIn("forecast window", detail)
        self.assertIn("2026-12-29T23:00:00Z", detail)

    @override_settings(TOMTOM_API_KEY="test-key")
    @patch("requests.get")
    def test_partial_checkpoint_coverage_preserves_unavailable_without_zero_fallback(self, mock_get):
        # Coverage ends at 23:00 UTC, while 4h trip starting at 22:00 UTC reaches 02:00 UTC next day.
        times = ["2026-12-29T22:00", "2026-12-29T23:00"]

        def _dispatch(url, params=None, **kwargs):
            if "calculateRoute" in url:
                return self._mock_4h_route()
            count = len((params or {}).get("latitude", "").split(","))
            return self._mock_open_meteo_window(count, times, wind_val=14.0)

        mock_get.side_effect = _dispatch
        payload = {
            "origin": {"lat": 41.8781, "lon": -87.6298, "timezone": "America/Chicago"},
            "destination": {"lat": 43.0389, "lon": -87.9065, "timezone": "America/Chicago"},
            "departure_time": "2026-12-29T22:00:00Z",
            "cargo_load_weight_lb": 20000,
            "checkpoint_interval_miles": 50,
        }
        res = self.client.post(reverse("analyze-routes"), data=payload, content_type="application/json")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        route = data["routes"][0]
        self.assertEqual(data["recommendation_status"], "PROVISIONAL_RECOMMENDATION")
        self.assertTrue(data["is_provisional"])
        self.assertFalse(route["forecast_coverage_complete"])
        self.assertEqual(route["safety_status"], "CAUTION")
        self.assertGreater(route["uncovered_miles"], 0.0)

        # Checkpoint 0 (22:00Z) has weather; checkpoints 1 (00:00Z) & 2 (02:00Z) are UNAVAILABLE.
        cps = route["checkpoints"]
        self.assertTrue(cps[0]["weather_available"])
        self.assertEqual(cps[0]["risk_status"], "Low")
        self.assertFalse(cps[1]["weather_available"])
        self.assertEqual(cps[1]["risk_status"], "UNAVAILABLE")
        self.assertIsNone(cps[1]["risk_score"])
        self.assertFalse(cps[2]["weather_available"])
        self.assertEqual(cps[2]["risk_status"], "UNAVAILABLE")
        self.assertIsNone(cps[2]["risk_score"])


class DeploymentSettingsTests(TestCase):
    def test_production_mode_requires_non_default_secret_key(self):
        with self.assertRaises(ImproperlyConfigured):
            _resolve_secret_key(debug=False, raw_secret="")
        with self.assertRaises(ImproperlyConfigured):
            _resolve_secret_key(debug=False, raw_secret="dev-only-change-me-in-production")

        self.assertEqual(
            _resolve_secret_key(debug=False, raw_secret="a-strong-unique-prod-key"),
            "a-strong-unique-prod-key",
        )
        self.assertEqual(
            _resolve_secret_key(debug=True, raw_secret=""),
            "dev-only-change-me-in-production",
        )

    def test_stateless_drf_auth_static_root_and_csv_parsing(self):
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"], [])
        self.assertEqual(Path(settings.STATIC_ROOT).name, "staticfiles")
        self.assertEqual(
            _split_csv("https://app.example.com, https://api.example.com", []),
            ["https://app.example.com", "https://api.example.com"],
        )
        self.assertEqual(_split_csv("", []), [])
