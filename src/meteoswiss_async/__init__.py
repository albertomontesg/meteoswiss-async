"""Async Python client for the MeteoSwiss API and OGD datasets."""

from __future__ import annotations

__version__ = "0.2.0"
__author__ = "albertomontesg <al.montes.gomez@gmail.com>"

from .client import MeteoSwissClient
from .const import Language
from .errors import (
    MeteoSwissApiError,
    MeteoSwissConnectionError,
    MeteoSwissError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissTimeoutError,
)
from .helpers import (
    find_nearest_pollen_station,
    find_nearest_station,
    haversine_distance_km,
    normalize_postal_code,
)
from .model import (
    CardinalDirection,
    Condition,
    CurrentWeather,
    DayForecast,
    Forecast,
    FullOverview,
    Graph,
    GraphLite,
    HourlyForecast,
    Icon,
    MeteoSwissModel,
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
    WarningLink,
    WarningOverview,
    WarnType,
    Weather,
    WebcamPreview,
    WebcamPreviews,
)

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
    "Language",
    "MeteoSwissApiError",
    "MeteoSwissClient",
    "MeteoSwissConnectionError",
    "MeteoSwissError",
    "MeteoSwissInvalidResponseError",
    "MeteoSwissModel",
    "MeteoSwissNotFoundError",
    "MeteoSwissTimeoutError",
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
    "find_nearest_pollen_station",
    "find_nearest_station",
    "haversine_distance_km",
    "normalize_postal_code",
]
