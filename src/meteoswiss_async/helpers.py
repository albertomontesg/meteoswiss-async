"""Helper utilities for MeteoSwiss postal codes and station lookup."""

from __future__ import annotations

import math
from collections.abc import Sequence

from .model import PollenStation, Station, StationType

__all__ = [
    "find_nearest_pollen_station",
    "find_nearest_station",
    "haversine_distance_km",
    "normalize_postal_code",
    "normalize_station_code",
]

_EARTH_RADIUS_KM: float = 6371.0


def normalize_postal_code(postal_code: str) -> str:
    """Normalize a 4-digit Swiss postal code or 6-digit MeteoSwiss PLZ."""
    stripped = postal_code.strip()
    if len(stripped) == 4 and stripped.isascii() and stripped.isdigit():
        return f"{stripped}00"
    if len(stripped) == 6 and stripped.isascii() and stripped.isdigit():
        return stripped
    raise ValueError(
        f"Invalid Swiss postal code {postal_code!r}: expected 4 or 6 ASCII digits"
    )


def normalize_station_code(station_code: str) -> str:
    """Normalize and validate a MeteoSwiss station code."""
    normalized = station_code.strip().upper()
    if 1 <= len(normalized) <= 16 and all(
        ch.isascii() and ch.isalnum() for ch in normalized
    ):
        return normalized
    raise ValueError(
        f"Invalid MeteoSwiss station code {station_code!r}: "
        "expected 1 to 16 ASCII alphanumeric characters"
    )


def haversine_distance_km(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Return the great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return _EARTH_RADIUS_KM * c


def find_nearest_station(
    stations: Sequence[Station],
    *,
    latitude: float,
    longitude: float,
    station_type: StationType | None = None,
) -> Station:
    """Return the nearest measurement station to the given coordinates."""
    candidates = (
        [station for station in stations if station.station_type == station_type]
        if station_type is not None
        else list(stations)
    )
    if not candidates:
        msg = "No matching stations available"
        if station_type is not None:
            msg = f"No matching stations available for station_type={station_type!r}"
        raise ValueError(msg)
    return min(
        candidates,
        key=lambda station: haversine_distance_km(
            latitude, longitude, station.latitude, station.longitude
        ),
    )


def find_nearest_pollen_station(
    stations: Sequence[PollenStation],
    *,
    latitude: float,
    longitude: float,
) -> PollenStation:
    """Return the nearest pollen station to the given coordinates."""
    if not stations:
        raise ValueError("No pollen stations available")
    return min(
        stations,
        key=lambda station: haversine_distance_km(
            latitude, longitude, station.latitude, station.longitude
        ),
    )
