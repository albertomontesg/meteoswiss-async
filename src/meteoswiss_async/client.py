"""Async HTTP client for the MeteoSwiss API and OGD datasets."""

from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Any, Self, TypeVar

import aiohttp
from mashumaro.exceptions import InvalidFieldValue, MissingField

from . import helpers
from .const import (
    DEFAULT_TIMEOUT,
    METEOSWISS_API_URL,
    POLLEN_HOURLY_NOW_URL_TEMPLATE,
    POLLEN_STATIONS_CSV_URL,
    STATIONS_CSV_URL,
    WEBCAM_OVERVIEW_URL,
    Language,
)
from .errors import (
    MeteoSwissApiError,
    MeteoSwissConnectionError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissTimeoutError,
)
from .model import (
    FullOverview,
    MeteoSwissModel,
    PollenData,
    PollenMeasurement,
    PollenStation,
    Station,
    StationInformation,
    StationType,
    Weather,
    WebcamPreviews,
)

__all__ = ["MeteoSwissClient"]

_ModelT = TypeVar("_ModelT", bound=MeteoSwissModel)


def _raise_for_status(response: aiohttp.ClientResponse) -> None:
    """Raise a typed MeteoSwiss error for HTTP error status codes."""
    if response.status == 404:
        raise MeteoSwissNotFoundError(
            f"Resource not found at {response.url}",
            status=response.status,
        )
    if response.status >= 400:
        raise MeteoSwissApiError(
            f"MeteoSwiss API returned HTTP {response.status} for {response.url}",
            status=response.status,
        )


def _parse_model(
    model_cls: type[_ModelT],
    data: dict[str, Any],
    source: str,
) -> _ModelT:
    """Deserialize a dict into a MeteoSwissModel, wrapping schema errors."""
    try:
        return model_cls.from_dict(data)
    except (InvalidFieldValue, MissingField, KeyError, TypeError, ValueError) as err:
        raise MeteoSwissInvalidResponseError(
            f"Failed to parse {model_cls.__name__} from {source}: {err}"
        ) from err


class MeteoSwissClient:
    """Async client for MeteoSwiss weather, station, webcam, and pollen data."""

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        *,
        language: Language = Language.EN,
        request_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._close_session = session is None
        self._language = language
        self._request_timeout = aiohttp.ClientTimeout(total=request_timeout)

    def _get_session(self) -> aiohttp.ClientSession:
        """Return the configured aiohttp session, creating one lazily if needed."""
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self._session

    async def __aenter__(self) -> Self:
        """Enter the async context manager."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit the async context manager and close owned sessions."""
        await self.close()

    async def close(self) -> None:
        """Close the underlying aiohttp session if owned by this client."""
        if self._close_session and self._session is not None:
            await self._session.close()
            self._session = None

    @asynccontextmanager
    async def _get(
        self,
        url: str,
        *,
        params: Sequence[tuple[str, str]] | None = None,
        language: Language | None = None,
    ) -> AsyncIterator[aiohttp.ClientResponse]:
        """Issue a GET request with shared timeout, header, and error handling."""
        headers = {"Accept-Language": (language or self._language).value}
        try:
            async with self._get_session().get(
                url,
                params=params,
                headers=headers,
                timeout=self._request_timeout,
            ) as response:
                _raise_for_status(response)
                yield response
        except TimeoutError as err:
            raise MeteoSwissTimeoutError(f"Request to {url} timed out") from err
        except aiohttp.ClientError as err:
            raise MeteoSwissConnectionError(f"Request to {url} failed: {err}") from err

    async def _request_json(
        self,
        url: str,
        *,
        params: Sequence[tuple[str, str]] | None = None,
        language: Language | None = None,
    ) -> dict[str, Any]:
        """Fetch a URL and validate that the response is a JSON object."""
        async with self._get(url, params=params, language=language) as response:
            try:
                data: Any = await response.json(content_type=None)
            except (aiohttp.ContentTypeError, ValueError) as err:
                raise MeteoSwissInvalidResponseError(
                    f"Invalid JSON response from {url}: {err}"
                ) from err
        if not isinstance(data, dict):
            raise MeteoSwissInvalidResponseError(
                f"Expected JSON object from {url}, got {type(data).__name__}"
            )
        return data

    async def _request_text(
        self,
        url: str,
        *,
        encoding: str = "latin_1",
        language: Language | None = None,
    ) -> str:
        """Fetch a URL and decode the body with the specified encoding."""
        async with self._get(url, language=language) as response:
            content = await response.read()
        try:
            return content.decode(encoding)
        except UnicodeDecodeError as err:
            raise MeteoSwissInvalidResponseError(
                f"Failed to decode response from {url} as {encoding}: {err}"
            ) from err

    async def get_weather(
        self,
        *,
        postal_code: str,
        language: Language | None = None,
    ) -> Weather:
        """Return current weather, forecasts, warnings, and graph data for a PLZ."""
        normalized = helpers.normalize_postal_code(postal_code)
        url = f"{METEOSWISS_API_URL}/plzDetail"
        data = await self._request_json(
            url, params=[("plz", normalized)], language=language
        )
        return _parse_model(Weather, data, url)

    async def get_stations(self) -> list[Station]:
        """Return metadata for all automatic MeteoSwiss measurement stations."""
        text = await self._request_text(STATIONS_CSV_URL, encoding="latin_1")
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=";")
            return [
                Station.from_csv_row(row)
                for row in reader
                if (row.get("Link") or "").strip()
            ]
        except (csv.Error, KeyError, TypeError, ValueError) as err:
            raise MeteoSwissInvalidResponseError(
                f"Failed to parse stations CSV from {STATIONS_CSV_URL}: {err}"
            ) from err

    async def get_station_information(self, *, station_code: str) -> StationInformation:
        """Return the latest measurement snapshot from stationOverview."""
        url = f"{METEOSWISS_API_URL}/stationOverview"
        data = await self._request_json(url, params=[("station", station_code)])
        station_data = data.get(station_code)
        if station_data is None:
            raise MeteoSwissNotFoundError(
                f"Station {station_code!r} not found",
                status=404,
            )
        if not isinstance(station_data, dict):
            raise MeteoSwissInvalidResponseError(
                f"Expected JSON object for station {station_code!r}, "
                f"got {type(station_data).__name__}"
            )
        return _parse_model(StationInformation, station_data, url)

    async def get_current_weather(self, *, station_code: str) -> StationInformation:
        """Return the latest measurement snapshot from currentweather."""
        url = f"{METEOSWISS_API_URL}/currentweather"
        data = await self._request_json(url, params=[("ws", station_code)])
        if not data:
            raise MeteoSwissNotFoundError(
                f"Station {station_code!r} not found",
                status=404,
            )
        return _parse_model(StationInformation, data, url)

    async def get_full_overview(
        self,
        *,
        postal_codes: Sequence[str],
        station_codes: Sequence[str],
        language: Language | None = None,
    ) -> FullOverview:
        """Return a batched overview for multiple postal codes and stations."""
        normalized = [helpers.normalize_postal_code(pc) for pc in postal_codes]
        params = [("plz", pc) for pc in normalized] + [
            ("ws", sc) for sc in station_codes
        ]
        url = f"{METEOSWISS_API_URL}/vorortdetail"
        data = await self._request_json(url, params=params, language=language)
        return _parse_model(FullOverview, data, url)

    async def get_webcam_previews(self) -> WebcamPreviews:
        """Return webcam preview metadata and base64 thumbnails."""
        data = await self._request_json(WEBCAM_OVERVIEW_URL)
        return _parse_model(WebcamPreviews, data, WEBCAM_OVERVIEW_URL)

    async def get_pollen_stations(
        self, *, language: Language | None = None
    ) -> list[PollenStation]:
        """Return metadata for all MeteoSwiss OGD pollen stations."""
        selected_language = language or self._language
        text = await self._request_text(POLLEN_STATIONS_CSV_URL, encoding="latin_1")
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=";")
            return [
                PollenStation.from_csv_row(row, language=selected_language)
                for row in reader
                if (row.get("station_abbr") or "").strip()
            ]
        except (csv.Error, KeyError, TypeError, ValueError) as err:
            raise MeteoSwissInvalidResponseError(
                f"Failed to parse pollen stations CSV from "
                f"{POLLEN_STATIONS_CSV_URL}: {err}"
            ) from err

    async def get_pollen_data(self, *, station_code: str) -> PollenData:
        """Return current hourly pollen measurements for a station code."""
        url = POLLEN_HOURLY_NOW_URL_TEMPLATE.format(station=station_code.lower())
        text = await self._request_text(url, encoding="latin_1")
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=";")
            measurements = [
                PollenMeasurement.from_csv_row(row)
                for row in reader
                if (row.get("station_abbr") or "").strip()
                and (row.get("reference_timestamp") or "").strip()
            ]
        except (csv.Error, KeyError, TypeError, ValueError) as err:
            raise MeteoSwissInvalidResponseError(
                f"Failed to parse pollen data CSV from {url}: {err}"
            ) from err
        return PollenData(station_code=station_code.upper(), measurements=measurements)

    async def find_nearest_station(
        self,
        *,
        latitude: float,
        longitude: float,
        stations: Sequence[Station] | None = None,
        station_type: StationType | None = None,
    ) -> Station:
        """Find the nearest measurement station, fetching stations if omitted."""
        if stations is None:
            stations = await self.get_stations()
        return helpers.find_nearest_station(
            stations,
            latitude=latitude,
            longitude=longitude,
            station_type=station_type,
        )

    async def find_nearest_pollen_station(
        self,
        *,
        latitude: float,
        longitude: float,
        stations: Sequence[PollenStation] | None = None,
    ) -> PollenStation:
        """Find the nearest pollen station, fetching stations if omitted."""
        if stations is None:
            stations = await self.get_pollen_stations()
        return helpers.find_nearest_pollen_station(
            stations,
            latitude=latitude,
            longitude=longitude,
        )
