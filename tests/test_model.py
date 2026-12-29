"""Tests for MeteoSwiss data models and package exports."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

import pytest

import meteoswiss_async
from meteoswiss_async import (
    CardinalDirection,
    Condition,
    CurrentWeather,
    FullOverview,
    Graph,
    HourlyForecast,
    Icon,
    Language,
    Location,
    PollenData,
    PollenMeasurement,
    PollenStation,
    PollenType,
    Station,
    StationInformation,
    StationMeasurement,
    StationType,
    ThreeHourForecast,
    WarningDetail,
    WarnType,
    Weather,
    WebcamPreviews,
)
from meteoswiss_async.const import MISSING_VALUE_SENTINEL
from meteoswiss_async.model import (
    _IntEnumStrategy,
    _parse_optional_float,
    _parse_optional_int,
    _parse_timestamp_ms,
    _parse_timestamp_ms_list,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_json(name: str) -> dict[str, Any]:
    data: Any = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_package_version_and_all() -> None:
    """Package exposes version 1.0.0 and a sorted __all__ with valid attributes."""
    assert meteoswiss_async.__version__ == "1.0.0"
    assert meteoswiss_async.__all__ == sorted(meteoswiss_async.__all__)
    for symbol in meteoswiss_async.__all__:
        assert hasattr(meteoswiss_async, symbol)


def test_utc_datetimes_from_fixtures() -> None:
    """All timestamp fields deserialize to UTC-aware datetime objects."""
    weather = Weather.from_dict(_load_json("plz_detail.json"))
    info = StationInformation.from_dict(_load_json("current_weather.json"))
    measurement = PollenMeasurement.from_csv_row(
        {
            "station_abbr": "PBE",
            "reference_timestamp": "28.12.2026 17:00",
            "kacoryh0": "3",
        }
    )

    assert weather.current_weather.time.tzinfo is datetime.UTC
    assert weather.warnings[0].valid_from.tzinfo is datetime.UTC
    assert weather.warnings[0].valid_to is not None
    assert weather.warnings[0].valid_to.tzinfo is datetime.UTC
    assert weather.graph.start.tzinfo is datetime.UTC
    assert weather.graph.start_low_resolution.tzinfo is datetime.UTC
    assert all(dt.tzinfo is datetime.UTC for dt in weather.graph.sunrise)
    assert all(dt.tzinfo is datetime.UTC for dt in weather.graph.sunset)
    assert info.time.tzinfo is datetime.UTC
    assert measurement.timestamp == datetime.datetime(
        2026, 12, 28, 17, 0, tzinfo=datetime.UTC
    )


def test_station_information_sentinel_normalization() -> None:
    """Sentinel 32767 normalizes to None on all numeric observation fields."""
    sentinel_payload = {
        "stationId": "TST",
        "time": 1798478400000,
        "temperature": MISSING_VALUE_SENTINEL,
        "windSpeed": MISSING_VALUE_SENTINEL,
        "windDirection": MISSING_VALUE_SENTINEL,
        "windGust": MISSING_VALUE_SENTINEL,
        "precipitation": MISSING_VALUE_SENTINEL,
        "humidity": MISSING_VALUE_SENTINEL,
        "pressureStandard": MISSING_VALUE_SENTINEL,
        "pressureStation": MISSING_VALUE_SENTINEL,
        "pressureSea": MISSING_VALUE_SENTINEL,
        "sunshine": MISSING_VALUE_SENTINEL,
        "dewPoint": MISSING_VALUE_SENTINEL,
        "snowNew": MISSING_VALUE_SENTINEL,
        "snowTotal": MISSING_VALUE_SENTINEL,
        "globalStrahlung": MISSING_VALUE_SENTINEL,
    }
    parsed = StationInformation.from_dict(sentinel_payload)
    assert parsed.temperature is None
    assert parsed.wind_speed is None
    assert parsed.wind_direction is None
    assert parsed.wind_cardinal_direction is None
    assert parsed.wind_gust is None
    assert parsed.precipitation is None
    assert parsed.humidity is None
    assert parsed.pressure_standard is None
    assert parsed.pressure_station is None
    assert parsed.pressure_sea is None
    assert parsed.sunshine is None
    assert parsed.dew_point is None
    assert parsed.snow_new is None
    assert parsed.snow_total is None
    assert parsed.global_radiation is None

    valid = StationInformation.from_dict(
        {
            "stationId": "KLO",
            "time": 1798478400000,
            "temperature": 0.0,
            "humidity": 0,
            "windDirection": 90,
            "globalStrahlung": 2,
        }
    )
    assert valid.temperature == 0.0
    assert valid.humidity == 0
    assert valid.wind_cardinal_direction is CardinalDirection.E
    assert valid.global_radiation == 2.0


def test_icon_and_condition_mapping() -> None:
    """Icon enum and Condition.from_icon handle day/night and unknown values."""
    assert Condition.from_icon(Icon.SUNNY) is Condition.SUNNY
    assert Condition.from_icon(26) is Condition.SUNNY
    assert Condition.from_icon(101) is Condition.CLEAR_NIGHT
    assert Condition.from_icon(126) is Condition.CLEAR_NIGHT
    assert Condition.from_icon(None) is Condition.UNKNOWN
    assert Condition.from_icon(Icon.UNKNOWN) is Condition.UNKNOWN
    assert Condition.from_icon(999) is Condition.UNKNOWN
    assert Icon(999) is Icon.UNKNOWN
    assert Icon._missing_(True) is None
    assert Icon._missing_("not-an-int") is None

    ts = datetime.datetime(2026, 12, 28, 17, 0, tzinfo=datetime.UTC)
    assert (
        CurrentWeather(time=ts, temperature=5.0, icon=None, icon_v2=Icon.FOG).condition
        is Condition.FOG
    )
    assert (
        CurrentWeather(time=ts, temperature=5.0, icon=None, icon_v2=None).condition
        is Condition.UNKNOWN
    )

    weather = Weather.from_dict(_load_json("plz_detail.json"))
    assert weather.forecast[0].condition is Condition.RAINY


def test_enum_missing_fallbacks() -> None:
    """Enums return UNKNOWN for future API values and reject unrelated types."""
    assert WarnType(999) is WarnType.UNKNOWN
    assert WarnType._missing_(True) is None
    assert WarnType._missing_("rain") is None
    assert StationType("Future station") is StationType.UNKNOWN
    assert StationType._missing_(123) is None
    assert StationMeasurement("Ozone") is StationMeasurement.UNKNOWN
    assert StationMeasurement._missing_(123) is None


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [
        (0, CardinalDirection.N),
        (11.24, CardinalDirection.N),
        (11.25, CardinalDirection.NNE),
        (90, CardinalDirection.E),
        (180, CardinalDirection.S),
        (270, CardinalDirection.W),
        (359, CardinalDirection.N),
        (360, CardinalDirection.N),
        (-10, CardinalDirection.N),
    ],
)
def test_cardinal_direction_boundaries(
    degrees: float, expected: CardinalDirection
) -> None:
    """CardinalDirection.from_degrees wraps and maps boundary angles correctly."""
    assert CardinalDirection.from_degrees(degrees) is expected


def test_warning_detail_text_avalanche_and_optional_fields() -> None:
    """WarningDetail supports text warnings, link-only avalanche warnings, and minimal payloads."""
    weather = Weather.from_dict(_load_json("plz_detail.json"))
    rain_warning, avalanche_warning = weather.warnings

    assert rain_warning.warn_type is WarnType.RAIN
    assert rain_warning.text == "Heavy rain expected in the Zurich region."
    assert rain_warning.html_text == "<p>Heavy rain expected in the Zurich region.</p>"
    assert rain_warning.links == []

    assert avalanche_warning.warn_type is WarnType.AVALANCHE
    assert avalanche_warning.warn_level == 2
    assert avalanche_warning.region_id == 4222
    assert avalanche_warning.text is None
    assert avalanche_warning.html_text is None
    assert len(avalanche_warning.links) == 2
    assert avalanche_warning.links[0].alt_url == "https://www.slf.ch/qr/wr"
    assert avalanche_warning.links[1].alt_url is None

    minimal = WarningDetail.from_dict(
        {"warnType": 5, "warnLevel": 1, "validFrom": 1798473600000, "validTo": None}
    )
    assert minimal.valid_to is None
    assert minimal.outlook is False
    assert minimal.links == []


def test_graph_derived_forecasts_from_fixture() -> None:
    """Graph derives 3-hour and hourly forecasts across the resolution boundary."""
    weather = Weather.from_dict(_load_json("plz_detail.json"))
    graph = weather.graph

    assert graph.weather_condition_3h == [Condition.CLOUDY, Condition.RAINY]
    assert graph.wind_cardinal_direction_3h == [
        CardinalDirection.WSW,
        CardinalDirection.SW,
    ]

    three_hour = graph.three_hour_forecasts
    assert len(three_hour) == 2
    assert three_hour[0].datetime == graph.start
    assert three_hour[0].condition is Condition.CLOUDY
    assert three_hour[0].wind_cardinal_direction is CardinalDirection.WSW
    assert three_hour[0].precipitation_probability == 20.0
    assert three_hour[1].datetime == graph.start + datetime.timedelta(hours=3)
    assert three_hour[1].precipitation_probability == 80.0

    hourly = graph.hourly_forecasts
    assert len(hourly) == 6
    assert [h.precipitation for h in hourly] == [0.1, 0.2, 0.5, 1.0, 0.0, 0.2]
    assert hourly[0].temperature == 6.0
    assert hourly[0].condition is Condition.CLOUDY
    assert hourly[0].wind_cardinal_direction is CardinalDirection.WSW
    assert hourly[3].condition is Condition.RAINY
    assert hourly[3].wind_speed == 12.5
    assert hourly[3].wind_gust_speed == 25.3
    assert hourly[3].sunshine == 40


def test_graph_derived_forecasts_short_optional_arrays() -> None:
    """Short or empty optional Graph arrays yield None instead of raising IndexError."""
    start = 1798459200000
    graph = Graph.from_dict(
        {
            "start": start,
            "startLowResolution": start + 3600 * 1000,
            "precipitation10m": [],
            "precipitationMin10m": [],
            "precipitationMax10m": [],
            "precipitation1h": [],
            "precipitationMin1h": [],
            "precipitationMax1h": [],
            "temperatureMin1h": [5.0],
            "temperatureMax1h": [7.0],
            "temperatureMean1h": [6.0, 6.5],
            "weatherIcon3h": [1],
            "windDirection3h": [],
            "windSpeed3h": [],
            "sunrise": [],
            "sunset": [],
        }
    )

    three_hour = graph.three_hour_forecasts
    assert len(three_hour) == 1
    assert three_hour[0].wind_direction is None
    assert three_hour[0].wind_cardinal_direction is None
    assert three_hour[0].wind_speed is None
    assert three_hour[0].precipitation_probability is None

    hourly = graph.hourly_forecasts
    assert len(hourly) == 2
    assert hourly[0].precipitation is None
    assert hourly[0].wind_direction is None
    assert hourly[0].wind_cardinal_direction is None
    assert hourly[1].precipitation is None
    assert hourly[1].temperature_min is None
    assert hourly[1].temperature_max is None


def test_pollen_data_latest_and_as_dict() -> None:
    """PollenData.latest picks max timestamp and returns None when empty."""
    empty = PollenData(station_code="PBE", measurements=[])
    assert empty.latest is None

    earlier = PollenMeasurement(
        station_code="PBE",
        timestamp=datetime.datetime(2026, 12, 28, 15, 0, tzinfo=datetime.UTC),
        hazel=1.0,
    )
    later = PollenMeasurement(
        station_code="PBE",
        timestamp=datetime.datetime(2026, 12, 28, 17, 0, tzinfo=datetime.UTC),
        alder=0.0,
        birch=0.0,
        hazel=3.0,
        beech=0.0,
        ash=None,
        oak=0.0,
        grasses=2.0,
    )
    data = PollenData(station_code="PBE", measurements=[later, earlier])
    assert data.latest == later
    assert later.as_dict() == {
        PollenType.ALDER: 0.0,
        PollenType.BIRCH: 0.0,
        PollenType.HAZEL: 3.0,
        PollenType.BEECH: 0.0,
        PollenType.ASH: None,
        PollenType.OAK: 0.0,
        PollenType.GRASSES: 2.0,
    }


@pytest.mark.parametrize("language", list(Language))
def test_pollen_station_from_csv_row_languages_and_optionals(
    language: Language,
) -> None:
    """PollenStation.from_csv_row selects localized columns and normalizes empty optionals."""
    lang = language.value
    row: dict[str, str | None] = {
        "station_abbr": "PBE",
        "station_name": "Bern",
        "station_canton": "BE",
        "station_wigos_id": "",
        f"station_type_{lang}": f"Type {lang}",
        "station_dataowner": "MeteoSwiss",
        "station_data_since": "",
        "station_height_masl": "",
        "station_coordinates_lv95_east": "2598936.0",
        "station_coordinates_lv95_north": "1199918.0",
        "station_coordinates_wgs84_lat": "46.950342",
        "station_coordinates_wgs84_lon": "7.424661",
        f"station_exposition_{lang}": "   ",
        f"station_url_{lang}": "",
    }
    station = PollenStation.from_csv_row(row, language=language)
    assert station.station_type == f"Type {lang}"
    assert station.wigos_id is None
    assert station.data_since is None
    assert station.station_height is None
    assert station.exposition is None
    assert station.link is None


def test_station_from_csv_row_empty_measurements_and_optionals() -> None:
    """Station.from_csv_row handles empty Measurements and optional metadata fields."""
    station = Station.from_csv_row(
        {
            "Station": " Test ",
            "Abbr.": "TST",
            "WIGOS-ID": "",
            "Station type": "Precipitation station",
            "Data Owner": "MeteoSwiss",
            "Data since": " ",
            "Station height m a. sea level": "500",
            "Barometric altitude m a. ground": "",
            "CoordinatesE": "2600000",
            "CoordinatesN": "1200000",
            "Latitude": "46.95",
            "Longitude": "7.43",
            "Exposition": "",
            "Canton": "BE",
            "Measurements": " ",
            "Link": "https://example.com",
        }
    )
    assert station.name == "Test"
    assert station.wigos_id is None
    assert station.data_since is None
    assert station.barometric_altitude is None
    assert station.exposition is None
    assert station.measurements == []


def test_webcam_preview_image_bytes() -> None:
    """WebcamPreview.preview_image_bytes decodes base64 thumbnail bytes."""
    previews = WebcamPreviews.from_dict(_load_json("webcam_overview.json"))
    raw = previews.stations[0].preview_image_bytes
    assert raw.startswith(b"\xff\xd8\xff")
    assert raw.endswith(b"\xff\xd9")


def test_model_round_trips() -> None:
    """All core models round-trip cleanly through to_dict() and from_dict()."""
    weather = Weather.from_dict(_load_json("plz_detail.json"))
    assert Weather.from_dict(weather.to_dict()) == weather
    assert Graph.from_dict(weather.graph.to_dict()) == weather.graph

    hourly = weather.graph.hourly_forecasts[0]
    assert HourlyForecast.from_dict(hourly.to_dict()) == hourly

    three_hour = weather.graph.three_hour_forecasts[0]
    assert ThreeHourForecast.from_dict(three_hour.to_dict()) == three_hour

    info = StationInformation.from_dict(_load_json("current_weather.json"))
    assert StationInformation.from_dict(info.to_dict()) == info

    overview = FullOverview.from_dict(_load_json("vorortdetail.json"))
    assert FullOverview.from_dict(overview.to_dict()) == overview

    location = Location(
        postal_code="8001",
        plz="800100",
        name="Zürich",
        canton="ZH",
        latitude=47.3769,
        longitude=8.5417,
    )
    assert Location.from_dict(location.to_dict()) == location

    pollen = PollenData(
        station_code="PBE",
        measurements=[
            PollenMeasurement(
                station_code="PBE",
                timestamp=datetime.datetime(2026, 12, 28, 17, 0, tzinfo=datetime.UTC),
                hazel=3.0,
            )
        ],
    )
    assert PollenData.from_dict(pollen.to_dict()) == pollen


def test_parse_timestamp_ms_variants_and_rejection() -> None:
    """_parse_timestamp_ms handles int, float, ISO/numeric str, datetimes, and bool."""
    expected = datetime.datetime(2026, 12, 28, 17, 0, tzinfo=datetime.UTC)
    ms = int(expected.timestamp() * 1000)

    assert _parse_timestamp_ms(ms) == expected
    assert _parse_timestamp_ms(float(ms)) == expected
    assert _parse_timestamp_ms(str(ms)) == expected
    assert _parse_timestamp_ms("2026-12-28T17:00:00Z") == expected
    assert _parse_timestamp_ms("2026-12-28T18:00:00+01:00") == expected
    assert _parse_timestamp_ms("2026-12-28T17:00:00") == expected
    assert _parse_timestamp_ms(datetime.datetime(2026, 12, 28, 17, 0)) == expected
    assert (
        _parse_timestamp_ms(
            datetime.datetime(
                2026,
                12,
                28,
                18,
                0,
                tzinfo=datetime.timezone(datetime.timedelta(hours=1)),
            )
        )
        == expected
    )
    assert _parse_timestamp_ms_list(
        [ms, float(ms), "2026-12-28T17:00:00Z", expected]
    ) == [expected, expected, expected, expected]

    with pytest.raises(ValueError, match="Boolean value"):
        _parse_timestamp_ms(True)
    with pytest.raises(ValueError):
        _parse_timestamp_ms("not-a-timestamp")


def test_optional_numeric_parsers_with_string_sentinels() -> None:
    """Optional observation parsers normalize None and string '32767' sentinels."""
    assert _parse_optional_float(None) is None
    assert _parse_optional_float(MISSING_VALUE_SENTINEL) is None
    assert _parse_optional_float(str(MISSING_VALUE_SENTINEL)) is None
    assert _parse_optional_float("12.5") == 12.5
    assert _parse_optional_int(None) is None
    assert _parse_optional_int(MISSING_VALUE_SENTINEL) is None
    assert _parse_optional_int(str(MISSING_VALUE_SENTINEL)) is None
    assert _parse_optional_int("42") == 42


def test_int_enum_strategy() -> None:
    """_IntEnumStrategy serializes to int and deserializes ints and numeric strings."""
    icon_strategy = _IntEnumStrategy(Icon)
    assert icon_strategy.serialize(Icon.CLEAR) == 101
    assert icon_strategy.deserialize("101") is Icon.CLEAR
    assert icon_strategy.deserialize(101) is Icon.CLEAR
    assert icon_strategy.deserialize("999") is Icon.UNKNOWN
    with pytest.raises(ValueError):
        icon_strategy.deserialize("not-an-int")

    warn_strategy = _IntEnumStrategy(WarnType)
    assert warn_strategy.serialize(WarnType.AVALANCHE) == 8
    assert warn_strategy.deserialize("8") is WarnType.AVALANCHE
    assert warn_strategy.deserialize(999) is WarnType.UNKNOWN
