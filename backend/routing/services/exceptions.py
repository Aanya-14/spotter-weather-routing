"""Domain exceptions for external routing, geocoding, and weather services."""


class ServiceError(Exception):
    """Base error with HTTP status code for clean API error responses."""

    status_code = 500

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class ConfigurationError(ServiceError):
    status_code = 503


class LocationNotFoundError(ServiceError):
    status_code = 404


class ExternalAPIError(ServiceError):
    status_code = 502


class ForecastCoverageError(ServiceError):
    status_code = 400
