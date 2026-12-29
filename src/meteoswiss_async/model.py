"""Data models for the MeteoSwiss API and OGD CSV datasets."""

from __future__ import annotations

import base64
import datetime
import enum
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TypeVar

from mashumaro import DataClassDictMixin, field_options
from mashumaro.config import BaseConfig
from mashumaro.types import SerializationStrategy

from .const import MISSING_VALUE_SENTINEL, Language

__all__ = [
    "CardinalDirection",
    "Condition",
    "CurrentWeather",
    "DayForecast",
    "Forecast",
    "FullOverview",
    "Graph",
    "GraphLite",
    "HourlyForecast",
    "Icon",
    "Location",
    "MeteoSwissModel",
    "PollenData",
    "PollenMeasurement",
    "PollenStation",
    "PollenType",
    "Station",
    "StationInformation",
    "StationMeasurement",
    "StationType",
    "ThreeHourForecast",
    "WarnType",
    "WarningDetail",
    "WarningLink",
    "WarningOverview",
    "Weather",
    "WebcamPreview",
    "WebcamPreviews",
]

_T = TypeVar("_T")
_DateTime = datetime.datetime


def _parse_timestamp_ms(
    value: int | float | str | datetime.datetime,
) -> datetime.datetime:
    """Convert a Unix ms timestamp, ISO string, or datetime to UTC datetime."""
    if isinstance(value, bool):
        raise ValueError(f"Boolean value is not a valid timestamp: {value!r}")
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=datetime.UTC)
        return value.astimezone(datetime.UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.datetime.fromisoformat(value)
        except ValueError:
            return datetime.datetime.fromtimestamp(
                float(value) / 1000.0, tz=datetime.UTC
            )
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=datetime.UTC)
        return parsed.astimezone(datetime.UTC)
    return datetime.datetime.fromtimestamp(value / 1000.0, tz=datetime.UTC)


def _parse_timestamp_ms_list(
    values: list[int | float | str | datetime.datetime],
) -> list[datetime.datetime]:
    """Convert Unix ms timestamps, ISO strings, or datetimes to UTC datetimes."""
    return [_parse_timestamp_ms(value) for value in values]


def _parse_optional_float(value: float | int | str | None) -> float | None:
    """Parse an optional float observation, converting sentinel 32767 to None."""
    if value is None:
        return None
    parsed = float(value)
    return None if parsed == MISSING_VALUE_SENTINEL else parsed


def _parse_optional_int(value: int | float | str | None) -> int | None:
    """Parse an optional int observation, converting sentinel 32767 to None."""
    if value is None:
        return None
    parsed = int(value)
    return None if parsed == MISSING_VALUE_SENTINEL else parsed


def _clean_str(value: str | None) -> str | None:
    """Strip whitespace and normalize empty CSV strings to None."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _parse_csv_optional_float(value: str | None) -> float | None:
    """Parse an optional CSV float value."""
    cleaned = _clean_str(value)
    return None if cleaned is None else float(cleaned)


def _parse_csv_optional_int(value: str | None) -> int | None:
    """Parse an optional CSV int value."""
    cleaned = _clean_str(value)
    return None if cleaned is None else int(cleaned)


def _get_optional(values: list[_T], index: int) -> _T | None:
    """Return values[index] if index is in bounds, otherwise None."""
    if 0 <= index < len(values):
        return values[index]
    return None


class _IntEnumStrategy(SerializationStrategy):
    """Deserialize IntEnum values from integers or XML numeric strings."""

    def __init__(self, enum_cls: type[enum.IntEnum]) -> None:
        self._enum_cls = enum_cls

    def serialize(self, value: enum.IntEnum) -> int:
        return int(value)

    def deserialize(self, value: int | str) -> enum.IntEnum:
        if isinstance(value, str):
            return self._enum_cls(int(value))
        return self._enum_cls(value)


class Icon(enum.IntEnum):
    """MeteoSwiss weather icon codes.

    Based on:
    https://github.com/ms412/meteoswiss/blob/417c10ecbf7af59f856a888296e1cb6698d7fa73/documentation/icons
    """

    UNKNOWN = 0
    SUNNY = 1
    MOSTLY_SUNNY_SOME_CLOUDS = 2
    PARTLY_SUNNY_THICK_PASSING_CLOUDS = 3
    OVERCAST_2 = 4
    VERY_CLOUDY_2 = 5
    SUNNY_INTERVALS_ISOLATED_SHOWERS = 6
    SUNNY_INTERVALS_ISOLATED_SLEET = 7
    SUNNY_INTERVALS_SNOW_SHOWERS = 8
    OVERCAST_SOME_RAIN_SHOWERS = 9
    OVERCAST_SOME_SLEET = 10
    OVERCAST_SOME_SNOW_SHOWERS = 11
    SUNNY_INTERVALS_CHANCE_OF_THUNDERSTORMS = 12
    SUNNY_INTERVALS_POSSIBLE_THUNDERSTORMS = 13
    VERY_CLOUDY_LIGHT_RAIN_2 = 14
    VERY_CLOUDY_LIGHT_SLEET = 15
    VERY_CLOUDY_LIGHT_SNOW_SHOWERS = 16
    VERY_CLOUDY_INTERMITTENT_RAIN_2 = 17
    VERY_CLOUDY_INTERMITTENT_SLEET = 18
    VERY_CLOUDY_INTERMITTENT_SNOW = 19
    VERY_OVERCAST_WITH_RAIN = 20
    VERY_OVERCAST_WITH_FREQUENT_SLEET = 21
    VERY_OVERCAST_WITH_HEAVY_SNOW = 22
    VERY_OVERCAST_SLIGHT_CHANCE_OF_STORMS = 23
    VERY_OVERCAST_WITH_STORMS = 24
    VERY_CLOUDY_VERY_STORMY = 25
    HIGH_CLOUDS = 26
    STRATUS_2 = 27
    FOG_2 = 28
    SUNNY_INTERVALS_SCATTERED_SHOWERS = 29
    SUNNY_INTERVALS_SCATTERED_SNOW_SHOWERS = 30
    SUNNY_INTERVALS_SCATTERED_SLEET = 31
    SUNNY_INTERVALS_SOME_SHOWERS = 32
    SHORT_SUNNY_INTERVALS_FREQUENT_RAIN = 33
    SHORT_SUNNY_INTERVALS_FREQUENT_SNOWFALLS = 34
    OVERCAST_WITH_HIGH_CLOUD_2 = 35
    CLEAR = 101
    SLIGHTLY_OVERCAST = 102
    HEAVY_CLOUD_FORMATIONS = 103
    OVERCAST = 104
    VERY_CLOUDY = 105
    OVERCAST_SCATTERED_SHOWERS = 106
    OVERCAST_SCATTERED_RAIN = 107
    OVERCAST_SNOW_SHOWERS = 108
    OVERCAST_SOME_SHOWERS = 109
    OVERCAST_SOME_RAIN_AND_SNOW_SHOWERS = 110
    OVERCAST_SOME_SNOW_SHOWERS_2 = 111
    SLIGHTLY_STORMY = 112
    STORMS = 113
    VERY_CLOUDY_LIGHT_RAIN = 114
    VERY_CLOUDY_LIGHT_RAIN_AND_SNOW_SHOWERS = 115
    VERY_CLOUDY_LIGHT_SNOWFALL = 116
    VERY_CLOUDY_INTERMITTENT_RAIN = 117
    VERY_CLOUDY_INTERMITTENT_MIXED_RAIN = 118
    VERY_CLOUDY_INTERMITTENT_SNOWFALL = 119
    VERY_CLOUDY_CONSTANT_RAIN = 120
    VERY_CLOUDY_FREQUENT_RAIN_AND_SNOWFALL = 121
    VERY_CLOUDY_HEAVY_SNOWFALL = 122
    VERY_CLOUDY_SLIGHTLY_STORMY = 123
    VERY_CLOUDY_STORMY = 124
    VERY_CLOUDY_STORMS = 125
    HIGH_CLOUD = 126
    STRATUS = 127
    FOG = 128
    SLIGHTLY_OVERCAST_SCATTERED_SHOWERS = 129
    SLIGHTLY_OVERCAST_SCATTERED_SNOWFALL = 130
    SLIGHTLY_OVERCAST_RAIN_AND_SNOW_SHOWERS = 131
    SLIGHTLY_OVERCAST_SOME_SHOWERS = 132
    OVERCAST_FREQUENT_SNOW_SHOWERS = 133
    OVERCAST_FREQUENT_SNOW_SHOWERS_2 = 134
    OVERCAST_WITH_HIGH_CLOUD = 135

    @classmethod
    def _missing_(cls, value: object) -> Icon | None:
        if isinstance(value, int) and not isinstance(value, bool):
            return cls.UNKNOWN
        return None


class Condition(enum.StrEnum):
    """Normalized weather condition strings compatible with Home Assistant."""

    UNKNOWN = "unknown"
    CLEAR_NIGHT = "clear-night"
    CLOUDY = "cloudy"
    FOG = "fog"
    HAIL = "hail"
    LIGHTNING = "lightning"
    LIGHTNING_RAINY = "lightning-rainy"
    PARTLY_CLOUDY = "partlycloudy"
    POURING = "pouring"
    RAINY = "rainy"
    SNOWY = "snowy"
    SNOWY_RAINY = "snowy-rainy"
    SUNNY = "sunny"
    WINDY = "windy"
    WINDY_VARIANT = "windy-variant"
    EXCEPTIONAL = "exceptional"

    @classmethod
    def from_icon(cls, icon: Icon | int | None) -> Condition:
        """Map a MeteoSwiss icon code to a normalized Condition."""
        if icon is None:
            return cls.UNKNOWN
        return _ICON_TO_CONDITION.get(int(icon), cls.UNKNOWN)


_ICON_TO_CONDITION: dict[int, Condition] = {
    **dict.fromkeys((101, 126), Condition.CLEAR_NIGHT),
    **dict.fromkeys((5, 35, 105, 135), Condition.CLOUDY),
    **dict.fromkeys((27, 28, 127, 128), Condition.FOG),
    **dict.fromkeys((12, 112), Condition.LIGHTNING),
    **dict.fromkeys(
        (13, 23, 24, 25, 32, 113, 123, 124, 125, 132), Condition.LIGHTNING_RAINY
    ),
    **dict.fromkeys((2, 3, 4, 102, 103, 104), Condition.PARTLY_CLOUDY),
    **dict.fromkeys((20, 120), Condition.POURING),
    **dict.fromkeys(
        (6, 9, 14, 17, 29, 33, 106, 109, 114, 117, 129, 133), Condition.RAINY
    ),
    **dict.fromkeys(
        (8, 11, 16, 19, 22, 30, 34, 108, 111, 116, 119, 122, 130, 134),
        Condition.SNOWY,
    ),
    **dict.fromkeys(
        (7, 10, 15, 18, 21, 31, 107, 110, 115, 118, 121, 131),
        Condition.SNOWY_RAINY,
    ),
    **dict.fromkeys((1, 26), Condition.SUNNY),
}


class WarnType(enum.IntEnum):
    """MeteoSwiss warning type codes."""

    UNKNOWN = -1
    WIND = 0
    THUNDERSTORM = 1
    RAIN = 2
    SNOW = 3
    SLIPPERY_ROADS = 4
    FROST = 5
    THAW = 6
    HEAT_WAVE = 7
    AVALANCHE = 8
    EARTHQUAKE = 9
    FOREST_FIRE = 10
    FLOOD = 11

    @classmethod
    def _missing_(cls, value: object) -> WarnType | None:
        if isinstance(value, int) and not isinstance(value, bool):
            return cls.UNKNOWN
        return None


class CardinalDirection(enum.StrEnum):
    """16-point compass cardinal directions."""

    N = "N"
    NNE = "NNE"
    NE = "NE"
    ENE = "ENE"
    E = "E"
    ESE = "ESE"
    SE = "SE"
    SSE = "SSE"
    S = "S"
    SSW = "SSW"
    SW = "SW"
    WSW = "WSW"
    W = "W"
    WNW = "WNW"
    NW = "NW"
    NNW = "NNW"

    @classmethod
    def from_degrees(cls, degrees: float) -> CardinalDirection:
        """Convert wind direction in degrees to a 16-point cardinal direction."""
        index = int((degrees % 360.0 + 11.25) // 22.5) % 16
        return _CARDINAL_DIRECTIONS[index]


_CARDINAL_DIRECTIONS: tuple[CardinalDirection, ...] = tuple(CardinalDirection)


class StationType(enum.StrEnum):
    """MeteoSwiss measurement station types."""

    WEATHER_STATION = "Weather station"
    PRECIPITATION_STATION = "Precipitation station"
    UNKNOWN = "Unknown"

    @classmethod
    def _missing_(cls, value: object) -> StationType | None:
        if isinstance(value, str):
            return cls.UNKNOWN
        return None


class StationMeasurement(enum.StrEnum):
    """Measurement categories reported by MeteoSwiss stations."""

    CLOUDS = "Clouds"
    DEW_POINT = "Dew point"
    FOEHN_INDEX = "Foehn index"
    GLOBAL_RADIATION = "Global radiation"
    HUMIDITY = "Humidity"
    LONGWAVE_RADIATION = "Longwave radiation"
    PRECIPITATION = "Precipitation"
    PRESSURE = "Pressure"
    SNOW = "Snow"
    SOIL_TEMPERATURE = "Soil temperature"
    SUNSHINE = "Sunshine"
    TEMPERATURE = "Temperature"
    TEMPERATURE_5CM = "Temperature 5cm"
    VISIBILITY = "Visibility"
    WIND = "Wind"
    UNKNOWN = "Unknown"

    @classmethod
    def _missing_(cls, value: object) -> StationMeasurement | None:
        if isinstance(value, str):
            return cls.UNKNOWN
        return None


class PollenType(enum.StrEnum):
    """Allergen types published in MeteoSwiss OGD pollen datasets."""

    ALDER = "alder"
    BIRCH = "birch"
    HAZEL = "hazel"
    BEECH = "beech"
    ASH = "ash"
    OAK = "oak"
    GRASSES = "grasses"


_POLLEN_CSV_COLUMNS: tuple[tuple[str, str], ...] = (
    ("alder", "kaalnuh0"),
    ("birch", "kabetuh0"),
    ("hazel", "kacoryh0"),
    ("beech", "kafaguh0"),
    ("ash", "kafraxh0"),
    ("oak", "kaquerh0"),
    ("grasses", "khpoach0"),
)


@dataclass(frozen=True, kw_only=True)
class MeteoSwissModel(DataClassDictMixin):
    """Base class for deserializable MeteoSwiss data models."""

    class Config(BaseConfig):
        allow_deserialization_not_by_alias = True
        serialization_strategy = MappingProxyType(
            {
                Icon: _IntEnumStrategy(Icon),
                WarnType: _IntEnumStrategy(WarnType),
            }
        )


@dataclass(frozen=True, kw_only=True)
class Location(MeteoSwissModel):
    """Resolved Swiss location returned by geo.admin.ch lookup APIs."""

    postal_code: str
    plz: str
    name: str
    canton: str | None = None
    latitude: float
    longitude: float


@dataclass(frozen=True, kw_only=True)
class CurrentWeather(MeteoSwissModel):
    """Current weather snapshot for a postal code."""

    time: datetime.datetime = field(
        metadata=field_options(deserialize=_parse_timestamp_ms)
    )
    temperature: float
    icon: Icon | None = None
    icon_v2: Icon | None = field(default=None, metadata=field_options(alias="iconV2"))

    @property
    def condition(self) -> Condition:
        """Return the normalized condition derived from icon or icon_v2."""
        return Condition.from_icon(self.icon if self.icon is not None else self.icon_v2)


@dataclass(frozen=True, kw_only=True)
class DayForecast(MeteoSwissModel):
    """Daily weather forecast entry."""

    day_date: datetime.date = field(metadata=field_options(alias="dayDate"))
    icon_day: Icon = field(metadata=field_options(alias="iconDay"))
    icon_day_v2: Icon | None = field(
        default=None, metadata=field_options(alias="iconDayV2")
    )
    temperature_max: float = field(metadata=field_options(alias="temperatureMax"))
    temperature_min: float = field(metadata=field_options(alias="temperatureMin"))
    precipitation: float
    precipitation_min: float | None = field(
        default=None, metadata=field_options(alias="precipitationMin")
    )
    precipitation_max: float | None = field(
        default=None, metadata=field_options(alias="precipitationMax")
    )

    @property
    def condition(self) -> Condition:
        """Return the normalized daytime condition."""
        return Condition.from_icon(self.icon_day)


@dataclass(frozen=True, kw_only=True)
class WarningLink(MeteoSwissModel):
    """External reference link attached to a weather warning."""

    text: str
    url: str
    alt_url: str | None = field(default=None, metadata=field_options(alias="altUrl"))


@dataclass(frozen=True, kw_only=True)
class WarningOverview(MeteoSwissModel):
    """Summary entry for an active weather warning."""

    warn_type: WarnType = field(metadata=field_options(alias="warnType"))
    warn_level: int = field(metadata=field_options(alias="warnLevel"))


@dataclass(frozen=True, kw_only=True)
class WarningDetail(WarningOverview):
    """Detailed weather or natural-hazard warning."""

    valid_from: datetime.datetime = field(
        metadata=field_options(alias="validFrom", deserialize=_parse_timestamp_ms)
    )
    valid_to: datetime.datetime | None = field(
        default=None,
        metadata=field_options(alias="validTo", deserialize=_parse_timestamp_ms),
    )
    text: str | None = None
    html_text: str | None = field(
        default=None, metadata=field_options(alias="htmlText")
    )
    ordering: str | None = None
    outlook: bool = False
    region_id: int | None = field(
        default=None, metadata=field_options(alias="regionId")
    )
    links: list[WarningLink] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class HourlyForecast(MeteoSwissModel):
    """Derived hourly forecast point built from Graph series."""

    datetime: _DateTime = field(metadata=field_options(deserialize=_parse_timestamp_ms))
    temperature: float
    temperature_min: float | None = None
    temperature_max: float | None = None
    precipitation: float | None = None
    precipitation_probability: float | None = None
    wind_speed: float | None = None
    wind_gust_speed: float | None = None
    wind_direction: int | None = None
    sunshine: float | None = None
    icon: Icon | None = None

    @property
    def condition(self) -> Condition:
        """Return the normalized condition for this hour."""
        return Condition.from_icon(self.icon)

    @property
    def wind_cardinal_direction(self) -> CardinalDirection | None:
        """Return the cardinal wind direction, if wind_direction is set."""
        if self.wind_direction is None:
            return None
        return CardinalDirection.from_degrees(self.wind_direction)


@dataclass(frozen=True, kw_only=True)
class ThreeHourForecast(MeteoSwissModel):
    """Derived 3-hour forecast point built from Graph series."""

    datetime: _DateTime = field(metadata=field_options(deserialize=_parse_timestamp_ms))
    icon: Icon
    wind_direction: int | None = None
    wind_speed: float | None = None
    precipitation_probability: float | None = None

    @property
    def condition(self) -> Condition:
        """Return the normalized condition for this 3-hour interval."""
        return Condition.from_icon(self.icon)

    @property
    def wind_cardinal_direction(self) -> CardinalDirection | None:
        """Return the cardinal wind direction, if wind_direction is set."""
        if self.wind_direction is None:
            return None
        return CardinalDirection.from_degrees(self.wind_direction)


@dataclass(frozen=True, kw_only=True)
class GraphLite(MeteoSwissModel):
    """Compact graph series returned in the full overview payload."""

    start: datetime.datetime = field(
        metadata=field_options(deserialize=_parse_timestamp_ms)
    )
    precipitation_mean_10m: list[float] = field(
        metadata=field_options(alias="precipitation10m")
    )
    precipitation_min_10m: list[float] = field(
        metadata=field_options(alias="precipitationMin10m")
    )
    precipitation_max_10m: list[float] = field(
        metadata=field_options(alias="precipitationMax10m")
    )
    temperature_min_1h: list[float] = field(
        metadata=field_options(alias="temperatureMin1h")
    )
    temperature_max_1h: list[float] = field(
        metadata=field_options(alias="temperatureMax1h")
    )
    temperature_mean_1h: list[float] = field(
        metadata=field_options(alias="temperatureMean1h")
    )
    precipitation_mean_1h: list[float] = field(
        metadata=field_options(alias="precipitationMean1h")
    )
    precipitation_min_1h: list[float] = field(
        metadata=field_options(alias="precipitationMin1h")
    )
    precipitation_max_1h: list[float] = field(
        metadata=field_options(alias="precipitationMax1h")
    )


@dataclass(frozen=True, kw_only=True)
class Graph(GraphLite):
    """Full graph series returned in the per-PLZ weather payload."""

    start_low_resolution: datetime.datetime = field(
        metadata=field_options(
            alias="startLowResolution", deserialize=_parse_timestamp_ms
        )
    )
    weather_icon_3h: list[Icon] = field(metadata=field_options(alias="weatherIcon3h"))
    weather_icon_3h_v2: list[Icon] = field(
        default_factory=list, metadata=field_options(alias="weatherIcon3hV2")
    )
    wind_direction_3h: list[int] = field(
        metadata=field_options(alias="windDirection3h")
    )
    wind_speed_3h: list[float] = field(metadata=field_options(alias="windSpeed3h"))
    sunrise: list[datetime.datetime] = field(
        metadata=field_options(deserialize=_parse_timestamp_ms_list)
    )
    sunset: list[datetime.datetime] = field(
        metadata=field_options(deserialize=_parse_timestamp_ms_list)
    )
    # Full weather payloads use "precipitation1h" instead of "precipitationMean1h".
    precipitation_mean_1h: list[float] = field(
        metadata=field_options(alias="precipitation1h")
    )
    gust_speed_1h: list[float] = field(
        default_factory=list, metadata=field_options(alias="gustSpeed1h")
    )
    wind_speed_1h: list[float] = field(
        default_factory=list, metadata=field_options(alias="windSpeed1h")
    )
    precipitation_probability_3h: list[float] = field(
        default_factory=list,
        metadata=field_options(alias="precipitationProbability3h"),
    )
    sunshine_1h: list[float] = field(
        default_factory=list, metadata=field_options(alias="sunshine1h")
    )

    @property
    def weather_condition_3h(self) -> list[Condition]:
        """Return normalized conditions for each 3-hour icon entry."""
        return [Condition.from_icon(icon) for icon in self.weather_icon_3h]

    @property
    def wind_cardinal_direction_3h(self) -> list[CardinalDirection]:
        """Return cardinal wind directions for each 3-hour wind direction."""
        return [
            CardinalDirection.from_degrees(degrees)
            for degrees in self.wind_direction_3h
        ]

    @property
    def three_hour_forecasts(self) -> list[ThreeHourForecast]:
        """Return aligned 3-hour forecast entries starting at graph.start."""
        return [
            ThreeHourForecast(
                datetime=self.start + datetime.timedelta(hours=3 * i),
                icon=icon,
                wind_direction=_get_optional(self.wind_direction_3h, i),
                wind_speed=_get_optional(self.wind_speed_3h, i),
                precipitation_probability=_get_optional(
                    self.precipitation_probability_3h, i
                ),
            )
            for i, icon in enumerate(self.weather_icon_3h)
        ]

    @property
    def hourly_forecasts(self) -> list[HourlyForecast]:
        """Return aligned hourly forecast entries starting at graph.start."""
        forecasts: list[HourlyForecast] = []
        for i, temperature in enumerate(self.temperature_mean_1h):
            ts = self.start + datetime.timedelta(hours=i)
            if ts >= self.start_low_resolution:
                offset = int((ts - self.start_low_resolution).total_seconds() // 3600)
                precipitation = _get_optional(self.precipitation_mean_1h, offset)
            else:
                bucket = self.precipitation_mean_10m[6 * i : 6 * (i + 1)]
                precipitation = round(sum(bucket) / len(bucket), 4) if bucket else None

            idx_3h = i // 3
            forecasts.append(
                HourlyForecast(
                    datetime=ts,
                    temperature=temperature,
                    temperature_min=_get_optional(self.temperature_min_1h, i),
                    temperature_max=_get_optional(self.temperature_max_1h, i),
                    precipitation=precipitation,
                    precipitation_probability=_get_optional(
                        self.precipitation_probability_3h, idx_3h
                    ),
                    wind_speed=_get_optional(self.wind_speed_1h, i),
                    wind_gust_speed=_get_optional(self.gust_speed_1h, i),
                    wind_direction=_get_optional(self.wind_direction_3h, idx_3h),
                    sunshine=_get_optional(self.sunshine_1h, i),
                    icon=_get_optional(self.weather_icon_3h, idx_3h),
                )
            )
        return forecasts


@dataclass(frozen=True, kw_only=True)
class Forecast(MeteoSwissModel):
    """Multi-day forecast wrapper."""

    forecast: list[DayForecast]


@dataclass(frozen=True, kw_only=True)
class Weather(Forecast):
    """Full weather payload for a postal code."""

    current_weather: CurrentWeather = field(
        metadata=field_options(alias="currentWeather")
    )
    warnings_overview: list[WarningOverview] = field(
        default_factory=list, metadata=field_options(alias="warningsOverview")
    )
    warnings: list[WarningDetail] = field(default_factory=list)
    graph: Graph


@dataclass(frozen=True, kw_only=True)
class StationInformation(MeteoSwissModel):
    """Live measurement snapshot from a MeteoSwiss ground station."""

    station_id: str = field(metadata=field_options(alias="stationId"))
    time: datetime.datetime = field(
        metadata=field_options(deserialize=_parse_timestamp_ms)
    )
    temperature: float | None = field(
        default=None, metadata=field_options(deserialize=_parse_optional_float)
    )
    wind_speed: float | None = field(
        default=None,
        metadata=field_options(alias="windSpeed", deserialize=_parse_optional_float),
    )
    wind_direction: int | None = field(
        default=None,
        metadata=field_options(alias="windDirection", deserialize=_parse_optional_int),
    )
    wind_gust: float | None = field(
        default=None,
        metadata=field_options(alias="windGust", deserialize=_parse_optional_float),
    )
    precipitation: float | None = field(
        default=None, metadata=field_options(deserialize=_parse_optional_float)
    )
    humidity: int | None = field(
        default=None, metadata=field_options(deserialize=_parse_optional_int)
    )
    pressure_standard: float | None = field(
        default=None,
        metadata=field_options(
            alias="pressureStandard", deserialize=_parse_optional_float
        ),
    )
    pressure_station: float | None = field(
        default=None,
        metadata=field_options(
            alias="pressureStation", deserialize=_parse_optional_float
        ),
    )
    pressure_sea: float | None = field(
        default=None,
        metadata=field_options(alias="pressureSea", deserialize=_parse_optional_float),
    )
    sunshine: int | None = field(
        default=None, metadata=field_options(deserialize=_parse_optional_int)
    )
    dew_point: float | None = field(
        default=None,
        metadata=field_options(alias="dewPoint", deserialize=_parse_optional_float),
    )
    snow_new: int | None = field(
        default=None,
        metadata=field_options(alias="snowNew", deserialize=_parse_optional_int),
    )
    snow_total: int | None = field(
        default=None,
        metadata=field_options(alias="snowTotal", deserialize=_parse_optional_int),
    )
    global_radiation: float | None = field(
        default=None,
        metadata=field_options(
            alias="globalStrahlung", deserialize=_parse_optional_float
        ),
    )

    @property
    def wind_cardinal_direction(self) -> CardinalDirection | None:
        """Return the cardinal wind direction, if wind_direction is set."""
        if self.wind_direction is None:
            return None
        return CardinalDirection.from_degrees(self.wind_direction)


@dataclass(frozen=True, kw_only=True)
class FullOverview(MeteoSwissModel):
    """Full Swiss overview payload indexed by PLZ and station code."""

    forecast: dict[str, Forecast]
    graph: dict[str, GraphLite]
    warnings: dict[str, list[WarningDetail]]
    current_weather: dict[str, StationInformation] = field(
        metadata=field_options(alias="currentWeather")
    )


@dataclass(frozen=True, kw_only=True)
class Station(MeteoSwissModel):
    """Metadata for an automatic MeteoSwiss measurement station."""

    name: str = field(metadata=field_options(alias="Station"))
    code: str = field(metadata=field_options(alias="Abbr."))
    wigos_id: str | None = field(default=None, metadata=field_options(alias="WIGOS-ID"))
    station_type: StationType = field(metadata=field_options(alias="Station type"))
    data_owner: str = field(metadata=field_options(alias="Data Owner"))
    data_since: str | None = field(
        default=None, metadata=field_options(alias="Data since")
    )
    station_height: int = field(
        metadata=field_options(alias="Station height m a. sea level")
    )
    barometric_altitude: int | None = field(
        default=None,
        metadata=field_options(alias="Barometric altitude m a. ground"),
    )
    coordinates_east: int = field(metadata=field_options(alias="CoordinatesE"))
    coordinates_north: int = field(metadata=field_options(alias="CoordinatesN"))
    latitude: float = field(metadata=field_options(alias="Latitude"))
    longitude: float = field(metadata=field_options(alias="Longitude"))
    exposition: str | None = field(
        default=None, metadata=field_options(alias="Exposition")
    )
    canton: str = field(metadata=field_options(alias="Canton"))
    measurements: list[StationMeasurement] = field(
        default_factory=list, metadata=field_options(alias="Measurements")
    )
    link: str = field(metadata=field_options(alias="Link"))

    @classmethod
    def from_csv_row(cls, row: dict[str, str | None]) -> Station:
        """Build a Station instance from a DictReader row."""
        raw_measurements = _clean_str(row.get("Measurements"))
        measurements = (
            [
                StationMeasurement(item.strip())
                for item in raw_measurements.split(",")
                if item.strip()
            ]
            if raw_measurements is not None
            else []
        )
        return cls(
            name=(row.get("Station") or "").strip(),
            code=(row.get("Abbr.") or "").strip(),
            wigos_id=_clean_str(row.get("WIGOS-ID")),
            station_type=StationType((row.get("Station type") or "").strip()),
            data_owner=(row.get("Data Owner") or "").strip(),
            data_since=_clean_str(row.get("Data since")),
            station_height=int(
                (row.get("Station height m a. sea level") or "").strip()
            ),
            barometric_altitude=_parse_csv_optional_int(
                row.get("Barometric altitude m a. ground")
            ),
            coordinates_east=int((row.get("CoordinatesE") or "").strip()),
            coordinates_north=int((row.get("CoordinatesN") or "").strip()),
            latitude=float((row.get("Latitude") or "").strip()),
            longitude=float((row.get("Longitude") or "").strip()),
            exposition=_clean_str(row.get("Exposition")),
            canton=(row.get("Canton") or "").strip(),
            measurements=measurements,
            link=(row.get("Link") or "").strip(),
        )


@dataclass(frozen=True, kw_only=True)
class WebcamPreview(MeteoSwissModel):
    """Webcam preview metadata and base64-encoded thumbnail."""

    station_id: str = field(metadata=field_options(alias="stationId"))
    station_name: str = field(metadata=field_options(alias="stationName"))
    lat: float
    lon: float
    preview_base64: str = field(metadata=field_options(alias="previewBase64"))

    @property
    def preview_image_bytes(self) -> bytes:
        """Decode the base64 preview thumbnail into raw bytes."""
        return base64.b64decode(self.preview_base64)


@dataclass(frozen=True, kw_only=True)
class WebcamPreviews(MeteoSwissModel):
    """Collection of webcam preview entries."""

    stations: list[WebcamPreview]


@dataclass(frozen=True, kw_only=True)
class PollenStation(MeteoSwissModel):
    """Metadata for a MeteoSwiss OGD pollen monitoring station."""

    code: str
    name: str
    canton: str
    wigos_id: str | None = None
    station_type: str
    data_owner: str
    data_since: str | None = None
    station_height: float | None = None
    coordinates_east: float
    coordinates_north: float
    latitude: float
    longitude: float
    exposition: str | None = None
    link: str | None = None

    @classmethod
    def from_csv_row(
        cls,
        row: dict[str, str | None],
        *,
        language: Language = Language.EN,
    ) -> PollenStation:
        """Build a PollenStation instance from an OGD metadata CSV row."""
        lang = language.value
        return cls(
            code=(row.get("station_abbr") or "").strip(),
            name=(row.get("station_name") or "").strip(),
            canton=(row.get("station_canton") or "").strip(),
            wigos_id=_clean_str(row.get("station_wigos_id")),
            station_type=(row.get(f"station_type_{lang}") or "").strip(),
            data_owner=(row.get("station_dataowner") or "").strip(),
            data_since=_clean_str(row.get("station_data_since")),
            station_height=_parse_csv_optional_float(row.get("station_height_masl")),
            coordinates_east=float(
                (row.get("station_coordinates_lv95_east") or "").strip()
            ),
            coordinates_north=float(
                (row.get("station_coordinates_lv95_north") or "").strip()
            ),
            latitude=float((row.get("station_coordinates_wgs84_lat") or "").strip()),
            longitude=float((row.get("station_coordinates_wgs84_lon") or "").strip()),
            exposition=_clean_str(row.get(f"station_exposition_{lang}")),
            link=_clean_str(row.get(f"station_url_{lang}")),
        )


@dataclass(frozen=True, kw_only=True)
class PollenMeasurement(MeteoSwissModel):
    """Hourly pollen concentration measurements for one station."""

    station_code: str
    timestamp: datetime.datetime
    alder: float | None = None
    birch: float | None = None
    hazel: float | None = None
    beech: float | None = None
    ash: float | None = None
    oak: float | None = None
    grasses: float | None = None

    def as_dict(self) -> dict[PollenType, float | None]:
        """Return pollen concentrations keyed by PollenType."""
        return {
            PollenType.ALDER: self.alder,
            PollenType.BIRCH: self.birch,
            PollenType.HAZEL: self.hazel,
            PollenType.BEECH: self.beech,
            PollenType.ASH: self.ash,
            PollenType.OAK: self.oak,
            PollenType.GRASSES: self.grasses,
        }

    @classmethod
    def from_csv_row(cls, row: dict[str, str | None]) -> PollenMeasurement:
        """Build a PollenMeasurement from an OGD hourly CSV row."""
        raw_ts = (row.get("reference_timestamp") or "").strip()
        timestamp = datetime.datetime.strptime(raw_ts, "%d.%m.%Y %H:%M").replace(
            tzinfo=datetime.UTC
        )
        values = {
            attr: _parse_csv_optional_float(row.get(column))
            for attr, column in _POLLEN_CSV_COLUMNS
        }
        return cls(
            station_code=(row.get("station_abbr") or "").strip(),
            timestamp=timestamp,
            **values,
        )


@dataclass(frozen=True, kw_only=True)
class PollenData(MeteoSwissModel):
    """Collection of hourly pollen measurements for a station."""

    station_code: str
    measurements: list[PollenMeasurement]

    @property
    def latest(self) -> PollenMeasurement | None:
        """Return the measurement with the latest timestamp, or None if empty."""
        if not self.measurements:
            return None
        return max(self.measurements, key=lambda measurement: measurement.timestamp)
