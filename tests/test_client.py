"""Tests for MeteoSwissClient."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aioresponses import aioresponses
from yarl import URL

from meteoswiss_async import (
    CardinalDirection,
    Condition,
    Language,
    MeteoSwissApiError,
    MeteoSwissClient,
    MeteoSwissConnectionError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissTimeoutError,
    StationType,
    WarnType,
)
from meteoswiss_async.const import (
    METEOSWISS_API_URL,
    POLLEN_HOURLY_NOW_URL_TEMPLATE,
    POLLEN_STATIONS_CSV_URL,
    STATIONS_CSV_URL,
    WEBCAM_OVERVIEW_URL,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"

_NEEDS_STREAM_WRITER = (
    "stream_writer" in inspect.signature(aiohttp.ClientResponse.__init__).parameters
)


class _DummyStreamWriter:
    output_size = 0


class _CompatClientResponse(aiohttp.ClientResponse):
    """Compatibility wrapper for aioresponses 0.7.9 under aiohttp >= 3.14."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if _NEEDS_STREAM_WRITER and "stream_writer" not in kwargs:
            kwargs["stream_writer"] = _DummyStreamWriter()
        super().__init__(*args, **kwargs)


class _MockResponses(aioresponses):
    """aioresponses subclass defaulting response_class for aiohttp >= 3.14."""

    def add(self, *args: Any, **kwargs: Any) -> None:
        if _NEEDS_STREAM_WRITER and kwargs.get("response_class") is None:
            kwargs["response_class"] = _CompatClientResponse
        super().add(*args, **kwargs)


def _load_bytes(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def _load_json(name: str) -> dict[str, Any]:
    data: Any = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


async def test_injected_session_is_not_closed() -> None:
    """Client must never close an externally injected aiohttp.ClientSession."""
    session = aiohttp.ClientSession()
    url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    try:
        with _MockResponses() as mocked:
            mocked.get(url, payload=_load_json("current_weather.json"))
            async with MeteoSwissClient(session=session) as client:
                info = await client.get_current_weather(station_code="KLO")
                assert info.station_id == "KLO"
            await client.close()
        assert not session.closed
    finally:
        await session.close()


async def test_owned_session_lifecycle() -> None:
    """Owned session is created lazily, reused across calls, and closed once."""
    client = MeteoSwissClient()
    assert client._session is None
    await client.close()  # Safe before any request.

    weather_url = f"{METEOSWISS_API_URL}/plzDetail?plz=800100"
    current_url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(weather_url, payload=_load_json("plz_detail.json"))
        mocked.get(current_url, payload=_load_json("current_weather.json"))
        async with client:
            await client.get_weather(postal_code="8001")
            first_session: aiohttp.ClientSession | None = client._get_session()
            assert first_session is not None
            await client.get_current_weather(station_code="KLO")
            assert client._get_session() is first_session
        assert first_session.closed
        assert client._session is None
        await client.close()  # Safe when called again.


@pytest.mark.parametrize("postal_code", ["8001", "800100"])
async def test_get_weather_happy_path(postal_code: str) -> None:
    """get_weather normalizes 4- and 6-digit PLZ codes and parses full payloads."""
    url = f"{METEOSWISS_API_URL}/plzDetail?plz=800100"
    with _MockResponses() as mocked:
        mocked.get(url, payload=_load_json("plz_detail.json"))
        async with MeteoSwissClient() as client:
            weather = await client.get_weather(postal_code=postal_code)

    assert weather.current_weather.temperature == 9.2
    assert weather.current_weather.condition is Condition.CLEAR_NIGHT
    assert len(weather.forecast) == 3
    assert [w.warn_type for w in weather.warnings_overview] == [
        WarnType.RAIN,
        WarnType.AVALANCHE,
    ]
    assert len(weather.warnings) == 2
    assert weather.warnings[0].text == "Heavy rain expected in the Zurich region."
    assert weather.warnings[1].text is None
    assert weather.warnings[1].region_id == 4222
    assert len(weather.graph.hourly_forecasts) == 6


async def test_get_stations_happy_path() -> None:
    """get_stations decodes latin_1 CSV, skips footer rows, and handles empty cells."""
    with _MockResponses() as mocked:
        mocked.get(STATIONS_CSV_URL, body=_load_bytes("stations.csv"))
        async with MeteoSwissClient() as client:
            stations = await client.get_stations()

    assert [s.code for s in stations] == ["BER", "SMA", "KLO", "VSANZ"]
    by_code = {s.code: s for s in stations}
    assert by_code["SMA"].name == "Zürich / Fluntern"
    assert by_code["SMA"].station_type is StationType.WEATHER_STATION
    assert by_code["VSANZ"].name == "Anzère"
    assert by_code["VSANZ"].station_type is StationType.PRECIPITATION_STATION
    assert by_code["VSANZ"].barometric_altitude is None
    assert by_code["VSANZ"].exposition is None


async def test_get_station_information_happy_path() -> None:
    """get_station_information parses globalStrahlung and normalizes 32767 sentinels."""
    url = f"{METEOSWISS_API_URL}/stationOverview?station=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload=_load_json("station_overview.json"))
        async with MeteoSwissClient() as client:
            info = await client.get_station_information(station_code="KLO")

    assert info.station_id == "KLO"
    assert info.temperature == 8.4
    assert info.global_radiation == 2.0
    assert info.snow_new is None
    assert info.snow_total is None
    assert info.wind_cardinal_direction is CardinalDirection.WSW


async def test_get_current_weather_happy_path() -> None:
    """get_current_weather parses top-level station observation JSON."""
    url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload=_load_json("current_weather.json"))
        async with MeteoSwissClient() as client:
            info = await client.get_current_weather(station_code="KLO")

    assert info.station_id == "KLO"
    assert info.humidity == 81
    assert info.snow_new is None
    assert info.global_radiation == 2.0


async def test_get_full_overview_happy_path() -> None:
    """get_full_overview normalizes postal codes and parses GraphLite data."""
    url = f"{METEOSWISS_API_URL}/vorortdetail?plz=815200&ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload=_load_json("vorortdetail.json"))
        async with MeteoSwissClient() as client:
            overview = await client.get_full_overview(
                postal_codes=["8152"],
                station_codes=["KLO"],
            )

    assert "815200" in overview.forecast
    assert len(overview.forecast["815200"].forecast) == 2
    assert overview.graph["815200"].precipitation_mean_1h == [0.4, 0.8, 0.0]
    assert overview.current_weather["KLO"].global_radiation == 2.0
    assert len(overview.warnings["815200"]) == 1


async def test_get_webcam_previews_happy_path() -> None:
    """get_webcam_previews parses thumbnails and exposes valid JPEG bytes."""
    with _MockResponses() as mocked:
        mocked.get(WEBCAM_OVERVIEW_URL, payload=_load_json("webcam_overview.json"))
        async with MeteoSwissClient() as client:
            previews = await client.get_webcam_previews()

    assert len(previews.stations) == 1
    biv = previews.stations[0]
    assert biv.station_id == "BIV"
    assert biv.station_name == "Bivio"
    assert biv.preview_image_bytes.startswith(b"\xff\xd8\xff")
    assert biv.preview_image_bytes.endswith(b"\xff\xd9")


async def test_get_pollen_stations_localization_and_blank_rows() -> None:
    """get_pollen_stations respects default/override language and skips blank rows."""
    raw = _load_bytes("pollen_stations.csv") + b"\n;;;;;;;;;;;;;;;;;;;;;;;\n"
    with _MockResponses() as mocked:
        mocked.get(POLLEN_STATIONS_CSV_URL, body=raw, repeat=True)
        async with MeteoSwissClient(language=Language.DE) as client:
            de_stations = await client.get_pollen_stations()
            en_stations = await client.get_pollen_stations(language=Language.EN)
            fr_stations = await client.get_pollen_stations(language=Language.FR)
            it_stations = await client.get_pollen_stations(language=Language.IT)

    assert [s.code for s in de_stations] == ["PBE", "PZH"]
    assert de_stations[1].name == "Zürich"
    assert de_stations[0].station_type == "Pollenstationen - Messwerte"
    assert en_stations[0].station_type == "Pollen stations - Measured values"
    assert fr_stations[0].station_type == "Stations pollen - Valeurs mesurées"
    assert it_stations[0].station_type == "Stazioni pollini - Valori misurati"


async def test_get_pollen_data_happy_path() -> None:
    """get_pollen_data lowercases station code in URL and uppercases on model."""
    url = POLLEN_HOURLY_NOW_URL_TEMPLATE.format(station="pbe")
    raw = _load_bytes("pollen_pbe_h_now.csv") + b"\nPBE;;0;0;0;0;0;0;0\n"
    with _MockResponses() as mocked:
        mocked.get(url, body=raw)
        async with MeteoSwissClient() as client:
            data = await client.get_pollen_data(station_code="PBE")

    assert data.station_code == "PBE"
    assert len(data.measurements) == 3
    assert data.measurements[1].grasses is None
    assert data.measurements[1].beech is None
    assert data.latest is not None
    assert data.latest.hazel == 3.0


async def test_find_nearest_station_fetch_and_prefetched() -> None:
    """find_nearest_station fetches when omitted and reuses provided stations."""
    with _MockResponses() as mocked:
        mocked.get(STATIONS_CSV_URL, body=_load_bytes("stations.csv"))
        async with MeteoSwissClient() as client:
            fetched = await client.find_nearest_station(
                latitude=46.305,
                longitude=7.408,
                station_type=StationType.WEATHER_STATION,
            )
            mocked.get(STATIONS_CSV_URL, body=_load_bytes("stations.csv"))
            stations = await client.get_stations()
            prefetched = await client.find_nearest_station(
                latitude=46.305,
                longitude=7.408,
                stations=stations,
                station_type=StationType.PRECIPITATION_STATION,
            )

    assert fetched.code == "BER"
    assert prefetched.code == "VSANZ"


async def test_find_nearest_pollen_station_fetch_and_prefetched() -> None:
    """find_nearest_pollen_station fetches when omitted and reuses provided list."""
    with _MockResponses() as mocked:
        mocked.get(POLLEN_STATIONS_CSV_URL, body=_load_bytes("pollen_stations.csv"))
        async with MeteoSwissClient() as client:
            fetched = await client.find_nearest_pollen_station(
                latitude=47.377,
                longitude=8.542,
            )
            mocked.get(POLLEN_STATIONS_CSV_URL, body=_load_bytes("pollen_stations.csv"))
            stations = await client.get_pollen_stations()
            prefetched = await client.find_nearest_pollen_station(
                latitude=46.948,
                longitude=7.447,
                stations=stations,
            )

    assert fetched.code == "PZH"
    assert prefetched.code == "PBE"


async def test_accept_language_header_default_and_override() -> None:
    """Accept-Language header reflects client default and per-call override."""
    weather_url = f"{METEOSWISS_API_URL}/plzDetail?plz=815200"
    overview_url = f"{METEOSWISS_API_URL}/vorortdetail?plz=815200&ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(weather_url, payload=_load_json("plz_detail.json"), repeat=True)
        mocked.get(overview_url, payload=_load_json("vorortdetail.json"), repeat=True)
        async with MeteoSwissClient(language=Language.FR) as client:
            await client.get_weather(postal_code="8152")
            await client.get_weather(postal_code="8152", language=Language.IT)
            await client.get_full_overview(postal_codes=["8152"], station_codes=["KLO"])
            await client.get_full_overview(
                postal_codes=["8152"],
                station_codes=["KLO"],
                language=Language.DE,
            )

        weather_calls = mocked.requests[("GET", URL(weather_url))]
        assert weather_calls[0].kwargs["headers"] == {"Accept-Language": "fr"}
        assert weather_calls[1].kwargs["headers"] == {"Accept-Language": "it"}

        overview_calls = mocked.requests[("GET", URL(overview_url))]
        assert overview_calls[0].kwargs["headers"] == {"Accept-Language": "fr"}
        assert overview_calls[1].kwargs["headers"] == {"Accept-Language": "de"}


async def test_http_404_raises_not_found() -> None:
    """HTTP 404 raises MeteoSwissNotFoundError with status 404."""
    url = f"{METEOSWISS_API_URL}/plzDetail?plz=999900"
    with _MockResponses() as mocked:
        mocked.get(url, status=404)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissNotFoundError) as exc_info:
                await client.get_weather(postal_code="9999")
    assert exc_info.value.status == 404


async def test_http_500_raises_api_error() -> None:
    """HTTP 500 raises MeteoSwissApiError with status 500."""
    url = f"{METEOSWISS_API_URL}/plzDetail?plz=800100"
    with _MockResponses() as mocked:
        mocked.get(url, status=500)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissApiError) as exc_info:
                await client.get_weather(postal_code="8001")
    assert exc_info.value.status == 500


async def test_station_overview_missing_station_raises_not_found() -> None:
    """Missing station entry in stationOverview raises MeteoSwissNotFoundError."""
    url = f"{METEOSWISS_API_URL}/stationOverview?station=ZZZ"
    with _MockResponses() as mocked:
        mocked.get(url, payload={"ZZZ": None})
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissNotFoundError) as exc_info:
                await client.get_station_information(station_code="ZZZ")
    assert exc_info.value.status == 404


async def test_station_overview_non_dict_raises_invalid_response() -> None:
    """Non-dict station value in stationOverview raises MeteoSwissInvalidResponseError."""
    url = f"{METEOSWISS_API_URL}/stationOverview?station=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload={"KLO": "bad"})
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_station_information(station_code="KLO")


async def test_current_weather_empty_dict_raises_not_found() -> None:
    """Empty JSON object from currentweather raises MeteoSwissNotFoundError."""
    url = f"{METEOSWISS_API_URL}/currentweather?ws=ZZZ"
    with _MockResponses() as mocked:
        mocked.get(url, payload={})
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissNotFoundError) as exc_info:
                await client.get_current_weather(station_code="ZZZ")
    assert exc_info.value.status == 404


async def test_timeout_raises_timeout_error() -> None:
    """TimeoutError is translated to MeteoSwissTimeoutError."""
    url = f"{METEOSWISS_API_URL}/plzDetail?plz=800100"
    with _MockResponses() as mocked:
        mocked.get(url, exception=TimeoutError("timed out"))
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissTimeoutError):
                await client.get_weather(postal_code="8001")


async def test_client_connection_error_raises_connection_error() -> None:
    """aiohttp.ClientConnectionError is translated to MeteoSwissConnectionError."""
    url = f"{METEOSWISS_API_URL}/plzDetail?plz=800100"
    with _MockResponses() as mocked:
        mocked.get(url, exception=aiohttp.ClientConnectionError("boom"))
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissConnectionError):
                await client.get_weather(postal_code="8001")


async def test_invalid_json_raises_invalid_response() -> None:
    """Unparseable JSON raises MeteoSwissInvalidResponseError."""
    url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, body="not valid json", content_type="application/json")
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_current_weather(station_code="KLO")


async def test_json_list_raises_invalid_response() -> None:
    """Top-level JSON list instead of object raises MeteoSwissInvalidResponseError."""
    url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload=[1, 2, 3])
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_current_weather(station_code="KLO")


async def test_invalid_model_schema_raises_invalid_response() -> None:
    """Missing required fields raise MeteoSwissInvalidResponseError."""
    url = f"{METEOSWISS_API_URL}/currentweather?ws=KLO"
    with _MockResponses() as mocked:
        mocked.get(url, payload={"stationId": "KLO"})
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_current_weather(station_code="KLO")


async def test_request_text_decode_error_raises_invalid_response() -> None:
    """Invalid byte sequence for requested encoding raises MeteoSwissInvalidResponseError."""
    with _MockResponses() as mocked:
        mocked.get(STATIONS_CSV_URL, body=b"\xff\xfe")
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client._request_text(STATIONS_CSV_URL, encoding="utf-8")


async def test_invalid_stations_csv_raises_invalid_response() -> None:
    """Malformed stations CSV row raises MeteoSwissInvalidResponseError."""
    bad_csv = (
        '"Station";"Abbr.";"WIGOS-ID";"Station type";"Data Owner";"Data since";'
        '"Station height m a. sea level";"Barometric altitude m a. ground";'
        '"CoordinatesE";"CoordinatesN";"Latitude";"Longitude";"Exposition";"Canton";'
        '"Measurements";"Link"\n'
        '"Broken";"BRK";;"Weather station";"MeteoSwiss";;not-an-int;;'
        '1;2;47.0;8.0;;"ZH";"Temperature";"https://example.com"\n'
    )
    with _MockResponses() as mocked:
        mocked.get(STATIONS_CSV_URL, body=bad_csv.encode("latin_1"))
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_stations()


async def test_invalid_pollen_stations_csv_raises_invalid_response() -> None:
    """Malformed pollen stations CSV row raises MeteoSwissInvalidResponseError."""
    bad_csv = (
        "station_abbr;station_name;station_canton;station_wigos_id;"
        "station_type_en;station_dataowner;station_data_since;station_height_masl;"
        "station_coordinates_lv95_east;station_coordinates_lv95_north;"
        "station_coordinates_wgs84_lat;station_coordinates_wgs84_lon\n"
        "PBE;Bern;BE;;Pollen;MeteoSwiss;;546.0;not-a-float;1200000.0;46.9;7.4\n"
    )
    with _MockResponses() as mocked:
        mocked.get(POLLEN_STATIONS_CSV_URL, body=bad_csv.encode("latin_1"))
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_pollen_stations()


async def test_invalid_pollen_data_csv_raises_invalid_response() -> None:
    """Malformed pollen data CSV row raises MeteoSwissInvalidResponseError."""
    url = POLLEN_HOURLY_NOW_URL_TEMPLATE.format(station="pbe")
    bad_csv = (
        "station_abbr;reference_timestamp;kabetuh0;khpoach0;kaalnuh0;"
        "kacoryh0;kafaguh0;kafraxh0;kaquerh0\n"
        "PBE;not-a-date;0;0;0;0;0;0;0\n"
    )
    with _MockResponses() as mocked:
        mocked.get(url, body=bad_csv.encode("latin_1"))
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_pollen_data(station_code="PBE")


async def test_get_weather_invalid_postal_code_raises_value_error() -> None:
    """Invalid postal codes raise ValueError before issuing a network call."""
    async with MeteoSwissClient() as client:
        with pytest.raises(ValueError, match="Invalid Swiss postal code"):
            await client.get_weather(postal_code="12")
