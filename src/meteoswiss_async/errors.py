"""Exceptions raised by the MeteoSwiss async client."""

from __future__ import annotations

__all__ = [
    "MeteoSwissApiError",
    "MeteoSwissConnectionError",
    "MeteoSwissError",
    "MeteoSwissInvalidResponseError",
    "MeteoSwissNotFoundError",
    "MeteoSwissTimeoutError",
]


class MeteoSwissError(Exception):
    """Base exception for all MeteoSwiss client errors."""


class MeteoSwissConnectionError(MeteoSwissError):
    """Raised when a connection to the MeteoSwiss API fails."""


class MeteoSwissTimeoutError(MeteoSwissConnectionError):
    """Raised when a request to the MeteoSwiss API times out."""


class MeteoSwissApiError(MeteoSwissError):
    """Raised when the MeteoSwiss API returns an HTTP error status."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class MeteoSwissNotFoundError(MeteoSwissApiError):
    """Raised when the requested MeteoSwiss resource is not found."""


class MeteoSwissInvalidResponseError(MeteoSwissError):
    """Raised when a MeteoSwiss response cannot be parsed or validated."""
