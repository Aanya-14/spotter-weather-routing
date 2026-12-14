"""Open-Meteo batch weather client, unit validation, and ETA timestamp matching.

Open-Meteo Unit Behavior:
- Requesting ``wind_speed_unit=mph`` converts ``wind_speed_10m`` from km/h to mph.
- Requesting ``precipitation_unit=inch`` converts ``rain`` (liquid precipitation,
  default mm/h) AND ``snowfall`` (snow depth, default cm/h) to inches/hour.
- Using ``rain`` instead of total ``precipitation`` prevents snowfall water
  equivalent from being double-counted against liquid rain thresholds.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from django.conf import settings

from .exceptions import ExternalAPIError, ForecastCoverageError

OPEN_METEO_MAX_LOCATIONS_PER_CALL = 900
DEFAULT_FORECAST_DAYS = 16


def _parse_open_meteo_utc(iso_str: str) -> datetime:
    """Parse an Open-Meteo ISO timestamp (e.g. '2026-12-14T18:00') as UTC."""
    normalized = iso_str.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _convert_wind_to_mph(value: float | None, unit: str) -> float | None:
    if value is None:
        return None
    u = (unit or "").lower()
    if u in ("mph", "mp/h"):
        return float(value)
    if u in ("km/h", "kmh"):
        return float(value) * 0.621371
    if u in ("m/s", "ms"):
        return float(value) * 2.236936
    if u in ("kn", "knots"):
        return float(value) * 1.15078
    return float(value)


def _convert_precip_to_inches(value: float | None, unit: str) -> float | None:
    if value is None:
        return None
    u = (unit or "").lower()
    if u in ("inch", "in", "inches"):
        return float(value)
    if u == "mm":
        return float(value) / 25.4
    if u == "cm":
        return float(value) / 2.54
    return float(value)


def fetch_open_meteo_batch(
    coordinates: list[tuple[float, float]],
    forecast_days: int = DEFAULT_FORECAST_DAYS,
) -> list[dict]:
    """Fetch hourly forecast arrays for multiple (lat, lon) coordinates in batched calls."""
    if not coordinates:
        return []

    all_locations = []
    for start in range(0, len(coordinates), OPEN_METEO_MAX_LOCATIONS_PER_CALL):
        chunk = coordinates[start : start + OPEN_METEO_MAX_LOCATIONS_PER_CALL]
        lats = ",".join(f"{lat:.4f}" for lat, _ in chunk)
        lons = ",".join(f"{lon:.4f}" for _, lon in chunk)

        try:
            response = requests.get(
                settings.OPEN_METEO_BASE_URL,
                params={
                    "latitude": lats,
                    "longitude": lons,
                    "hourly": "rain,snowfall,precipitation,wind_speed_10m,temperature_2m",
                    "wind_speed_unit": "mph",
                    "precipitation_unit": "inch",
                    "temperature_unit": "fahrenheit",
                    "forecast_days": forecast_days,
                    "timezone": "UTC",
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            raise ExternalAPIError(f"Open-Meteo weather request failed: {exc}") from exc

        if not response.ok:
            raise ExternalAPIError(
                f"Open-Meteo returned HTTP {response.status_code}: {response.text[:300]}"
            )

        payload = response.json()
        items = [payload] if isinstance(payload, dict) else list(payload)
        if len(items) != len(chunk):
            raise ExternalAPIError(
                f"Open-Meteo returned {len(items)} locations for {len(chunk)} coordinates."
            )
        all_locations.extend(_normalize_location_forecast(item) for item in items)

    return all_locations


def _normalize_location_forecast(raw: dict) -> dict:
    hourly = raw.get("hourly") or {}
    units = raw.get("hourly_units") or {}
    times = hourly.get("time") or []

    wind_unit = units.get("wind_speed_10m", "mph")
    rain_unit = units.get("rain", "inch")
    snow_unit = units.get("snowfall", "inch")
    precip_unit = units.get("precipitation", "inch")

    raw_wind = hourly.get("wind_speed_10m") or []
    raw_rain = hourly.get("rain") or []
    raw_snow = hourly.get("snowfall") or []
    raw_precip = hourly.get("precipitation") or []
    raw_temp = hourly.get("temperature_2m") or []

    time_index = {}
    parsed_times = []
    for idx, ts_str in enumerate(times):
        dt = _parse_open_meteo_utc(ts_str)
        parsed_times.append(dt)
        time_index[dt] = {
            "time_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "wind_mph": _convert_wind_to_mph(
                raw_wind[idx] if idx < len(raw_wind) else None, wind_unit
            ),
            "rain_in_hr": _convert_precip_to_inches(
                raw_rain[idx] if idx < len(raw_rain) else None, rain_unit
            ),
            "snow_in_hr": _convert_precip_to_inches(
                raw_snow[idx] if idx < len(raw_snow) else None, snow_unit
            ),
            "precipitation_in_hr": _convert_precip_to_inches(
                raw_precip[idx] if idx < len(raw_precip) else None, precip_unit
            ),
            "temperature_f": (
                float(raw_temp[idx])
                if idx < len(raw_temp) and raw_temp[idx] is not None
                else None
            ),
        }

    return {
        "first_hour_utc": parsed_times[0] if parsed_times else None,
        "last_hour_utc": parsed_times[-1] if parsed_times else None,
        "by_hour": time_index,
    }


def validate_departure_against_forecast(
    departure_dt: datetime,
    forecast_location: dict,
    origin_timezone: str = "UTC",
) -> tuple[datetime, datetime]:
    """Verify requested departure hour falls within actual Open-Meteo forecast timestamps."""
    first_hour = forecast_location.get("first_hour_utc")
    last_hour = forecast_location.get("last_hour_utc")
    if first_hour is None or last_hour is None:
        raise ExternalAPIError("Open-Meteo returned no hourly forecast timestamps.")

    depart_utc = departure_dt.astimezone(timezone.utc)
    depart_hour = depart_utc.replace(minute=0, second=0, microsecond=0)

    if depart_hour < first_hour or depart_hour > last_hour:
        tz = ZoneInfo(origin_timezone or "UTC")
        depart_local = depart_utc.astimezone(tz).strftime("%b %d, %Y %I:%M %p %Z")
        first_local = first_hour.astimezone(tz).strftime("%b %d, %Y %I:%M %p %Z")
        last_local = last_hour.astimezone(tz).strftime("%b %d, %Y %I:%M %p %Z")
        raise ForecastCoverageError(
            f"Departure time ({depart_local} / {depart_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}) "
            "is outside Open-Meteo's available forecast window "
            f"({first_local} to {last_local}; "
            f"{first_hour.strftime('%Y-%m-%dT%H:%M:%SZ')} to "
            f"{last_hour.strftime('%Y-%m-%dT%H:%M:%SZ')}). "
            "Please select a departure date and time within this forecast horizon."
        )

    return first_hour, last_hour


def match_checkpoint_weather(eta_utc_str: str, forecast_location: dict) -> dict:
    """Match a checkpoint ETA to actual available Open-Meteo hourly forecast data.

    Never clamps or fabricates data if the ETA extends past ``last_hour_utc``.
    """
    first_hour = forecast_location.get("first_hour_utc")
    last_hour = forecast_location.get("last_hour_utc")
    by_hour = forecast_location.get("by_hour") or {}

    if first_hour is None or last_hour is None:
        return {
            "weather_available": False,
            "unavailable_reason": "No forecast timestamps returned by Open-Meteo.",
        }

    eta_dt = _parse_open_meteo_utc(eta_utc_str)
    if eta_dt < first_hour or eta_dt > last_hour:
        return {
            "weather_available": False,
            "unavailable_reason": (
                f"Checkpoint ETA ({eta_utc_str}) is outside available forecast window "
                f"({first_hour.strftime('%Y-%m-%dT%H:%M:%SZ')} to "
                f"{last_hour.strftime('%Y-%m-%dT%H:%M:%SZ')})."
            ),
        }

    nearest_hour = (eta_dt + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    slot = by_hour.get(nearest_hour)
    if slot is None:
        # eta_dt is <= last_hour; if rounding pushed to last_hour + 1h, use floor hour.
        floor_hour = eta_dt.replace(minute=0, second=0, microsecond=0)
        slot = by_hour.get(floor_hour)

    if (
        slot is None
        or slot["wind_mph"] is None
        or slot["rain_in_hr"] is None
        or slot["snow_in_hr"] is None
    ):
        return {
            "weather_available": False,
            "unavailable_reason": f"Hourly weather values missing for ETA ({eta_utc_str}).",
        }

    return {
        "weather_available": True,
        "forecast_time_utc": slot["time_utc"],
        "wind_mph": round(slot["wind_mph"], 2),
        "rain_in_hr": round(slot["rain_in_hr"], 3),
        "snow_in_hr": round(slot["snow_in_hr"], 3),
        "precipitation_in_hr": (
            round(slot["precipitation_in_hr"], 3)
            if slot["precipitation_in_hr"] is not None
            else None
        ),
        "temperature_f": (
            round(slot["temperature_f"], 1) if slot["temperature_f"] is not None else None
        ),
    }
