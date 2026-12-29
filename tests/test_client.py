"""Tests for MeteoSwissClient using real aiohttp TestServer instances."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from meteoswiss_async import (
    CardinalDirection,
    Condition,
    Language,
    Location,
    MeteoSwissApiError,
    MeteoSwissClient,
    MeteoSwissConnectionError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissRateLimitError,
    MeteoSwissTimeoutError,
    StationType,
    WarnType,
)
from meteoswiss_async.const import DEFAULT_USER_AGENT_PREFIX, PACKAGE_VERSION

FIXTURES_DIR = Path(__file__).parent / "fixtures"

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def _load_bytes(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def _load_text(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def _load_json(name: str) -> dict[str, Any]:
    data: Any = json.loads(_load_text(name))
    assert isinstance(data, dict)
    return data


async def _start_server(routes: list[tuple[str, Handler]]) -> TestServer:
    app = web.Application()
    for path, handler in routes:
        app.router.add_get(path, handler)
    server = TestServer(app)
    await server.start_server()
    return server


def _patch_api_base(monkeypatch: pytest.MonkeyPatch, server: TestServer) -> str:
    base = str(server.make_url("/v1"))
    monkeypatch.setattr("meteoswiss_async.client.METEOSWISS_API_URL", base)
    return base


async def test_injected_session_is_not_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Client must never close an externally injected aiohttp.ClientSession."""

    async def handler(_request: web.Request) -> web.Response:
        return web.json_response(_load_json("current_weather.json"))

    server = await _start_server([("/v1/currentweather", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with aiohttp.ClientSession() as session:
            async with MeteoSwissClient(session=session) as client:
                info = await client.get_current_weather(station_code="KLO")
                assert info.station_id == "KLO"
            await client.close()
            assert not session.closed
    finally:
        await server.close()


async def test_owned_session_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Owned session is created lazily, reused across calls, and closed once."""

    async def weather_handler(_request: web.Request) -> web.Response:
        return web.json_response(_load_json("plz_detail.json"))

    async def current_handler(_request: web.Request) -> web.Response:
        return web.json_response(_load_json("current_weather.json"))

    server = await _start_server(
        [
            ("/v1/plzDetail", weather_handler),
            ("/v1/currentweather", current_handler),
        ]
    )
    try:
        _patch_api_base(monkeypatch, server)
        client = MeteoSwissClient()
        assert client._session is None
        await client.close()

        async with client:
            await client.get_weather(postal_code="8001")
            first_session: aiohttp.ClientSession | None = client._get_session()
            assert first_session is not None
            await client.get_current_weather(station_code="KLO")
            assert client._get_session() is first_session
        assert first_session.closed
        assert client._session is None
        await client.close()
    finally:
        await server.close()


@pytest.mark.parametrize("postal_code", ["8001", "800100"])
async def test_get_weather_happy_path(
    monkeypatch: pytest.MonkeyPatch, postal_code: str
) -> None:
    """get_weather normalizes 4- and 6-digit PLZ codes and parses full payloads."""
    seen_plz: list[str | None] = []

    async def handler(request: web.Request) -> web.Response:
        seen_plz.append(request.query.get("plz"))
        return web.json_response(_load_json("plz_detail.json"))

    server = await _start_server([("/v1/plzDetail", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            weather = await client.get_weather(postal_code=postal_code)
    finally:
        await server.close()

    assert seen_plz == ["800100"]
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


@pytest.mark.parametrize(
    "content_type",
    ["application/xhtml+xml", "text/plain"],
)
async def test_get_weather_jackson_xml_fallback(
    monkeypatch: pytest.MonkeyPatch, content_type: str
) -> None:
    """get_weather transparently parses Jackson XML by content-type or '<' prefix."""
    xml_body = _load_text("plz_detail.xml")

    async def xml_handler(_request: web.Request) -> web.Response:
        return web.Response(text=xml_body, content_type=content_type)

    async def json_handler(_request: web.Request) -> web.Response:
        return web.json_response(_load_json("plz_detail.json"))

    server = await _start_server(
        [
            ("/xml/plzDetail", xml_handler),
            ("/json/plzDetail", json_handler),
        ]
    )
    try:
        async with MeteoSwissClient() as client:
            monkeypatch.setattr(
                "meteoswiss_async.client.METEOSWISS_API_URL",
                str(server.make_url("/xml")),
            )
            xml_weather = await client.get_weather(postal_code="8001")
            monkeypatch.setattr(
                "meteoswiss_async.client.METEOSWISS_API_URL",
                str(server.make_url("/json")),
            )
            json_weather = await client.get_weather(postal_code="8001")
    finally:
        await server.close()

    assert xml_weather == json_weather


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ("<Weather><broken></Weather>", "application/xml"),
        ('<!DOCTYPE foo [<!ENTITY x "y">]><Weather/>', "application/xml"),
        ("   ", "application/json"),
        ("not valid json", "application/json"),
        ("[1, 2, 3]", "application/json"),
    ],
)
async def test_request_json_invalid_payloads(
    monkeypatch: pytest.MonkeyPatch, body: str, content_type: str
) -> None:
    """Malformed XML/JSON, DOCTYPE, empty body, and JSON lists raise invalid error."""

    async def handler(_request: web.Request) -> web.Response:
        return web.Response(text=body, content_type=content_type)

    server = await _start_server([("/v1/plzDetail", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_weather(postal_code="8001")
    finally:
        await server.close()


async def test_headers_default_custom_user_agent_and_accept_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requests include User-Agent, Accept-Language, and Accept headers."""
    captured: list[dict[str, str | None]] = []

    async def weather_handler(request: web.Request) -> web.Response:
        captured.append(
            {
                "path": request.path,
                "accept_language": request.headers.get("Accept-Language"),
                "user_agent": request.headers.get("User-Agent"),
                "accept": request.headers.get("Accept"),
            }
        )
        return web.json_response(_load_json("plz_detail.json"))

    async def overview_handler(request: web.Request) -> web.Response:
        captured.append(
            {
                "path": request.path,
                "accept_language": request.headers.get("Accept-Language"),
                "user_agent": request.headers.get("User-Agent"),
                "accept": request.headers.get("Accept"),
            }
        )
        return web.json_response(_load_json("vorortdetail.json"))

    async def stations_handler(request: web.Request) -> web.Response:
        captured.append(
            {
                "path": request.path,
                "accept_language": request.headers.get("Accept-Language"),
                "user_agent": request.headers.get("User-Agent"),
                "accept": request.headers.get("Accept"),
            }
        )
        return web.Response(body=_load_bytes("stations.csv"), content_type="text/csv")

    server = await _start_server(
        [
            ("/v1/plzDetail", weather_handler),
            ("/v1/vorortdetail", overview_handler),
            ("/stations.csv", stations_handler),
        ]
    )
    try:
        _patch_api_base(monkeypatch, server)
        monkeypatch.setattr(
            "meteoswiss_async.client.STATIONS_CSV_URL",
            str(server.make_url("/stations.csv")),
        )
        async with MeteoSwissClient(language=Language.FR) as default_client:
            await default_client.get_weather(postal_code="8152")
            await default_client.get_weather(postal_code="8152", language=Language.IT)
            await default_client.get_stations()
        async with MeteoSwissClient(
            language=Language.FR, user_agent="ha-meteoswiss/2.0"
        ) as custom_client:
            await custom_client.get_full_overview(
                postal_codes=["8152"], station_codes=["klo"]
            )
            await custom_client.get_full_overview(
                postal_codes=["8152"],
                station_codes=["klo"],
                language=Language.DE,
            )
    finally:
        await server.close()

    default_ua = f"{DEFAULT_USER_AGENT_PREFIX}/{PACKAGE_VERSION}"
    assert captured[0] == {
        "path": "/v1/plzDetail",
        "accept_language": "fr",
        "user_agent": default_ua,
        "accept": "application/json",
    }
    assert captured[1]["accept_language"] == "it"
    assert captured[2]["accept"] != "application/json"
    assert captured[2]["user_agent"] == default_ua
    assert captured[3]["user_agent"] == "ha-meteoswiss/2.0"
    assert captured[3]["accept_language"] == "fr"
    assert captured[4]["accept_language"] == "de"


async def test_get_stations_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_stations decodes latin_1 CSV, skips footer rows, and handles empty cells."""

    async def handler(_request: web.Request) -> web.Response:
        return web.Response(body=_load_bytes("stations.csv"), content_type="text/csv")

    server = await _start_server([("/stations.csv", handler)])
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.STATIONS_CSV_URL",
            str(server.make_url("/stations.csv")),
        )
        async with MeteoSwissClient() as client:
            stations = await client.get_stations()
    finally:
        await server.close()

    assert [s.code for s in stations] == ["BER", "SMA", "KLO", "VSANZ"]
    by_code = {s.code: s for s in stations}
    assert by_code["SMA"].name == "Zürich / Fluntern"
    assert by_code["SMA"].station_type is StationType.WEATHER_STATION
    assert by_code["VSANZ"].name == "Anzère"
    assert by_code["VSANZ"].station_type is StationType.PRECIPITATION_STATION
    assert by_code["VSANZ"].barometric_altitude is None
    assert by_code["VSANZ"].exposition is None


async def test_get_station_information_and_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_station_information normalizes code and parses globalStrahlung/sentinels."""
    seen: list[str | None] = []

    async def handler(request: web.Request) -> web.Response:
        seen.append(request.query.get("station"))
        return web.json_response(_load_json("station_overview.json"))

    server = await _start_server([("/v1/stationOverview", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            info = await client.get_station_information(station_code=" klo ")
    finally:
        await server.close()

    assert seen == ["KLO"]
    assert info.station_id == "KLO"
    assert info.temperature == 8.4
    assert info.global_radiation == 2.0
    assert info.snow_new is None
    assert info.snow_total is None
    assert info.wind_cardinal_direction is CardinalDirection.WSW


async def test_get_stations_information_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_stations_information handles batch lookup, empty input, and bad entries."""
    seen: list[str | None] = []
    payload: dict[str, Any] = {**_load_json("station_overview.json"), "NOPE": None}

    async def handler(request: web.Request) -> web.Response:
        seen.append(request.query.get("station"))
        if request.query.get("station") == "BAD":
            return web.json_response({"BAD": "not-a-dict"})
        return web.json_response(payload)

    server = await _start_server([("/v1/stationOverview", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            assert await client.get_stations_information(station_codes=[]) == {}
            batch = await client.get_stations_information(
                station_codes=[" klo ", "nope"]
            )
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_stations_information(station_codes=["bad"])
    finally:
        await server.close()

    assert seen == ["KLO,NOPE", "BAD"]
    assert list(batch) == ["KLO", "NOPE"]
    assert batch["KLO"] is not None
    assert batch["KLO"].station_id == "KLO"
    assert batch["NOPE"] is None


async def test_get_current_weather_happy_and_empty_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_current_weather normalizes codes and turns {} or 0-byte 200 into 404."""
    seen: list[str | None] = []

    async def handler(request: web.Request) -> web.Response:
        ws = request.query.get("ws")
        seen.append(ws)
        if ws == "KLO":
            return web.json_response(_load_json("current_weather.json"))
        if ws == "EMPTY":
            return web.Response(text="", content_type="application/json")
        return web.json_response({})

    server = await _start_server([("/v1/currentweather", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            info = await client.get_current_weather(station_code=" klo ")
            with pytest.raises(MeteoSwissNotFoundError) as empty_exc:
                await client.get_current_weather(station_code="empty")
            with pytest.raises(MeteoSwissNotFoundError) as dict_exc:
                await client.get_current_weather(station_code="zzz")
    finally:
        await server.close()

    assert seen == ["KLO", "EMPTY", "ZZZ"]
    assert info.station_id == "KLO"
    assert info.humidity == 81
    assert info.snow_new is None
    assert info.global_radiation == 2.0
    assert empty_exc.value.status == 404
    assert dict_exc.value.status == 404


async def test_get_full_overview_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_full_overview normalizes postal codes and station codes."""
    seen_query: dict[str, list[str]] = {}

    async def handler(request: web.Request) -> web.Response:
        seen_query["plz"] = request.query.getall("plz")
        seen_query["ws"] = request.query.getall("ws")
        return web.json_response(_load_json("vorortdetail.json"))

    server = await _start_server([("/v1/vorortdetail", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            overview = await client.get_full_overview(
                postal_codes=["8152"],
                station_codes=[" klo "],
            )
    finally:
        await server.close()

    assert seen_query == {"plz": ["815200"], "ws": ["KLO"]}
    assert len(overview.forecast["815200"].forecast) == 2
    assert overview.graph["815200"].precipitation_mean_1h == [0.4, 0.8, 0.0]
    assert overview.current_weather["KLO"].global_radiation == 2.0
    assert len(overview.warnings["815200"]) == 1


async def test_get_webcam_previews_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_webcam_previews parses thumbnails and exposes valid JPEG bytes."""

    async def handler(_request: web.Request) -> web.Response:
        return web.json_response(_load_json("webcam_overview.json"))

    server = await _start_server([("/webcam_overview.json", handler)])
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.WEBCAM_OVERVIEW_URL",
            str(server.make_url("/webcam_overview.json")),
        )
        async with MeteoSwissClient() as client:
            previews = await client.get_webcam_previews()
    finally:
        await server.close()

    assert len(previews.stations) == 1
    biv = previews.stations[0]
    assert biv.station_id == "BIV"
    assert biv.station_name == "Bivio"
    assert biv.preview_image_bytes.startswith(b"\xff\xd8\xff")
    assert biv.preview_image_bytes.endswith(b"\xff\xd9")


async def test_get_pollen_stations_localization_and_blank_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_pollen_stations respects default/override language and skips blank rows."""
    raw = _load_bytes("pollen_stations.csv") + b"\n;;;;;;;;;;;;;;;;;;;;;;;\n"

    async def handler(_request: web.Request) -> web.Response:
        return web.Response(body=raw, content_type="text/csv")

    server = await _start_server([("/pollen_stations.csv", handler)])
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.POLLEN_STATIONS_CSV_URL",
            str(server.make_url("/pollen_stations.csv")),
        )
        async with MeteoSwissClient(language=Language.DE) as client:
            de_stations = await client.get_pollen_stations()
            en_stations = await client.get_pollen_stations(language=Language.EN)
            fr_stations = await client.get_pollen_stations(language=Language.FR)
            it_stations = await client.get_pollen_stations(language=Language.IT)
    finally:
        await server.close()

    assert [s.code for s in de_stations] == ["PBE", "PZH"]
    assert de_stations[1].name == "Zürich"
    assert de_stations[0].station_type == "Pollenstationen - Messwerte"
    assert en_stations[0].station_type == "Pollen stations - Measured values"
    assert fr_stations[0].station_type == "Stations pollen - Valeurs mesurées"
    assert it_stations[0].station_type == "Stazioni pollini - Valori misurati"


async def test_get_pollen_data_happy_path_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_pollen_data normalizes codes and maps 403 to not found while keeping 500."""
    raw = _load_bytes("pollen_pbe_h_now.csv") + b"\nPBE;;0;0;0;0;0;0;0\n"

    async def ok_handler(_request: web.Request) -> web.Response:
        return web.Response(body=raw, content_type="text/csv")

    async def forbidden_handler(_request: web.Request) -> web.Response:
        return web.Response(status=403)

    async def error_handler(_request: web.Request) -> web.Response:
        return web.Response(status=500)

    server = await _start_server(
        [
            ("/pollen/pbe.csv", ok_handler),
            ("/pollen/nope.csv", forbidden_handler),
            ("/pollen/boom.csv", error_handler),
        ]
    )
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.POLLEN_HOURLY_NOW_URL_TEMPLATE",
            f"{server.make_url('/pollen')}/{{station}}.csv",
        )
        async with MeteoSwissClient() as client:
            data = await client.get_pollen_data(station_code=" pbe ")
            with pytest.raises(MeteoSwissNotFoundError) as exc_403:
                await client.get_pollen_data(station_code="NOPE")
            with pytest.raises(MeteoSwissApiError) as exc_500:
                await client.get_pollen_data(station_code="BOOM")
    finally:
        await server.close()

    assert data.station_code == "PBE"
    assert len(data.measurements) == 3
    assert data.measurements[1].grasses is None
    assert data.measurements[1].beech is None
    assert data.latest is not None
    assert data.latest.hazel == 3.0
    assert exc_403.value.status == 403
    assert exc_500.value.status == 500


async def test_find_nearest_station_and_pollen_station(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nearest helpers fetch when omitted and reuse prefetched station lists."""

    async def stations_handler(_request: web.Request) -> web.Response:
        return web.Response(body=_load_bytes("stations.csv"), content_type="text/csv")

    async def pollen_handler(_request: web.Request) -> web.Response:
        return web.Response(
            body=_load_bytes("pollen_stations.csv"), content_type="text/csv"
        )

    server = await _start_server(
        [
            ("/stations.csv", stations_handler),
            ("/pollen_stations.csv", pollen_handler),
        ]
    )
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.STATIONS_CSV_URL",
            str(server.make_url("/stations.csv")),
        )
        monkeypatch.setattr(
            "meteoswiss_async.client.POLLEN_STATIONS_CSV_URL",
            str(server.make_url("/pollen_stations.csv")),
        )
        async with MeteoSwissClient() as client:
            fetched_station = await client.find_nearest_station(
                latitude=46.305,
                longitude=7.408,
                station_type=StationType.WEATHER_STATION,
            )
            stations = await client.get_stations()
            prefetched_station = await client.find_nearest_station(
                latitude=46.305,
                longitude=7.408,
                stations=stations,
                station_type=StationType.PRECIPITATION_STATION,
            )
            fetched_pollen = await client.find_nearest_pollen_station(
                latitude=47.377,
                longitude=8.542,
            )
            pollen_stations = await client.get_pollen_stations()
            prefetched_pollen = await client.find_nearest_pollen_station(
                latitude=46.948,
                longitude=7.447,
                stations=pollen_stations,
            )
    finally:
        await server.close()

    assert fetched_station.code == "BER"
    assert prefetched_station.code == "VSANZ"
    assert fetched_pollen.code == "PZH"
    assert prefetched_pollen.code == "PBE"


@pytest.mark.parametrize(
    ("retry_after_header", "expected_retry_after"),
    [
        ("12.5", 12.5),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
        (None, None),
    ],
)
async def test_http_429_raises_rate_limit_error(
    monkeypatch: pytest.MonkeyPatch,
    retry_after_header: str | None,
    expected_retry_after: float | None,
) -> None:
    """HTTP 429 raises MeteoSwissRateLimitError with parsed Retry-After."""

    async def handler(_request: web.Request) -> web.Response:
        headers = (
            {"Retry-After": retry_after_header}
            if retry_after_header is not None
            else None
        )
        return web.Response(status=429, headers=headers)

    server = await _start_server([("/v1/plzDetail", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissRateLimitError) as exc_info:
                await client.get_weather(postal_code="8001")
    finally:
        await server.close()

    assert exc_info.value.status == 429
    assert exc_info.value.retry_after == expected_retry_after


async def test_http_404_and_500_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 404 raises NotFoundError and HTTP 500 raises ApiError."""

    async def handler(request: web.Request) -> web.Response:
        if request.query.get("plz") == "999900":
            return web.Response(status=404)
        return web.Response(status=500)

    server = await _start_server([("/v1/plzDetail", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissNotFoundError) as exc_404:
                await client.get_weather(postal_code="9999")
            with pytest.raises(MeteoSwissApiError) as exc_500:
                await client.get_weather(postal_code="8001")
    finally:
        await server.close()

    assert exc_404.value.status == 404
    assert exc_500.value.status == 500


async def test_station_overview_missing_and_non_dict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing station raises 404 and non-dict value raises invalid response."""

    async def handler(request: web.Request) -> web.Response:
        if request.query.get("station") == "ZZZ":
            return web.json_response({"ZZZ": None})
        return web.json_response({"KLO": "bad"})

    server = await _start_server([("/v1/stationOverview", handler)])
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissNotFoundError) as exc_info:
                await client.get_station_information(station_code="ZZZ")
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_station_information(station_code="KLO")
    finally:
        await server.close()

    assert exc_info.value.status == 404


async def test_timeout_and_connection_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real request timeout and unreachable port raise typed client errors."""

    async def slow_handler(_request: web.Request) -> web.Response:
        await asyncio.sleep(0.3)
        return web.json_response({})

    server = await _start_server([("/v1/plzDetail", slow_handler)])
    unreachable_url = str(server.make_url("/v1"))
    try:
        _patch_api_base(monkeypatch, server)
        async with MeteoSwissClient(request_timeout=0.05) as client:
            with pytest.raises(MeteoSwissTimeoutError):
                await client.get_weather(postal_code="8001")
    finally:
        await server.close()

    # Server is now closed, so connecting to its port fails immediately.
    monkeypatch.setattr("meteoswiss_async.client.METEOSWISS_API_URL", unreachable_url)
    async with MeteoSwissClient(request_timeout=1.0) as client:
        with pytest.raises(MeteoSwissConnectionError):
            await client.get_weather(postal_code="8001")


async def test_invalid_model_and_csv_responses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Schema errors, decode errors, and malformed CSV rows raise invalid response."""
    bad_stations_csv = (
        '"Station";"Abbr.";"WIGOS-ID";"Station type";"Data Owner";"Data since";'
        '"Station height m a. sea level";"Barometric altitude m a. ground";'
        '"CoordinatesE";"CoordinatesN";"Latitude";"Longitude";"Exposition";"Canton";'
        '"Measurements";"Link"\n'
        '"Broken";"BRK";;"Weather station";"MeteoSwiss";;not-an-int;;'
        '1;2;47.0;8.0;;"ZH";"Temperature";"https://example.com"\n'
    )
    bad_pollen_stations_csv = (
        "station_abbr;station_name;station_canton;station_wigos_id;"
        "station_type_en;station_dataowner;station_data_since;station_height_masl;"
        "station_coordinates_lv95_east;station_coordinates_lv95_north;"
        "station_coordinates_wgs84_lat;station_coordinates_wgs84_lon\n"
        "PBE;Bern;BE;;Pollen;MeteoSwiss;;546.0;not-a-float;1200000.0;46.9;7.4\n"
    )
    bad_pollen_data_csv = (
        "station_abbr;reference_timestamp;kabetuh0;khpoach0;kaalnuh0;"
        "kacoryh0;kafaguh0;kafraxh0;kaquerh0\n"
        "PBE;not-a-date;0;0;0;0;0;0;0\n"
    )

    async def current_handler(_request: web.Request) -> web.Response:
        return web.json_response({"stationId": "KLO"})

    async def bytes_handler(_request: web.Request) -> web.Response:
        return web.Response(body=b"\xff\xfe", content_type="text/plain")

    async def stations_handler(_request: web.Request) -> web.Response:
        return web.Response(
            body=bad_stations_csv.encode("latin_1"), content_type="text/csv"
        )

    async def pollen_stations_handler(_request: web.Request) -> web.Response:
        return web.Response(
            body=bad_pollen_stations_csv.encode("latin_1"), content_type="text/csv"
        )

    async def pollen_data_handler(_request: web.Request) -> web.Response:
        return web.Response(
            body=bad_pollen_data_csv.encode("latin_1"), content_type="text/csv"
        )

    server = await _start_server(
        [
            ("/v1/currentweather", current_handler),
            ("/bad-utf8", bytes_handler),
            ("/stations.csv", stations_handler),
            ("/pollen_stations.csv", pollen_stations_handler),
            ("/pollen/pbe.csv", pollen_data_handler),
        ]
    )
    try:
        _patch_api_base(monkeypatch, server)
        monkeypatch.setattr(
            "meteoswiss_async.client.STATIONS_CSV_URL",
            str(server.make_url("/stations.csv")),
        )
        monkeypatch.setattr(
            "meteoswiss_async.client.POLLEN_STATIONS_CSV_URL",
            str(server.make_url("/pollen_stations.csv")),
        )
        monkeypatch.setattr(
            "meteoswiss_async.client.POLLEN_HOURLY_NOW_URL_TEMPLATE",
            f"{server.make_url('/pollen')}/{{station}}.csv",
        )
        async with MeteoSwissClient() as client:
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_current_weather(station_code="KLO")
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client._request_text(
                    str(server.make_url("/bad-utf8")), encoding="utf-8"
                )
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_stations()
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_pollen_stations()
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.get_pollen_data(station_code="PBE")
    finally:
        await server.close()


async def test_resolve_postal_code_happy_and_error_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """resolve_postal_code handles fixture, blank zusziff, 404, and malformed JSON."""
    payloads: dict[str, dict[str, Any]] = {
        "8.5417,47.3769": _load_json("geoadmin_identify.json"),
        "7.4474,46.948": {
            "results": [{"attributes": {"plz": 300, "zusziff": "", "langtext": "Bern"}}]
        },
        "0.0,0.0": {"results": []},
        "1.0,1.0": {"results": "not-a-list"},
        "2.0,2.0": {"results": ["bad-item"]},
        "3.0,3.0": {"results": [{"attributes": {"plz": None, "langtext": "X"}}]},
        "4.0,4.0": {"results": [{"attributes": {"plz": 8001, "langtext": "   "}}]},
        "5.0,5.0": {"results": [{"attributes": {"langtext": "Missing PLZ"}}]},
    }

    async def handler(request: web.Request) -> web.Response:
        return web.json_response(payloads[request.query["geometry"]])

    server = await _start_server([("/identify", handler)])
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.GEO_ADMIN_IDENTIFY_URL",
            str(server.make_url("/identify")),
        )
        async with MeteoSwissClient() as client:
            zurich = await client.resolve_postal_code(
                latitude=47.3769, longitude=8.5417
            )
            bern = await client.resolve_postal_code(latitude=46.948, longitude=7.4474)
            with pytest.raises(MeteoSwissNotFoundError) as exc_404:
                await client.resolve_postal_code(latitude=0.0, longitude=0.0)
            for lat, lon in [
                (1.0, 1.0),
                (2.0, 2.0),
                (3.0, 3.0),
                (4.0, 4.0),
                (5.0, 5.0),
            ]:
                with pytest.raises(MeteoSwissInvalidResponseError):
                    await client.resolve_postal_code(latitude=lat, longitude=lon)
    finally:
        await server.close()

    assert zurich == Location(
        postal_code="8001",
        plz="800100",
        name="Zürich",
        canton=None,
        latitude=47.3769,
        longitude=8.5417,
    )
    assert bern.postal_code == "0300"
    assert bern.plz == "030000"
    assert exc_404.value.status == 404


async def test_search_locations_featuresearch_variants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """search_locations parses featuresearch results, deduplicates, and applies limit."""
    feature_fixture = _load_json("geoadmin_featuresearch.json")

    async def handler(request: web.Request) -> web.Response:
        q = request.query["searchText"]
        if q == "Zürich":
            return web.json_response(feature_fixture)
        if q == "variants":
            return web.json_response(
                {
                    "results": [
                        {
                            "attrs": {
                                "label": "<b>8001</b>",
                                "detail": "Zürich Altstadt",
                                "lat": 47.37,
                                "lon": 8.54,
                            }
                        },
                        {
                            "attrs": {
                                "label": "<b>8001</b>",
                                "detail": "Zürich Altstadt",
                                "lat": 47.37,
                                "lon": 8.54,
                            }
                        },
                        {
                            "attrs": {
                                "label": "Bern",
                                "detail": "3011 bern",
                                "lat": 46.95,
                                "lon": 7.45,
                            }
                        },
                        {
                            "attrs": {
                                "label": "invalid",
                                "detail": "no plz here",
                                "lat": 46.0,
                                "lon": 7.0,
                            }
                        },
                        {
                            "attrs": {
                                "label": "8002",
                                "detail": "8002 zuerich",
                                "lat": 47.36,
                                "lon": 8.53,
                            }
                        },
                    ]
                }
            )
        if q == "bad-item":
            return web.json_response({"results": ["oops"]})
        if q == "bad-coords":
            return web.json_response(
                {"results": [{"attrs": {"label": "8001", "detail": "8001 x"}}]}
            )
        return web.json_response(
            {
                "results": [
                    {
                        "attrs": {
                            "label": "8001",
                            "detail": "8001 x",
                            "lat": "bad",
                            "lon": 8.5,
                        }
                    }
                ]
            }
        )

    server = await _start_server([("/search", handler)])
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.GEO_ADMIN_SEARCH_URL",
            str(server.make_url("/search")),
        )
        async with MeteoSwissClient() as client:
            limited = await client.search_locations(query="Zürich", limit=1)
            variants = await client.search_locations(query="variants", limit=2)
            full_variants = await client.search_locations(query="variants", limit=5)
            for bad_query in ["bad-item", "bad-coords", "nan-coords"]:
                with pytest.raises(MeteoSwissInvalidResponseError):
                    await client.search_locations(query=bad_query)
    finally:
        await server.close()

    assert len(limited) == 1
    assert limited[0].postal_code == "8001"
    assert limited[0].name == "Zuerich"
    assert len(variants) == 2
    assert [(loc.postal_code, loc.name) for loc in full_variants] == [
        ("8001", "Zürich Altstadt"),
        ("3011", "Bern"),
        ("8002", "Zuerich"),
    ]


async def test_search_locations_fallback_gg25_and_zipcode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """search_locations falls back to locations (zipcode + gg25) with identify lookup."""
    locations_fixture = _load_json("geoadmin_locations.json")
    identify_fixture = _load_json("geoadmin_identify.json")

    async def search_handler(request: web.Request) -> web.Response:
        q = request.query["searchText"]
        req_type = request.query["type"]
        if req_type == "featuresearch":
            return web.json_response({"results": []})
        if q == "Zurich":
            return web.json_response(locations_fixture)
        if q == "edge-cases":
            return web.json_response(
                {
                    "results": [
                        {
                            "attrs": {
                                "origin": "zipcode",
                                "label": "",
                                "lat": 47.0,
                                "lon": 8.0,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "zipcode",
                                "label": "not-a-zip",
                                "lat": 47.0,
                                "lon": 8.0,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "other",
                                "label": "Ignored",
                                "lat": 47.0,
                                "lon": 8.0,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "gg25",
                                "label": "<b>Outside CH</b>",
                                "lat": 0.0,
                                "lon": 0.0,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "gg25",
                                "label": "<b>Zurich</b>",
                                "lat": 47.3769,
                                "lon": 8.5417,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "gg25",
                                "label": "<b>Zurich (ZH)</b>",
                                "lat": 47.3769,
                                "lon": 8.5417,
                            }
                        },
                        {
                            "attrs": {
                                "origin": "zipcode",
                                "label": "<b>8152 - Glattbrugg</b>",
                                "lat": 47.433,
                                "lon": 8.562,
                            }
                        },
                    ]
                }
            )
        if q == "bad-fallback":
            return web.json_response({"results": ["bad"]})
        return web.json_response({"results": []})

    async def identify_handler(request: web.Request) -> web.Response:
        if request.query["geometry"] == "0.0,0.0":
            return web.json_response({"results": []})
        return web.json_response(identify_fixture)

    server = await _start_server(
        [
            ("/search", search_handler),
            ("/identify", identify_handler),
        ]
    )
    try:
        monkeypatch.setattr(
            "meteoswiss_async.client.GEO_ADMIN_SEARCH_URL",
            str(server.make_url("/search")),
        )
        monkeypatch.setattr(
            "meteoswiss_async.client.GEO_ADMIN_IDENTIFY_URL",
            str(server.make_url("/identify")),
        )
        async with MeteoSwissClient() as client:
            zurich = await client.search_locations(query="Zurich", limit=5)
            limited_edges = await client.search_locations(query="edge-cases", limit=2)
            assert await client.search_locations(query="empty", limit=5) == []
            with pytest.raises(MeteoSwissInvalidResponseError):
                await client.search_locations(query="bad-fallback")
    finally:
        await server.close()

    assert zurich == [
        Location(
            postal_code="8001",
            plz="800100",
            name="Zürich",
            canton="ZH",
            latitude=47.37721252441406,
            longitude=8.527311325073242,
        ),
        Location(
            postal_code="8152",
            plz="815200",
            name="Glattbrugg",
            canton=None,
            latitude=47.43323516845703,
            longitude=8.561600685119629,
        ),
    ]
    assert [(loc.postal_code, loc.name, loc.canton) for loc in limited_edges] == [
        ("8001", "Zürich", None),
        ("8152", "Glattbrugg", None),
    ]


async def test_client_input_validation_errors() -> None:
    """Invalid PLZ, station code, query, and limit raise ValueError pre-request."""
    async with MeteoSwissClient() as client:
        with pytest.raises(ValueError, match="Invalid Swiss postal code"):
            await client.get_weather(postal_code="12")
        with pytest.raises(ValueError, match="Invalid MeteoSwiss station code"):
            await client.get_station_information(station_code="../bad")
        with pytest.raises(ValueError, match="Invalid MeteoSwiss station code"):
            await client.get_stations_information(station_codes=["klo", "bad!"])
        with pytest.raises(ValueError, match="Invalid MeteoSwiss station code"):
            await client.get_current_weather(station_code="")
        with pytest.raises(ValueError, match="Invalid MeteoSwiss station code"):
            await client.get_pollen_data(station_code="ZÜ")
        with pytest.raises(ValueError, match="query must not be empty"):
            await client.search_locations(query="   ")
        with pytest.raises(ValueError, match="limit must be at least 1"):
            await client.search_locations(query="Zurich", limit=0)
