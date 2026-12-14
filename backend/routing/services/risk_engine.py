"""Checkpoint risk evaluation, distance-weighted route summary, and recommendation engine."""

from routing.thresholds import (
    LEVEL_TO_STATUS,
    RISK_LEVELS,
    apply_load_wind_rules,
    classify_rain,
    classify_snow,
    classify_wind,
)


def evaluate_checkpoint_risk(checkpoint: dict, cargo_load_weight_lb: float) -> dict:
    """Evaluate a checkpoint against wind, rain, snow, and cargo-load thresholds."""
    if not checkpoint.get("weather_available"):
        reason = checkpoint.get("unavailable_reason") or "Weather forecast unavailable."
        return {
            **checkpoint,
            "risk_status": "UNAVAILABLE",
            "risk_score": None,
            "triggered_by": [reason],
        }

    wind_mph = float(checkpoint["wind_mph"])
    rain_in_hr = float(checkpoint["rain_in_hr"])
    snow_in_hr = float(checkpoint["snow_in_hr"])

    base_wind_level = classify_wind(wind_mph)
    wind_level, load_note = apply_load_wind_rules(
        wind_mph=wind_mph,
        base_wind_level=base_wind_level,
        cargo_load_weight_lb=cargo_load_weight_lb,
    )
    rain_level = classify_rain(rain_in_hr)
    snow_level = classify_snow(snow_in_hr)

    overall_level = max(wind_level, rain_level, snow_level)
    overall_status = LEVEL_TO_STATUS[overall_level]

    triggered_by = []
    if wind_level == overall_level and wind_level > RISK_LEVELS["Low"]:
        if load_note:
            triggered_by.append(load_note)
        else:
            triggered_by.append(f"Wind {wind_mph:.1f} mph -> {LEVEL_TO_STATUS[wind_level]}")
    if rain_level == overall_level and rain_level > RISK_LEVELS["Low"]:
        triggered_by.append(f"Rain {rain_in_hr:.2f} in/hr -> {LEVEL_TO_STATUS[rain_level]}")
    if snow_level == overall_level and snow_level > RISK_LEVELS["Low"]:
        triggered_by.append(f"Snow {snow_in_hr:.2f} in/hr -> {LEVEL_TO_STATUS[snow_level]}")
    if not triggered_by:
        triggered_by.append("All hazards within Low thresholds")

    return {
        **checkpoint,
        "risk_status": overall_status,
        "risk_score": overall_level,
        "triggered_by": triggered_by,
    }


def summarize_route_risk(route: dict, evaluated_checkpoints: list[dict]) -> dict:
    """Aggregate checkpoint risks by segment mileage and assign route safety status."""
    miles_by_status = {
        "Low": 0.0,
        "Moderate": 0.0,
        "High": 0.0,
        "Severe": 0.0,
        "No Travel": 0.0,
        "UNAVAILABLE": 0.0,
    }
    weighted_risk_sum = 0.0
    covered_miles = 0.0
    has_unavailable = False

    for cp in evaluated_checkpoints:
        seg = float(cp.get("segment_miles", 0.0))
        status_label = cp["risk_status"]
        miles_by_status[status_label] = miles_by_status.get(status_label, 0.0) + seg
        if status_label == "UNAVAILABLE":
            has_unavailable = True
        else:
            covered_miles += seg
            weighted_risk_sum += float(cp["risk_score"]) * seg

    forecast_coverage_complete = (not has_unavailable) and len(evaluated_checkpoints) > 0
    average_risk = (
        round(weighted_risk_sum / covered_miles, 3) if covered_miles > 0 else None
    )

    no_travel_miles = round(miles_by_status["No Travel"], 2)
    severe_miles = round(miles_by_status["Severe"], 2)
    high_miles = round(miles_by_status["High"], 2)
    moderate_miles = round(miles_by_status["Moderate"], 2)
    low_miles = round(miles_by_status["Low"], 2)
    uncovered_miles = round(miles_by_status["UNAVAILABLE"], 2)

    # Route-level SAFE / CAUTION / NO_TRAVEL consistency with checkpoint levels.
    if no_travel_miles > 0 or any(cp["risk_status"] == "No Travel" for cp in evaluated_checkpoints):
        safety_status = "NO_TRAVEL"
    elif (
        not forecast_coverage_complete
        or severe_miles > 0
        or high_miles > 0
        or moderate_miles > 0
        or any(cp["risk_status"] in ("Moderate", "High", "Severe") for cp in evaluated_checkpoints)
    ):
        safety_status = "CAUTION"
    else:
        safety_status = "SAFE"

    return {
        **route,
        "safety_status": safety_status,
        "forecast_coverage_complete": forecast_coverage_complete,
        "covered_miles": round(covered_miles, 2),
        "uncovered_miles": uncovered_miles,
        "low_miles": low_miles,
        "moderate_miles": moderate_miles,
        "high_miles": high_miles,
        "severe_miles": severe_miles,
        "no_travel_miles": no_travel_miles,
        "average_risk": average_risk,
        "checkpoints": evaluated_checkpoints,
        "is_recommended": False,
        "is_provisional": False,
    }


def _route_priority_key(route: dict) -> tuple:
    """Strict lexicographic comparison within the same coverage category."""
    avg = route["average_risk"] if route["average_risk"] is not None else float("inf")
    return (
        route["severe_miles"],
        route["high_miles"],
        avg,
        route["travel_time_seconds"],
    )


def select_recommended_route(summarized_routes: list[dict]) -> dict:
    """Select the recommended route enforcing No Travel, coverage preference, and priority order."""
    navigable = [r for r in summarized_routes if r["safety_status"] != "NO_TRAVEL"]
    unsafe = [r for r in summarized_routes if r["safety_status"] == "NO_TRAVEL"]

    if not navigable:
        ordered = sorted(
            unsafe,
            key=lambda r: (r["no_travel_miles"], *_route_priority_key(r)),
        )
        return {
            "recommendation_status": "ALL_ROUTES_UNSAFE",
            "recommended_route_id": None,
            "is_provisional": False,
            "recommendation_reason": (
                "No Travel alert: every available truck route contains conditions exceeding "
                "safe travel thresholds. Delay departure until severe weather subsides."
            ),
            "routes": ordered,
        }

    complete = sorted(
        [r for r in navigable if r["forecast_coverage_complete"]],
        key=_route_priority_key,
    )
    incomplete = sorted(
        [r for r in navigable if not r["forecast_coverage_complete"]],
        key=_route_priority_key,
    )

    if complete:
        best = complete[0]
        rec_status = "RECOMMENDED"
        is_provisional = False
        reason = (
            f"{best['name']} is recommended with complete forecast coverage: "
            f"{best['severe_miles']:.1f} Severe mi, {best['high_miles']:.1f} High mi, "
            f"avg risk {best['average_risk']:.2f}, travel time {_format_duration(best['travel_time_seconds'])}."
        )
    else:
        best = incomplete[0]
        rec_status = "PROVISIONAL_RECOMMENDATION"
        is_provisional = True
        reason = (
            f"Provisional recommendation: {best['name']} ranks best among navigable routes, "
            f"but {best['uncovered_miles']:.1f} of {best['total_miles']:.1f} miles extend beyond "
            "available weather forecast coverage and are not weather-verified."
        )

    ordered = complete + incomplete + sorted(
        unsafe,
        key=lambda r: (r["no_travel_miles"], *_route_priority_key(r)),
    )
    for route in ordered:
        if route["route_id"] == best["route_id"]:
            route["is_recommended"] = True
            route["is_provisional"] = is_provisional

    return {
        "recommendation_status": rec_status,
        "recommended_route_id": best["route_id"],
        "is_provisional": is_provisional,
        "recommendation_reason": reason,
        "routes": ordered,
    }


def _format_duration(seconds: int) -> str:
    minutes = round(seconds / 60)
    hours, mins = divmod(minutes, 60)
    return f"{hours}h {mins}m" if hours else f"{mins}m"
