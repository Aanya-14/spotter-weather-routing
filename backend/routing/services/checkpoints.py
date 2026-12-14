"""Checkpoint sampling along route geometry and ETA interpolation."""

import math
from datetime import datetime, timedelta, timezone

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in miles between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_MILES * c


def interpolate_eta_seconds(
    mile_marker: float,
    total_miles: float,
    total_meters: float,
    travel_time_seconds: int,
    guidance_offsets: list[dict],
) -> float:
    """Estimate elapsed travel time in seconds at a given mile marker."""
    if mile_marker <= 0 or total_miles <= 0:
        return 0.0
    if mile_marker >= total_miles:
        return float(travel_time_seconds)

    target_meters = mile_marker * METERS_PER_MILE

    if len(guidance_offsets) >= 2:
        points = list(guidance_offsets)
        if points[0]["offset_meters"] > 0:
            points.insert(0, {"offset_meters": 0.0, "travel_time_seconds": 0.0})
        if total_meters > points[-1]["offset_meters"]:
            points.append(
                {
                    "offset_meters": float(total_meters),
                    "travel_time_seconds": float(travel_time_seconds),
                }
            )

        for idx in range(len(points) - 1):
            p0 = points[idx]
            p1 = points[idx + 1]
            if p0["offset_meters"] <= target_meters <= p1["offset_meters"]:
                span = p1["offset_meters"] - p0["offset_meters"]
                if span <= 0:
                    return float(p0["travel_time_seconds"])
                fraction = (target_meters - p0["offset_meters"]) / span
                return float(
                    p0["travel_time_seconds"]
                    + fraction * (p1["travel_time_seconds"] - p0["travel_time_seconds"])
                )

    return (mile_marker / total_miles) * float(travel_time_seconds)


def sample_route_checkpoints(
    route: dict,
    interval_miles: int,
    departure_dt: datetime,
) -> list[dict]:
    """Sample checkpoints every ``interval_miles`` (plus origin and destination).

    Assigns each checkpoint a midpoint-partitioned ``segment_miles`` value so
    ``sum(cp['segment_miles']) == route['total_miles']`` exactly.
    """
    points = route.get("points") or []
    if not points:
        return []

    total_miles = float(route.get("total_miles", 0.0))
    total_meters = float(route.get("total_meters", total_miles * METERS_PER_MILE))
    travel_time_seconds = int(route.get("travel_time_seconds", 0))
    guidance_offsets = route.get("guidance_offsets") or []
    depart_utc = departure_dt.astimezone(timezone.utc)

    # Compute raw cumulative distance along polyline vertices.
    cum_raw = [0.0]
    for i in range(1, len(points)):
        seg = haversine_miles(
            points[i - 1]["lat"],
            points[i - 1]["lon"],
            points[i]["lat"],
            points[i]["lon"],
        )
        cum_raw.append(cum_raw[-1] + seg)

    raw_total = cum_raw[-1]
    if total_miles <= 0:
        total_miles = round(raw_total, 2)

    scale = (total_miles / raw_total) if raw_total > 0 else 1.0
    cum_miles = [d * scale for d in cum_raw]

    # Build target mile markers: 0, interval, 2*interval, ..., total_miles.
    targets = [0.0]
    next_marker = float(interval_miles)
    while next_marker < total_miles - 0.25:
        targets.append(next_marker)
        next_marker += float(interval_miles)
    if total_miles > 0:
        targets.append(total_miles)

    sampled = []
    pt_idx = 0
    for idx, target_mile in enumerate(targets):
        if target_mile == 0.0:
            lat, lon = points[0]["lat"], points[0]["lon"]
        elif target_mile >= total_miles:
            lat, lon = points[-1]["lat"], points[-1]["lon"]
        else:
            while pt_idx < len(cum_miles) - 2 and cum_miles[pt_idx + 1] < target_mile:
                pt_idx += 1
            d0 = cum_miles[pt_idx]
            d1 = cum_miles[pt_idx + 1]
            span = d1 - d0
            frac = ((target_mile - d0) / span) if span > 0 else 0.0
            lat = points[pt_idx]["lat"] + frac * (
                points[pt_idx + 1]["lat"] - points[pt_idx]["lat"]
            )
            lon = points[pt_idx]["lon"] + frac * (
                points[pt_idx + 1]["lon"] - points[pt_idx]["lon"]
            )

        elapsed_sec = interpolate_eta_seconds(
            mile_marker=target_mile,
            total_miles=total_miles,
            total_meters=total_meters,
            travel_time_seconds=travel_time_seconds,
            guidance_offsets=guidance_offsets,
        )
        eta_dt = depart_utc + timedelta(seconds=round(elapsed_sec))

        sampled.append(
            {
                "index": idx,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "mile_marker": round(target_mile, 2),
                "elapsed_seconds": round(elapsed_sec),
                "eta_utc": eta_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "is_origin": idx == 0,
                "is_destination": idx == len(targets) - 1,
            }
        )

    _assign_segment_miles(sampled, total_miles)
    return sampled


def _assign_segment_miles(checkpoints: list[dict], total_miles: float) -> None:
    """Partition total route mileage around each checkpoint using segment midpoints."""
    n = len(checkpoints)
    if n == 0:
        return
    if n == 1:
        end = round(max(0.0, total_miles), 4)
        checkpoints[0]["segment_start_mile"] = 0.0
        checkpoints[0]["segment_end_mile"] = end
        checkpoints[0]["segment_miles"] = end
        return

    for i in range(n):
        start_mile = (
            0.0
            if i == 0
            else (checkpoints[i - 1]["mile_marker"] + checkpoints[i]["mile_marker"]) / 2.0
        )
        end_mile = (
            total_miles
            if i == n - 1
            else (checkpoints[i]["mile_marker"] + checkpoints[i + 1]["mile_marker"]) / 2.0
        )
        start_clean = round(max(0.0, start_mile), 4)
        end_clean = round(max(start_clean, end_mile), 4)
        checkpoints[i]["segment_start_mile"] = start_clean
        checkpoints[i]["segment_end_mile"] = end_clean
        checkpoints[i]["segment_miles"] = round(max(0.0, end_mile - start_mile), 4)
