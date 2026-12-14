"""Adaptive route-corridor weather sampling and 0–48-hour forecast frame builder."""

import math
from datetime import datetime, timedelta, timezone

from routing.services.checkpoints import haversine_miles
from routing.services.risk_engine import evaluate_checkpoint_risk

MILES_PER_LAT_DEG = 69.0


def build_route_corridor_points(
    route: dict,
    max_spine_samples: int = 14,
    min_step_miles: float = 25.0,
    corridor_half_width_miles: float = 22.0,
) -> list[tuple[float, float]]:
    """Sample points adaptively along and slightly beside a single route's geometry.

    Produces a ribbon of spine + lateral transect points (left, center, right)
    hugging the route corridor rather than an oversized bounding rectangle.
    """
    points = route.get("points") or []
    if not points:
        return []
    if len(points) == 1:
        return [(round(float(points[0]["lat"]), 4), round(float(points[0]["lon"]), 4))]

    cum_miles = [0.0]
    for i in range(1, len(points)):
        seg = haversine_miles(
            points[i - 1]["lat"],
            points[i - 1]["lon"],
            points[i]["lat"],
            points[i]["lon"],
        )
        cum_miles.append(cum_miles[-1] + seg)

    total_miles = cum_miles[-1]
    if total_miles <= 0:
        return [(round(float(points[0]["lat"]), 4), round(float(points[0]["lon"]), 4))]

    step_miles = max(min_step_miles, total_miles / max(1, max_spine_samples - 1))
    targets = [0.0]
    d = step_miles
    while d < total_miles - (step_miles * 0.35):
        targets.append(d)
        d += step_miles
    targets.append(total_miles)

    corridor_coords = []
    seen = set()
    pt_idx = 0

    for target in targets:
        while pt_idx < len(cum_miles) - 2 and cum_miles[pt_idx + 1] < target:
            pt_idx += 1

        p0 = points[pt_idx]
        p1 = points[min(pt_idx + 1, len(points) - 1)]
        span = cum_miles[min(pt_idx + 1, len(cum_miles) - 1)] - cum_miles[pt_idx]
        frac = ((target - cum_miles[pt_idx]) / span) if span > 0 else 0.0

        lat = float(p0["lat"]) + frac * (float(p1["lat"]) - float(p0["lat"]))
        lon = float(p0["lon"]) + frac * (float(p1["lon"]) - float(p0["lon"]))

        # Compute local perpendicular unit vector in miles.
        dlat_mi = (float(p1["lat"]) - float(p0["lat"])) * MILES_PER_LAT_DEG
        cos_lat = max(0.2, math.cos(math.radians(lat)))
        dlon_mi = (float(p1["lon"]) - float(p0["lon"])) * MILES_PER_LAT_DEG * cos_lat
        seg_len = math.hypot(dlat_mi, dlon_mi)

        if seg_len > 0:
            perp_lat_deg = (-dlon_mi / seg_len) * (corridor_half_width_miles / MILES_PER_LAT_DEG)
            perp_lon_deg = (dlat_mi / seg_len) * (
                corridor_half_width_miles / (MILES_PER_LAT_DEG * cos_lat)
            )
            offsets = [(0.0, 0.0), (perp_lat_deg, perp_lon_deg), (-perp_lat_deg, -perp_lon_deg)]
        else:
            offsets = [(0.0, 0.0)]

        for d_lat, d_lon in offsets:
            c_lat = round(max(-85.0, min(85.0, lat + d_lat)), 4)
            c_lon = round(max(-180.0, min(180.0, lon + d_lon)), 4)
            key = (round(c_lat, 2), round(c_lon, 2))
            if key not in seen:
                seen.add(key)
                corridor_coords.append((c_lat, c_lon))

    return corridor_coords


def build_48h_heatmap_frames(
    corridor_coords: list[tuple[float, float]],
    forecast_lookup: dict[tuple[float, float], dict],
    departure_dt: datetime,
    cargo_load_weight_lb: float,
    horizon_hours: int = 48,
) -> dict:
    """Build hourly 0..48h risk frames for a single route corridor.

    Evaluates each sample point independently so missing/null grid points are
    counted as unavailable rather than silently treated as Low risk or dropping
    valid neighboring points.
    """
    reference_hour_utc = departure_dt.astimezone(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )

    frames = []
    for offset_hr in range(horizon_hours + 1):
        target_dt = reference_hour_utc + timedelta(hours=offset_hr)
        target_iso = target_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        frame_points = []
        unavailable_count = 0

        for lat, lon in corridor_coords:
            loc_forecast = forecast_lookup.get((lat, lon))
            slot = ((loc_forecast or {}).get("by_hour") or {}).get(target_dt)
            if (
                slot is None
                or slot.get("wind_mph") is None
                or slot.get("rain_in_hr") is None
                or slot.get("snow_in_hr") is None
            ):
                unavailable_count += 1
                continue

            evaluated = evaluate_checkpoint_risk(
                {
                    "weather_available": True,
                    "wind_mph": slot["wind_mph"],
                    "rain_in_hr": slot["rain_in_hr"],
                    "snow_in_hr": slot["snow_in_hr"],
                },
                cargo_load_weight_lb=cargo_load_weight_lb,
            )
            frame_points.append(
                {
                    "lat": lat,
                    "lon": lon,
                    "risk_status": evaluated["risk_status"],
                    "risk_score": evaluated["risk_score"],
                    "wind_mph": round(slot["wind_mph"], 1),
                    "rain_in_hr": round(slot["rain_in_hr"], 2),
                    "snow_in_hr": round(slot["snow_in_hr"], 2),
                }
            )

        available = len(frame_points) > 0
        frames.append(
            {
                "hour_offset": offset_hr,
                "timestamp_utc": target_iso,
                "available": available,
                "partial": available and unavailable_count > 0,
                "valid_count": len(frame_points),
                "unavailable_count": unavailable_count,
                "points": frame_points,
            }
        )

    return {
        "reference_time_utc": reference_hour_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "horizon_hours": horizon_hours,
        "sample_count": len(corridor_coords),
        "frames": frames,
    }
