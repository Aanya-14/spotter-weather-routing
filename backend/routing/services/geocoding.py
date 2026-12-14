"""TomTom Search / Geocoding service wrapper."""

import hashlib
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.cache import cache

from .exceptions import ConfigurationError, ExternalAPIError, LocationNotFoundError

GEOCODE_CACHE_TTL_SECONDS = 3600


def _require_tomtom_key() -> str:
    key = settings.TOMTOM_API_KEY
    if not key or key == "your_tomtom_api_key_here":
        raise ConfigurationError(
            "TOMTOM_API_KEY is not configured in backend/.env."
        )
    return key


def geocode_search(query: str, limit: int = 5) -> list[dict]:
    """Search TomTom Fuzzy Search API and return normalized place suggestions."""
    cleaned = query.strip()
    if not cleaned:
        return []

    key = _require_tomtom_key()
    cache_key = "geocode:" + hashlib.sha256(f"{cleaned.lower()}:{limit}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    url = f"{settings.TOMTOM_BASE_URL}/search/2/search/{quote(cleaned)}.json"
    try:
        response = requests.get(
            url,
            params={
                "key": key,
                "limit": limit,
                "typeahead": "true",
                "timeZone": "iana",
            },
            timeout=10,
        )
    except requests.RequestException as exc:
        raise ExternalAPIError(f"TomTom geocoding request failed: {exc}") from exc

    if not response.ok:
        raise ExternalAPIError(
            f"TomTom geocoding returned HTTP {response.status_code}: {response.text[:300]}"
        )

    data = response.json()
    results = []
    for item in data.get("results", []):
        pos = item.get("position") or {}
        address = item.get("address") or {}
        poi = item.get("poi") or {}
        tz_info = item.get("timeZone") or {}
        if "lat" not in pos or "lon" not in pos:
            continue

        freeform = address.get("freeformAddress")
        poi_name = poi.get("name")
        label = f"{poi_name} — {freeform}" if poi_name and freeform else (freeform or poi_name or cleaned)

        results.append(
            {
                "label": label,
                "lat": float(pos["lat"]),
                "lon": float(pos["lon"]),
                "country": address.get("countryCode", ""),
                "admin_area": address.get("countrySubdivision", ""),
                "timezone": tz_info.get("ianaId") or "",
            }
        )

    cache.set(cache_key, results, GEOCODE_CACHE_TTL_SECONDS)
    return results


def resolve_timezone_for_coords(lat: float, lon: float) -> str:
    """Resolve an IANA timezone for coordinates using Open-Meteo timezone=auto."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    cache_key = f"tz:{lat:.3f}:{lon:.3f}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        response = requests.get(
            settings.OPEN_METEO_BASE_URL,
            params={
                "latitude": f"{lat:.4f}",
                "longitude": f"{lon:.4f}",
                "forecast_days": 1,
                "timezone": "auto",
            },
            timeout=10,
        )
        if response.ok:
            tz_name = (response.json() or {}).get("timezone") or ""
            if tz_name:
                ZoneInfo(tz_name)
                cache.set(cache_key, tz_name, 86400)
                return tz_name
    except (requests.RequestException, ValueError, ZoneInfoNotFoundError):
        pass

    return "UTC"


def resolve_location(location_input) -> dict:
    """Resolve either a coordinate dict {lat, lon, label?, timezone?} or an address string."""
    if isinstance(location_input, dict):
        lat = float(location_input["lat"])
        lon = float(location_input["lon"])
        label = str(location_input.get("label") or f"{lat:.4f}, {lon:.4f}")
        tz_name = str(location_input.get("timezone") or "").strip()
        if not tz_name:
            tz_name = resolve_timezone_for_coords(lat, lon)
        return {"label": label, "lat": lat, "lon": lon, "timezone": tz_name}

    query = str(location_input).strip()
    matches = geocode_search(query, limit=1)
    if not matches:
        raise LocationNotFoundError(f"Could not find a location matching '{query}'.")
    resolved = dict(matches[0])
    if not resolved.get("timezone"):
        resolved["timezone"] = resolve_timezone_for_coords(
            resolved["lat"], resolved["lon"]
        )
    return resolved
