"""Assignment weather and cargo-load thresholds for truck route risk evaluation."""

RISK_LEVELS = {
    "Low": 1,
    "Moderate": 2,
    "High": 3,
    "Severe": 4,
    "No Travel": 5,
}

LEVEL_TO_STATUS = {score: label for label, score in RISK_LEVELS.items()}


def classify_wind(wind_mph: float) -> int:
    """Classify wind speed (mph) into risk level 1..5."""
    if wind_mph >= 55.0:
        return RISK_LEVELS["No Travel"]
    if wind_mph >= 45.0:
        return RISK_LEVELS["Severe"]
    if wind_mph >= 35.0:
        return RISK_LEVELS["High"]
    if wind_mph >= 25.0:
        return RISK_LEVELS["Moderate"]
    return RISK_LEVELS["Low"]


def classify_rain(rain_in_hr: float) -> int:
    """Classify liquid rainfall (inches/hour) into risk level 1..5."""
    if rain_in_hr > 1.00:
        return RISK_LEVELS["No Travel"]
    if rain_in_hr > 0.50:
        return RISK_LEVELS["Severe"]
    if rain_in_hr > 0.25:
        return RISK_LEVELS["High"]
    if rain_in_hr >= 0.10:
        return RISK_LEVELS["Moderate"]
    return RISK_LEVELS["Low"]


def classify_snow(snow_in_hr: float) -> int:
    """Classify snowfall (inches/hour) into risk level 1..5."""
    if snow_in_hr > 3.0:
        return RISK_LEVELS["No Travel"]
    if snow_in_hr > 2.0:
        return RISK_LEVELS["Severe"]
    if snow_in_hr > 1.0:
        return RISK_LEVELS["High"]
    if snow_in_hr >= 0.5:
        return RISK_LEVELS["Moderate"]
    return RISK_LEVELS["Low"]


def apply_load_wind_rules(
    wind_mph: float,
    base_wind_level: int,
    cargo_load_weight_lb: float,
) -> tuple[int, str | None]:
    """Apply assignment cargo-load escalation rules for wind hazards."""
    if wind_mph >= 55.0:
        return RISK_LEVELS["No Travel"], None

    if 45.0 <= wind_mph < 55.0 and cargo_load_weight_lb > 30000.0:
        return (
            RISK_LEVELS["No Travel"],
            f"Wind {wind_mph:.1f} mph with cargo load {cargo_load_weight_lb:,.0f} lb (>30,000 lb) -> No Travel",
        )

    if 35.0 <= wind_mph < 45.0 and cargo_load_weight_lb > 40000.0:
        return (
            RISK_LEVELS["Severe"],
            f"Wind {wind_mph:.1f} mph with cargo load {cargo_load_weight_lb:,.0f} lb (>40,000 lb) -> Severe",
        )

    return base_wind_level, None
