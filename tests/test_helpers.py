"""Tests for MeteoSwiss helper utilities."""

from __future__ import annotations

import pytest

from meteoswiss_async import (
    PollenStation,
    Station,
    StationType,
    find_nearest_pollen_station,
    find_nearest_station,
    haversine_distance_km,
    normalize_postal_code,
    normalize_station_code,
)


def _make_station(
    code: str,
    *,
    latitude: float,
    longitude: float,
    station_type: StationType,
) -> Station:
    return Station(
        name=code,
        code=code,
        station_type=station_type,
        data_owner="MeteoSwiss",
        station_height=500,
        coordinates_east=2600000,
        coordinates_north=1200000,
        latitude=latitude,
        longitude=longitude,
        canton="ZH",
        link=f"https://example.com/{code}",
    )


def _make_pollen_station(
    code: str,
    *,
    latitude: float,
    longitude: float,
) -> PollenStation:
    return PollenStation(
        code=code,
        name=code,
        canton="ZH",
        station_type="Pollen",
        data_owner="MeteoSwiss",
        coordinates_east=2600000,
        coordinates_north=1200000,
        latitude=latitude,
        longitude=longitude,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("8001", "800100"),
        (" 8001 ", "800100"),
        ("800100", "800100"),
    ],
)
def test_normalize_postal_code_valid(raw: str, expected: str) -> None:
    """Valid 4-digit and 6-digit postal codes normalize to 6 ASCII digits."""
    assert normalize_postal_code(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "123", "12345", "800a", "8001001", "\uff18\uff10\uff10\uff11"],
)
def test_normalize_postal_code_invalid(raw: str) -> None:
    """Malformed postal codes raise ValueError."""
    with pytest.raises(ValueError, match="Invalid Swiss postal code"):
        normalize_postal_code(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("klo", "KLO"),
        (" pbe ", "PBE"),
        ("A", "A"),
        ("vsanz", "VSANZ"),
        ("abc123def456gh78", "ABC123DEF456GH78"),
    ],
)
def test_normalize_station_code_valid(raw: str, expected: str) -> None:
    """Valid station codes are stripped, uppercased, and preserved."""
    assert normalize_station_code(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "ABCDEFGHIJKLMNOPQ",
        "ZÜ",
        "../etc",
        "KLO!",
        "KLO SMA",
        "\uff2b\uff2c\uff2f",
    ],
)
def test_normalize_station_code_invalid(raw: str) -> None:
    """Malformed, overly long, non-ASCII, or punctuated station codes raise ValueError."""
    with pytest.raises(ValueError, match="Invalid MeteoSwiss station code"):
        normalize_station_code(raw)


def test_haversine_distance_km() -> None:
    """Great-circle distance handles zero, Zurich-Bern, and antipodal points."""
    assert haversine_distance_km(47.38, 8.57, 47.38, 8.57) == 0.0
    zurich_to_bern = haversine_distance_km(47.381003, 8.567194, 46.990744, 7.464061)
    assert zurich_to_bern == pytest.approx(94.6, abs=1.0)
    antipodal = haversine_distance_km(0.0, 0.0, 0.0, 180.0)
    assert antipodal == pytest.approx(20015.1, abs=1.0)


def test_find_nearest_station() -> None:
    """find_nearest_station selects closest station and respects station_type."""
    sma = _make_station(
        "SMA",
        latitude=47.381003,
        longitude=8.567194,
        station_type=StationType.WEATHER_STATION,
    )
    ber = _make_station(
        "BER",
        latitude=46.990744,
        longitude=7.464061,
        station_type=StationType.WEATHER_STATION,
    )
    vsanz = _make_station(
        "VSANZ",
        latitude=46.305244,
        longitude=7.407569,
        station_type=StationType.PRECIPITATION_STATION,
    )
    stations = [sma, ber, vsanz]

    assert find_nearest_station(stations, latitude=46.31, longitude=7.41) is vsanz
    assert (
        find_nearest_station(
            stations,
            latitude=46.31,
            longitude=7.41,
            station_type=StationType.WEATHER_STATION,
        )
        is ber
    )
    assert (
        find_nearest_station(
            stations,
            latitude=47.38,
            longitude=8.56,
            station_type=StationType.PRECIPITATION_STATION,
        )
        is vsanz
    )


def test_find_nearest_station_errors() -> None:
    """find_nearest_station raises ValueError when no candidates match."""
    with pytest.raises(ValueError, match="No matching stations available"):
        find_nearest_station([], latitude=47.38, longitude=8.56)

    precip_only = [
        _make_station(
            "VSANZ",
            latitude=46.305244,
            longitude=7.407569,
            station_type=StationType.PRECIPITATION_STATION,
        )
    ]
    with pytest.raises(ValueError, match="station_type="):
        find_nearest_station(
            precip_only,
            latitude=46.31,
            longitude=7.41,
            station_type=StationType.WEATHER_STATION,
        )


def test_find_nearest_pollen_station() -> None:
    """find_nearest_pollen_station returns closest station and errors when empty."""
    pbe = _make_pollen_station("PBE", latitude=46.950342, longitude=7.424661)
    pzh = _make_pollen_station("PZH", latitude=47.378225, longitude=8.565644)

    assert (
        find_nearest_pollen_station([pbe, pzh], latitude=46.95, longitude=7.45) is pbe
    )
    assert (
        find_nearest_pollen_station([pbe, pzh], latitude=47.38, longitude=8.54) is pzh
    )

    with pytest.raises(ValueError, match="No pollen stations available"):
        find_nearest_pollen_station([], latitude=47.38, longitude=8.54)
