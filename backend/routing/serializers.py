"""DRF serializers for geocoding and route analysis inputs."""

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers


class LocationInputField(serializers.Field):
    """Accepts either a non-empty address string or a {lat, lon, label?, timezone?} dict."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            cleaned = data.strip()
            if not cleaned:
                raise serializers.ValidationError("Location text cannot be empty.")
            return cleaned

        if isinstance(data, dict):
            if "lat" not in data or "lon" not in data:
                raise serializers.ValidationError("Location object must include 'lat' and 'lon'.")
            try:
                lat = float(data["lat"])
                lon = float(data["lon"])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError("'lat' and 'lon' must be numeric.") from exc

            if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
                raise serializers.ValidationError("Coordinates are out of valid latitude/longitude bounds.")

            label = str(data.get("label") or f"{lat:.4f}, {lon:.4f}").strip()
            tz_name = str(data.get("timezone") or "").strip()
            if tz_name:
                try:
                    ZoneInfo(tz_name)
                except ZoneInfoNotFoundError as exc:
                    raise serializers.ValidationError(
                        f"Unknown IANA timezone '{tz_name}'."
                    ) from exc

            result = {"lat": lat, "lon": lon, "label": label}
            if tz_name:
                result["timezone"] = tz_name
            return result

        raise serializers.ValidationError(
            "Location must be an address string or a {lat, lon} object."
        )

    def to_representation(self, value):
        return value


class DepartureTimeField(serializers.Field):
    """Parses ISO-8601 datetimes while preserving whether tzinfo was provided."""

    def to_internal_value(self, data):
        if isinstance(data, datetime):
            return data
        if not isinstance(data, str) or not data.strip():
            raise serializers.ValidationError("Departure time must be a valid ISO-8601 string.")

        raw = data.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(raw)
        except ValueError as exc:
            raise serializers.ValidationError(
                "Invalid departure_time format. Expected ISO-8601 datetime."
            ) from exc

    def to_representation(self, value):
        return value.isoformat() if isinstance(value, datetime) else value


class AnalyzeRouteRequestSerializer(serializers.Serializer):
    """Validates trip inputs for truck route generation and weather risk analysis."""

    origin = LocationInputField()
    destination = LocationInputField()
    departure_time = DepartureTimeField()
    cargo_load_weight_lb = serializers.FloatField(min_value=0)
    gross_vehicle_weight_lb = serializers.FloatField(
        min_value=1,
        required=False,
        allow_null=True,
        default=None,
    )
    checkpoint_interval_miles = serializers.ChoiceField(
        choices=[10, 25, 50],
        default=25,
    )

    def validate(self, attrs):
        cargo = attrs["cargo_load_weight_lb"]
        gross = attrs.get("gross_vehicle_weight_lb")
        if gross is not None and gross < cargo:
            raise serializers.ValidationError(
                {
                    "gross_vehicle_weight_lb": (
                        "Gross vehicle weight must be greater than or equal to cargo load weight."
                    )
                }
            )
        return attrs
