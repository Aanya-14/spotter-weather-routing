"""TomTom Routing API v1 wrapper for commercial truck routing with alternatives."""

from datetime import datetime, timezone

import requests
from django.conf import settings

from .exceptions import ConfigurationError, ExternalAPIError

LB_TO_KG = 0.45359237
METERS_PER_MILE = 1609.344


def _require_tomtom_key() -> str:
    key = settings.TOMTOM_API_KEY
    if not key or key == "your_tomtom_api_key_here":
        raise ConfigurationError(
            "TOMTOM_API_KEY is not configured in backend/.env."
        )
    return key


def fetch_truck_routes(
    origin: dict,
    destination: dict,
    departure_dt: datetime,
    gross_vehicle_weight_lb: float | None = None,
    max_alternatives: int = 2,
) -> list[dict]:
    """Fetch primary + up to 2 alternative commercial truck routes from TomTom.

    Args:
        origin: Dict containing ``lat``, ``lon``, and ``label``.
        destination: Dict containing ``lat``, ``lon``, and ``label``.
        departure_dt: Timezone-aware departure datetime.
        gross_vehicle_weight_lb: Optional total truck+cargo weight in pounds.
            When omitted, ``vehicleWeight`` is not sent and no tare weight is assumed.
        max_alternatives: Number of alternatives alongside primary (2 => up to 3 total routes).
    """
    key = _require_tomtom_key()

    depart_utc = departure_dt.astimezone(timezone.utc)
    depart_iso = depart_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    coords = f"{origin['lat']},{origin['lon']}:{destination['lat']},{destination['lon']}"
    url = f"{settings.TOMTOM_BASE_URL}/routing/1/calculateRoute/{coords}/json"

    params = {
        "key": key,
        "travelMode": "truck",
        "vehicleCommercial": "true",
        "departAt": depart_iso,
        "maxAlternatives": max_alternatives,
        "alternativeType": "anyRoute",
        "instructionsType": "text",
        "routeRepresentation": "polyline",
        "computeTravelTimeFor": "all",
    }

    gross_weight_kg = None
    if gross_vehicle_weight_lb is not None:
        gross_weight_kg = round(gross_vehicle_weight_lb * LB_TO_KG)
        if gross_weight_kg > 0:
            params["vehicleWeight"] = gross_weight_kg

    try:
        response = requests.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        raise ExternalAPIError(f"TomTom routing request failed: {exc}") from exc

    if not response.ok:
        raise ExternalAPIError(
            f"TomTom routing returned HTTP {response.status_code}: {response.text[:300]}"
        )

    raw_routes = response.json().get("routes", [])
    if not raw_routes:
        raise ExternalAPIError("TomTom routing returned no viable truck routes.")

    return [
        _normalize_route(
            raw_route=raw_route,
            index=idx,
            depart_utc=depart_utc,
            gross_weight_applied=(gross_weight_kg is not None and gross_weight_kg > 0),
            gross_weight_kg=gross_weight_kg,
        )
        for idx, raw_route in enumerate(raw_routes)
    ]


def _normalize_route(
    raw_route: dict,
    index: int,
    depart_utc: datetime,
    gross_weight_applied: bool,
    gross_weight_kg: int | None,
) -> dict:
    from datetime import timedelta

    summary = raw_route.get("summary", {})
    total_meters = float(summary.get("lengthInMeters", 0))
    total_miles = round(total_meters / METERS_PER_MILE, 2)
    travel_time_seconds = int(summary.get("travelTimeInSeconds", 0))

    computed_arrival = (depart_utc + timedelta(seconds=travel_time_seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    points = []
    for leg in raw_route.get("legs", []):
        for pt in leg.get("points", []):
            lat = pt.get("latitude")
            lon = pt.get("longitude")
            if lat is not None and lon is not None:
                points.append({"lat": float(lat), "lon": float(lon)})

    guidance_offsets = []
    road_hint = _extract_primary_road_hint(raw_route)
    instructions = (raw_route.get("guidance") or {}).get("instructions", [])
    for inst in instructions:
        offset = inst.get("routeOffsetInMeters")
        elapsed = inst.get("travelTimeInSeconds")
        if offset is not None and elapsed is not None:
            guidance_offsets.append(
                {
                    "offset_meters": float(offset),
                    "travel_time_seconds": float(elapsed),
                }
            )
    guidance_offsets.sort(key=lambda item: item["offset_meters"])

    base_label = "Primary Route" if index == 0 else f"Alternative {index}"
    name = f"{base_label} (via {road_hint})" if road_hint else base_label

    return {
        "route_id": f"route-{index + 1}",
        "name": name,
        "total_meters": total_meters,
        "total_miles": total_miles,
        "travel_time_seconds": travel_time_seconds,
        "traffic_delay_seconds": int(summary.get("trafficDelayInSeconds", 0)),
        "departure_time_utc": summary.get("departureTime") or depart_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "arrival_time_utc": summary.get("arrivalTime") or computed_arrival,
        "gross_weight_applied": gross_weight_applied,
        "gross_vehicle_weight_kg": gross_weight_kg,
        "points": points,
        "guidance_offsets": guidance_offsets,
    }


def _extract_primary_road_hint(raw_route: dict) -> str:
    """Pick a representative highway/road name from guidance instructions for UI labeling."""
    instructions = (raw_route.get("guidance") or {}).get("instructions", [])
    longest_road = ""
    best_span = -1
    for idx, inst in enumerate(instructions):
        roads = inst.get("roadNumbers") or []
        street = roads[0] if roads else (inst.get("street") or "")
        if not street:
            continue
        next_offset = (
            instructions[idx + 1].get("routeOffsetInMeters", 0)
            if idx + 1 < len(instructions)
            else raw_route.get("summary", {}).get("lengthInMeters", 0)
        )
        span = float(next_offset) - float(inst.get("routeOffsetInMeters", 0))
        if span > best_span:
            best_span = span
            longest_road = street
    return longest_road
