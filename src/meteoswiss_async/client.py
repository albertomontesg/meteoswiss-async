"""Async HTTP client for the MeteoSwiss API and OGD datasets."""

from __future__ import annotations

import csv
import html
import io
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Any, Self, TypeVar

import aiohttp
from mashumaro.exceptions import InvalidFieldValue, MissingField

from . import _xml, helpers
from .const import (
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT_PREFIX,
    GEO_ADMIN_IDENTIFY_URL,
    GEO_ADMIN_SEARCH_URL,
    METEOSWISS_API_URL,
    PACKAGE_VERSION,
    POLLEN_HOURLY_NOW_URL_TEMPLATE,
    POLLEN_STATIONS_CSV_URL,
    STATIONS_CSV_URL,
    SWISSTOPO_PLZ_LAYER,
    WEBCAM_OVERVIEW_URL,
    Language,
)
from .errors import (
    MeteoSwissApiError,
    MeteoSwissConnectionError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissRateLimitError,
    MeteoSwissTimeoutError,
)
from .model import (
    FullOverview,
    Location,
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
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_LEADING_PLZ_RE = re.compile(r"^(\d{4})\s*(.*)$")
_ZIPCODE_LABEL_RE = re.compile(r"^(\d{4})\s*-\s*(.+)$")
_GG25_LABEL_RE = re.compile(r"^(.+?)\s*\(([A-Z]{2})\)$")


def _strip_html(value: str) -> str:
    """Remove HTML tags, unescape entities, and strip surrounding whitespace."""
    return html.unescape(_HTML_TAG_RE.sub("", value)).strip()


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a numeric Retry-After header value into seconds."""
    if value is None:
        return None
    try:
        return float(value.strip())
    except ValueError:
        return None


def _raise_for_status(response: aiohttp.ClientResponse) -> None:
    """Raise a typed MeteoSwiss error for HTTP error status codes."""
    if response.status == 429:
        raise MeteoSwissRateLimitError(
            f"Rate limit exceeded for {response.url}",
            status=429,
            retry_after=_parse_retry_after(response.headers.get("Retry-After")),
        )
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


def _extract_results_list(data: dict[str, Any], source: str) -> list[Any]:
    """Validate and return the 'results' list from a geo.admin.ch payload."""
    results = data.get("results")
    if not isinstance(results, list):
        raise MeteoSwissInvalidResponseError(
            f"Expected 'results' list from {source}, got {type(results).__name__}"
        )
    return results


def _extract_coords(attrs: dict[str, Any], source: str) -> tuple[float, float]:
    """Extract WGS84 (latitude, longitude) floats from geo.admin.ch attrs."""
    if "lat" not in attrs or "lon" not in attrs:
        raise MeteoSwissInvalidResponseError(
            f"Missing lat/lon attributes in result from {source}"
        )
    try:
        return float(attrs["lat"]), float(attrs["lon"])
    except (TypeError, ValueError) as err:
        raise MeteoSwissInvalidResponseError(
            f"Invalid lat/lon attributes in result from {source}: {err}"
        ) from err


def _parse_featuresearch_location(
    attrs: dict[str, Any], source: str
) -> Location | None:
    """Parse a single Swisstopo PLZ featuresearch result into a Location."""
    lat, lon = _extract_coords(attrs, source)
    raw_label = _strip_html(str(attrs.get("label") or ""))
    raw_detail = _strip_html(str(attrs.get("detail") or ""))

    plz_4 = ""
    name = ""
    if len(raw_label) == 4 and raw_label.isascii() and raw_label.isdigit():
        plz_4 = raw_label
        detail_match = _LEADING_PLZ_RE.match(raw_detail)
        if detail_match and detail_match.group(1) == plz_4:
            name = detail_match.group(2).strip()
        else:
            name = raw_detail
    else:
        detail_match = _LEADING_PLZ_RE.match(raw_detail)
        if detail_match:
            plz_4 = detail_match.group(1)
            name = detail_match.group(2).strip()

    if not plz_4 or not name:
        return None
    if name == name.lower():
        name = name.title()
    return Location(
        postal_code=plz_4,
        plz=f"{plz_4}00",
        name=name,
        canton=None,
        latitude=lat,
        longitude=lon,
    )


class MeteoSwissClient:
    """Async client for MeteoSwiss weather, station, webcam, and pollen data."""

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        *,
        language: Language = Language.EN,
        request_timeout: float = DEFAULT_TIMEOUT,
        user_agent: str | None = None,
    ) -> None:
        self._session = session
        self._close_session = session is None
        self._language = language
        self._request_timeout = aiohttp.ClientTimeout(total=request_timeout)
        self._user_agent = (
            user_agent or f"{DEFAULT_USER_AGENT_PREFIX}/{PACKAGE_VERSION}"
        )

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
        accept: str | None = None,
    ) -> AsyncIterator[aiohttp.ClientResponse]:
        """Issue a GET request with shared timeout, header, and error handling."""
        headers = {
            "Accept-Language": (language or self._language).value,
            "User-Agent": self._user_agent,
        }
        if accept is not None:
            headers["Accept"] = accept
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
        allow_empty: bool = False,
    ) -> dict[str, Any]:
        """Fetch a URL and validate that the response is a JSON or XML object."""
        async with self._get(
            url, params=params, language=language, accept="application/json"
        ) as response:
            raw_text = await response.text()
            content_type = response.content_type or ""
        if not raw_text.strip():
            if allow_empty:
                return {}
            raise MeteoSwissInvalidResponseError(f"Empty response from {url}")
        if "xml" in content_type.lower() or raw_text.lstrip().startswith("<"):
            try:
                data: Any = _xml.parse_jackson_xml(raw_text)
            except (ET.ParseError, ValueError) as err:
                raise MeteoSwissInvalidResponseError(
                    f"Invalid XML response from {url}: {err}"
                ) from err
        else:
            try:
                data = json.loads(raw_text)
            except ValueError as err:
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
        code = helpers.normalize_station_code(station_code)
        url = f"{METEOSWISS_API_URL}/stationOverview"
        data = await self._request_json(url, params=[("station", code)])
        station_data = data.get(code)
        if station_data is None:
            raise MeteoSwissNotFoundError(
                f"Station {code!r} not found",
                status=404,
            )
        if not isinstance(station_data, dict):
            raise MeteoSwissInvalidResponseError(
                f"Expected JSON object for station {code!r}, "
                f"got {type(station_data).__name__}"
            )
        return _parse_model(StationInformation, station_data, url)

    async def get_stations_information(
        self, *, station_codes: Sequence[str]
    ) -> dict[str, StationInformation | None]:
        """Return the latest measurement snapshots for multiple stations."""
        normalized = [helpers.normalize_station_code(sc) for sc in station_codes]
        if not normalized:
            return {}
        url = f"{METEOSWISS_API_URL}/stationOverview"
        data = await self._request_json(url, params=[("station", ",".join(normalized))])
        result: dict[str, StationInformation | None] = {}
        for code in normalized:
            station_data = data.get(code)
            if station_data is None:
                result[code] = None
            elif isinstance(station_data, dict):
                result[code] = _parse_model(StationInformation, station_data, url)
            else:
                raise MeteoSwissInvalidResponseError(
                    f"Expected JSON object or null for station {code!r}, "
                    f"got {type(station_data).__name__}"
                )
        return result

    async def get_current_weather(self, *, station_code: str) -> StationInformation:
        """Return the latest measurement snapshot from currentweather."""
        code = helpers.normalize_station_code(station_code)
        url = f"{METEOSWISS_API_URL}/currentweather"
        data = await self._request_json(url, params=[("ws", code)], allow_empty=True)
        if not data:
            raise MeteoSwissNotFoundError(
                f"Station {code!r} not found",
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
        normalized_plz = [helpers.normalize_postal_code(pc) for pc in postal_codes]
        normalized_stations = [
            helpers.normalize_station_code(sc) for sc in station_codes
        ]
        params = [("plz", pc) for pc in normalized_plz] + [
            ("ws", sc) for sc in normalized_stations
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
        code = helpers.normalize_station_code(station_code)
        url = POLLEN_HOURLY_NOW_URL_TEMPLATE.format(station=code.lower())
        try:
            text = await self._request_text(url, encoding="latin_1")
        except MeteoSwissApiError as err:
            if err.status == 403:
                raise MeteoSwissNotFoundError(
                    f"Pollen station {code!r} not found",
                    status=403,
                ) from err
            raise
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
        return PollenData(station_code=code, measurements=measurements)

    async def resolve_postal_code(
        self, *, latitude: float, longitude: float
    ) -> Location:
        """Resolve WGS84 coordinates to a Swiss postal code via geo.admin.ch."""
        params = [
            ("geometryType", "esriGeometryPoint"),
            ("geometry", f"{longitude},{latitude}"),
            ("sr", "4326"),
            ("layers", f"all:{SWISSTOPO_PLZ_LAYER}"),
            ("tolerance", "0"),
            ("returnGeometry", "false"),
        ]
        data = await self._request_json(GEO_ADMIN_IDENTIFY_URL, params=params)
        results = _extract_results_list(data, GEO_ADMIN_IDENTIFY_URL)
        if not results:
            raise MeteoSwissNotFoundError(
                f"No Swiss postal code found for ({latitude}, {longitude})",
                status=404,
            )
        first = results[0]
        if not isinstance(first, dict) or not isinstance(first.get("attributes"), dict):
            raise MeteoSwissInvalidResponseError(
                f"Malformed identify result from {GEO_ADMIN_IDENTIFY_URL}"
            )
        attrs = first["attributes"]
        try:
            raw_plz = attrs["plz"]
            raw_name = attrs["langtext"]
            if raw_plz is None or raw_name is None:
                raise ValueError("plz and langtext must not be null")
            plz_4 = str(raw_plz).strip().zfill(4)
            raw_zusziff = attrs.get("zusziff")
            zusziff = (
                str(raw_zusziff).strip().zfill(2)
                if raw_zusziff is not None and str(raw_zusziff).strip() != ""
                else "00"
            )
            name = str(raw_name).strip()
            if not name:
                raise ValueError("langtext must not be empty")
            return Location(
                postal_code=plz_4,
                plz=f"{plz_4}{zusziff}",
                name=name,
                canton=None,
                latitude=latitude,
                longitude=longitude,
            )
        except (KeyError, TypeError, ValueError) as err:
            raise MeteoSwissInvalidResponseError(
                f"Failed to parse postal code attributes from "
                f"{GEO_ADMIN_IDENTIFY_URL}: {err}"
            ) from err

    async def search_locations(self, *, query: str, limit: int = 5) -> list[Location]:
        """Search Swiss postal codes and localities via geo.admin.ch."""
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Location search query must not be empty")
        if limit < 1:
            raise ValueError("limit must be at least 1")

        feature_params = [
            ("searchText", cleaned),
            ("type", "featuresearch"),
            ("features", SWISSTOPO_PLZ_LAYER),
            ("limit", str(limit)),
        ]
        feature_data = await self._request_json(
            GEO_ADMIN_SEARCH_URL, params=feature_params
        )
        feature_results = _extract_results_list(feature_data, GEO_ADMIN_SEARCH_URL)

        locations: list[Location] = []
        seen: set[tuple[str, str]] = set()
        for item in feature_results:
            if not isinstance(item, dict) or not isinstance(item.get("attrs"), dict):
                raise MeteoSwissInvalidResponseError(
                    f"Malformed search result from {GEO_ADMIN_SEARCH_URL}"
                )
            loc = _parse_featuresearch_location(item["attrs"], GEO_ADMIN_SEARCH_URL)
            if loc is None:
                continue
            key = (loc.plz, loc.name.lower())
            if key not in seen:
                seen.add(key)
                locations.append(loc)
                if len(locations) >= limit:
                    return locations

        if locations:
            return locations

        fallback_params = [
            ("searchText", cleaned),
            ("type", "locations"),
            ("origins", "zipcode,gg25"),
            ("limit", str(limit)),
        ]
        fallback_data = await self._request_json(
            GEO_ADMIN_SEARCH_URL, params=fallback_params
        )
        fallback_results = _extract_results_list(fallback_data, GEO_ADMIN_SEARCH_URL)

        for item in fallback_results:
            if not isinstance(item, dict) or not isinstance(item.get("attrs"), dict):
                raise MeteoSwissInvalidResponseError(
                    f"Malformed search result from {GEO_ADMIN_SEARCH_URL}"
                )
            attrs = item["attrs"]
            lat, lon = _extract_coords(attrs, GEO_ADMIN_SEARCH_URL)
            origin = attrs.get("origin")
            label = _strip_html(str(attrs.get("label") or ""))
            if not label:
                continue

            candidate: Location | None = None
            if origin == "zipcode":
                zip_match = _ZIPCODE_LABEL_RE.match(label)
                if zip_match:
                    plz_4 = zip_match.group(1)
                    name = zip_match.group(2).strip()
                    candidate = Location(
                        postal_code=plz_4,
                        plz=f"{plz_4}00",
                        name=name,
                        canton=None,
                        latitude=lat,
                        longitude=lon,
                    )
            elif origin == "gg25":
                gg_match = _GG25_LABEL_RE.match(label)
                if gg_match:
                    parsed_name = gg_match.group(1).strip()
                    canton: str | None = gg_match.group(2)
                else:
                    parsed_name = label
                    canton = None
                try:
                    resolved = await self.resolve_postal_code(
                        latitude=lat, longitude=lon
                    )
                except MeteoSwissNotFoundError:
                    continue
                candidate = Location(
                    postal_code=resolved.postal_code,
                    plz=resolved.plz,
                    name=resolved.name or parsed_name,
                    canton=canton,
                    latitude=lat,
                    longitude=lon,
                )

            if candidate is None:
                continue
            key = (candidate.plz, candidate.name.lower())
            if key not in seen:
                seen.add(key)
                locations.append(candidate)
                if len(locations) >= limit:
                    break

        return locations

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
