from datetime import timezone
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import AnalyzeRouteRequestSerializer
from .services.checkpoints import sample_route_checkpoints
from .services.exceptions import ServiceError
from .services.geocoding import geocode_search, resolve_location
from .services.heatmap import build_48h_heatmap_frames, build_route_corridor_points
from .services.risk_engine import (
    evaluate_checkpoint_risk,
    select_recommended_route,
    summarize_route_risk,
)
from .services.truck_routing import fetch_truck_routes
from .services.weather import (
    fetch_open_meteo_batch,
    match_checkpoint_weather,
    validate_departure_against_forecast,
)


class HealthView(APIView):
    """Basic health and API-configuration readiness check."""

    def get(self, request):
        tomtom_configured = bool(
            settings.TOMTOM_API_KEY
            and settings.TOMTOM_API_KEY != "your_tomtom_api_key_here"
        )
        payload = {
            "status": "ok",
            "tomtom_configured": tomtom_configured,
        }

        if request.query_params.get("check_external") == "1":
            payload["external"] = self._check_external_apis(tomtom_configured)

        return Response(payload, status=status.HTTP_200_OK)

    @staticmethod
    def _check_external_apis(tomtom_configured: bool) -> dict:
        results = {}
        try:
            resp = requests.get(
                settings.OPEN_METEO_BASE_URL,
                params={
                    "latitude": 41.8781,
                    "longitude": -87.6298,
                    "hourly": "wind_speed_10m",
                    "forecast_hours": 1,
                    "timezone": "UTC",
                },
                timeout=8,
            )
            results["open_meteo"] = {
                "reachable": resp.ok,
                "status_code": resp.status_code,
            }
        except requests.RequestException as exc:
            results["open_meteo"] = {"reachable": False, "error": str(exc)}

        if not tomtom_configured:
            results["tomtom"] = {"reachable": False, "error": "TOMTOM_API_KEY not configured"}
        else:
            try:
                resp = requests.get(
                    f"{settings.TOMTOM_BASE_URL}/search/2/geocode/Chicago.json",
                    params={"key": settings.TOMTOM_API_KEY, "limit": 1},
                    timeout=8,
                )
                results["tomtom"] = {
                    "reachable": resp.ok,
                    "status_code": resp.status_code,
                }
            except requests.RequestException as exc:
                results["tomtom"] = {"reachable": False, "error": str(exc)}

        return results


class GeocodeView(APIView):
    """Address/location autocomplete backed by TomTom Search API."""

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            return Response({"results": []}, status=status.HTTP_200_OK)

        try:
            limit = int(request.query_params.get("limit", 5))
        except ValueError:
            limit = 5
        limit = max(1, min(limit, 10))

        try:
            results = geocode_search(query, limit=limit)
        except ServiceError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)

        return Response({"results": results}, status=status.HTTP_200_OK)


class AnalyzeRoutesView(APIView):
    """Generates up to 3 truck-compliant routes and analyzes weather risk."""

    def post(self, request):
        serializer = AnalyzeRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data

        try:
            origin = resolve_location(params["origin"])
            destination = resolve_location(params["destination"])
            origin_timezone = origin.get("timezone") or "UTC"

            raw_departure = params["departure_time"]
            if raw_departure.tzinfo is None:
                departure_dt_utc = raw_departure.replace(
                    tzinfo=ZoneInfo(origin_timezone)
                ).astimezone(timezone.utc)
            else:
                departure_dt_utc = raw_departure.astimezone(timezone.utc)

            # Validate departure against Open-Meteo's actual horizon before calling TomTom routing.
            origin_forecast = fetch_open_meteo_batch([(origin["lat"], origin["lon"])])[0]
            first_hour, last_hour = validate_departure_against_forecast(
                departure_dt_utc,
                origin_forecast,
                origin_timezone=origin_timezone,
            )

            routes = fetch_truck_routes(
                origin=origin,
                destination=destination,
                departure_dt=departure_dt_utc,
                gross_vehicle_weight_lb=params.get("gross_vehicle_weight_lb"),
            )

            interval = params["checkpoint_interval_miles"]
            cargo_weight = params["cargo_load_weight_lb"]

            sampled_by_route = [
                sample_route_checkpoints(
                    route=route,
                    interval_miles=interval,
                    departure_dt=departure_dt_utc,
                )
                for route in routes
            ]

            all_checkpoint_coords = [
                (cp["lat"], cp["lon"])
                for cps in sampled_by_route
                for cp in cps
            ]

            corridor_coords_by_route = [
                build_route_corridor_points(route)
                for route in routes
            ]
            unique_corridor_coords = list(
                dict.fromkeys(
                    coord
                    for route_coords in corridor_coords_by_route
                    for coord in route_coords
                )
            )

            forecasts = fetch_open_meteo_batch(
                all_checkpoint_coords + unique_corridor_coords
            )

            checkpoint_forecasts = forecasts[: len(all_checkpoint_coords)]
            corridor_forecasts = forecasts[len(all_checkpoint_coords) :]
            corridor_forecast_lookup = dict(
                zip(unique_corridor_coords, corridor_forecasts)
            )

            summarized_routes = []
            offset = 0
            for route, cps, route_corridor_coords in zip(
                routes, sampled_by_route, corridor_coords_by_route
            ):
                route_forecasts = checkpoint_forecasts[offset : offset + len(cps)]
                offset += len(cps)

                evaluated_cps = []
                for cp, loc_forecast in zip(cps, route_forecasts):
                    weather_data = match_checkpoint_weather(cp["eta_utc"], loc_forecast)
                    cp_with_weather = {**cp, **weather_data}
                    evaluated_cps.append(
                        evaluate_checkpoint_risk(cp_with_weather, cargo_weight)
                    )

                route_clean = {
                    key: val
                    for key, val in route.items()
                    if key != "guidance_offsets"
                }
                summarized = summarize_route_risk(route_clean, evaluated_cps)
                summarized["heatmap"] = build_48h_heatmap_frames(
                    corridor_coords=route_corridor_coords,
                    forecast_lookup=corridor_forecast_lookup,
                    departure_dt=departure_dt_utc,
                    cargo_load_weight_lb=cargo_weight,
                )
                summarized_routes.append(summarized)

            recommendation = select_recommended_route(summarized_routes)
        except ServiceError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)

        return Response(
            {
                "origin": origin,
                "destination": destination,
                "origin_timezone": origin_timezone,
                "departure_time_utc": departure_dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "forecast_window_utc": {
                    "start": first_hour.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "end": last_hour.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "cargo_load_weight_lb": cargo_weight,
                "gross_vehicle_weight_lb": params.get("gross_vehicle_weight_lb"),
                "gross_weight_applied": params.get("gross_vehicle_weight_lb") is not None,
                "checkpoint_interval_miles": interval,
                "recommendation_status": recommendation["recommendation_status"],
                "recommended_route_id": recommendation["recommended_route_id"],
                "is_provisional": recommendation["is_provisional"],
                "recommendation_reason": recommendation["recommendation_reason"],
                "routes": recommendation["routes"],
            },
            status=status.HTTP_200_OK,
        )
