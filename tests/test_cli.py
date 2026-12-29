"""End-to-end and unit tests for the meteoswiss CLI."""

from __future__ import annotations

import asyncio
import builtins
import datetime
import importlib
import io
import json
import runpy
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from rich.text import Text

import meteoswiss_async.client as client_module
from meteoswiss_async.cli import entrypoint, main
from meteoswiss_async.cli.art import (
    CONDITION_ART,
    bar_gauge,
    get_weather_art,
    strip_markup,
    temp_sparkline,
    wind_arrow,
)
from meteoswiss_async.cli.render_agent import (
    SCHEMA_VERSION,
    format_json_error,
    format_json_success,
    render_markdown,
    serialize_locations,
    serialize_pollen,
    serialize_pollen_stations,
    serialize_station,
    serialize_stations,
    serialize_warnings,
    serialize_weather,
    serialize_webcams,
)
from meteoswiss_async.cli.render_rich import (
    MissingCliDependencyError,
    _import_rich,
    is_rich_available,
    render_locations,
    render_pollen,
    render_station,
    render_stations,
    render_warnings,
    render_weather,
    render_webcams,
)
from meteoswiss_async.cli.skill import get_skill_path, get_skill_text, install_skill
from meteoswiss_async.model import (
    Condition,
    Location,
    PollenData,
    PollenStation,
    StationInformation,
    Weather,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TZ_ZH = ZoneInfo("Europe/Zurich")


class _FakeTTY(io.StringIO):
    """StringIO stream reporting isatty() == True."""

    def isatty(self) -> bool:
        return True


@dataclass
class MockApiState:
    """Mutable behavior knobs and request log for the TestServer mock API."""

    requests: list[tuple[str, dict[str, str], dict[str, str]]] = field(
        default_factory=list
    )
    plz_status: int = 200
    plz_body: str | None = None
    plz_headers: dict[str, str] = field(default_factory=dict)
    plz_delay: float = 0.0
    plz_drop_warnings: bool = False
    plz_current_time_ms: int | None = None
    empty_webcams: bool = False
    empty_pollen: bool = False
    empty_locations: bool = False


def _load_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _load_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def mock_api(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[str, MockApiState]]:
    """Run a local aiohttp TestServer in a background thread for sync CLI calls."""
    state = MockApiState()

    def _record(request: web.Request) -> None:
        state.requests.append(
            (request.path, dict(request.query), dict(request.headers))
        )

    async def handle_plz_detail(request: web.Request) -> web.Response:
        _record(request)
        if state.plz_delay > 0:
            await asyncio.sleep(state.plz_delay)
        if state.plz_body is not None:
            return web.Response(
                text=state.plz_body,
                status=state.plz_status,
                content_type="application/json",
                headers=state.plz_headers,
            )
        if state.plz_status != 200:
            return web.Response(
                text="error",
                status=state.plz_status,
                headers=state.plz_headers,
            )
        data = json.loads(_load_text("plz_detail.json"))
        if state.plz_drop_warnings:
            data["warnings"] = []
            data["warningsOverview"] = []
        if state.plz_current_time_ms is not None:
            data["currentWeather"]["time"] = state.plz_current_time_ms
        return web.json_response(data)

    async def handle_station_overview(request: web.Request) -> web.Response:
        _record(request)
        code = request.query.get("station", "")
        raw = json.loads(_load_text("station_overview.json"))
        if code in raw:
            return web.json_response(raw)
        if code in {"BER", "SMA", "VSANZ"}:
            entry = dict(raw["KLO"])
            entry["stationId"] = code
            return web.json_response({code: entry})
        return web.json_response({})

    async def handle_stations_csv(request: web.Request) -> web.Response:
        _record(request)
        return web.Response(
            body=_load_bytes("stations.csv"),
            content_type="text/csv",
            charset="latin_1",
        )

    async def handle_pollen_stations(request: web.Request) -> web.Response:
        _record(request)
        return web.Response(
            body=_load_bytes("pollen_stations.csv"),
            content_type="text/csv",
            charset="latin_1",
        )

    async def handle_pollen_data(request: web.Request) -> web.Response:
        _record(request)
        station = request.match_info["station"]
        if station not in {"pbe", "pzh"}:
            return web.Response(status=403, text="Forbidden")
        if state.empty_pollen:
            header = (
                "station_abbr;reference_timestamp;"
                "kabetuh0;khpoach0;kaalnuh0;kacoryh0;kafaguh0;kafraxh0;kaquerh0\n"
            )
            return web.Response(text=header, content_type="text/csv", charset="latin_1")
        return web.Response(
            body=_load_bytes("pollen_pbe_h_now.csv"),
            content_type="text/csv",
            charset="latin_1",
        )

    async def handle_webcams(request: web.Request) -> web.Response:
        _record(request)
        if state.empty_webcams:
            return web.json_response({"stations": []})
        return web.Response(
            text=_load_text("webcam_overview.json"),
            content_type="application/json",
        )

    async def handle_search(request: web.Request) -> web.Response:
        _record(request)
        if state.empty_locations or request.query.get("searchText") == "Atlantis":
            return web.json_response({"results": []})
        if request.query.get("type") == "locations":
            return web.Response(
                text=_load_text("geoadmin_locations.json"),
                content_type="application/json",
            )
        return web.Response(
            text=_load_text("geoadmin_featuresearch.json"),
            content_type="application/json",
        )

    async def handle_identify(request: web.Request) -> web.Response:
        _record(request)
        if state.empty_locations:
            return web.json_response({"results": []})
        return web.Response(
            text=_load_text("geoadmin_identify.json"),
            content_type="application/json",
        )

    ready = threading.Event()
    stop_event: asyncio.Event | None = None
    loop_holder: list[asyncio.AbstractEventLoop] = []
    base_holder: list[str] = []
    error_holder: list[BaseException] = []

    def _run_server() -> None:
        nonlocal stop_event
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop_holder.append(loop)

        async def _serve() -> None:
            nonlocal stop_event
            stop_event = asyncio.Event()
            app = web.Application()
            app.router.add_get("/v1/plzDetail", handle_plz_detail)
            app.router.add_get("/v1/stationOverview", handle_station_overview)
            app.router.add_get("/stations.csv", handle_stations_csv)
            app.router.add_get("/pollen_stations.csv", handle_pollen_stations)
            app.router.add_get("/pollen/{station}/{filename}", handle_pollen_data)
            app.router.add_get("/webcam_overview.json", handle_webcams)
            app.router.add_get("/geoadmin/search", handle_search)
            app.router.add_get("/geoadmin/identify", handle_identify)
            server = TestServer(app)
            await server.start_server()
            try:
                base_holder.append(str(server.make_url("")).rstrip("/"))
                ready.set()
                await stop_event.wait()
            finally:
                await server.close()

        try:
            loop.run_until_complete(_serve())
        except BaseException as exc:  # pragma: no cover - surfaced to test thread
            error_holder.append(exc)
            ready.set()
        finally:
            loop.close()

    thread = threading.Thread(target=_run_server, daemon=True)
    thread.start()
    assert ready.wait(timeout=5.0)
    if error_holder:
        raise error_holder[0]

    base = base_holder[0]
    monkeypatch.setattr(client_module, "METEOSWISS_API_URL", f"{base}/v1")
    monkeypatch.setattr(client_module, "STATIONS_CSV_URL", f"{base}/stations.csv")
    monkeypatch.setattr(
        client_module, "POLLEN_STATIONS_CSV_URL", f"{base}/pollen_stations.csv"
    )
    monkeypatch.setattr(
        client_module,
        "POLLEN_HOURLY_NOW_URL_TEMPLATE",
        f"{base}/pollen/{{station}}/ogd-pollen_{{station}}_h_now.csv",
    )
    monkeypatch.setattr(
        client_module, "WEBCAM_OVERVIEW_URL", f"{base}/webcam_overview.json"
    )
    monkeypatch.setattr(
        client_module, "GEO_ADMIN_SEARCH_URL", f"{base}/geoadmin/search"
    )
    monkeypatch.setattr(
        client_module, "GEO_ADMIN_IDENTIFY_URL", f"{base}/geoadmin/identify"
    )
    try:
        yield base, state
    finally:
        if stop_event is not None:
            loop_holder[0].call_soon_threadsafe(stop_event.set)
        thread.join(timeout=5.0)


def _run(argv: list[str], *, tty: bool = False) -> tuple[int, str, str]:
    out = _FakeTTY() if tty else io.StringIO()
    err = io.StringIO()
    code = main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def test_art_all_conditions_and_helpers() -> None:
    assert set(CONDITION_ART) == set(Condition)
    for cond in Condition:
        lines = get_weather_art(cond)
        assert len(lines) == 5
        assert any(line.strip() for line in lines)
        for line in lines:
            assert Text.from_markup(line).plain == strip_markup(line)

    assert temp_sparkline([]) == ""
    assert temp_sparkline([4.2]) == "▄"
    assert temp_sparkline([5.0, 5.0, 5.0]) == "▄▄▄"
    rising = temp_sparkline([0.0, 5.0, 10.0])
    assert rising[0] == "▁"
    assert rising[-1] == "█"

    assert bar_gauge(0.0, 10.0, width=8) == "░" * 8
    assert bar_gauge(-2.0, 10.0, width=8) == "░" * 8
    assert bar_gauge(5.0, 0.0, width=8) == "░" * 8
    assert bar_gauge(5.0, 10.0, width=0) == ""
    assert bar_gauge(5.0, 10.0, width=10) == ("█" * 5) + ("░" * 5)
    assert bar_gauge(25.0, 10.0, width=6) == "█" * 6

    assert wind_arrow("N") == "↓"
    assert wind_arrow("sw") == "↗"
    assert wind_arrow(None) == ""
    assert wind_arrow("INVALID") == ""


def test_skill_parity_and_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_skill = (REPO_ROOT / "skills" / "meteoswiss" / "SKILL.md").read_bytes()
    pkg_skill = (
        REPO_ROOT / "src" / "meteoswiss_async" / "data" / "SKILL.md"
    ).read_bytes()
    assert repo_skill == pkg_skill

    text = get_skill_text()
    assert text.encode("utf-8") == pkg_skill
    assert text.startswith("---\nname: meteoswiss\n")
    skill_path = get_skill_path()
    assert skill_path.is_file()
    assert skill_path.as_posix().endswith("data/SKILL.md")

    monkeypatch.chdir(tmp_path)
    default_dest = install_skill()
    assert default_dest == (tmp_path / ".agents" / "skills" / "meteoswiss" / "SKILL.md")
    assert default_dest.read_text(encoding="utf-8") == text

    code, out, err = _run(["skill", "show"])
    assert code == 0 and err == ""
    assert out.startswith("---\nname: meteoswiss\n")

    code, out, err = _run(["skill", "path", "--format", "markdown"])
    assert code == 0 and err == ""
    assert out.strip().endswith("data/SKILL.md")

    code, out, err = _run(["skill", "path", "--json"])
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["ok"] is True
    assert payload["data"]["action"] == "path"

    custom_dir = tmp_path / "custom_dir"
    code, out, err = _run(
        ["skill", "install", "--target", str(custom_dir), "--format", "markdown"]
    )
    assert code == 0 and err == ""
    assert (custom_dir / "SKILL.md").read_text(encoding="utf-8") == text
    assert "Installed MeteoSwiss skill to" in out

    custom_file = tmp_path / "nested" / "CUSTOM.md"
    code, out, err = _run(["skill", "install", "--target", str(custom_file), "--json"])
    assert code == 0 and err == ""
    assert custom_file.read_text(encoding="utf-8") == text
    installed = json.loads(out)
    assert installed["data"]["path"] == str(custom_file.resolve())


def test_version_help_and_module_entrypoint() -> None:
    code, out, err = _run(["--version"])
    assert code == 0 and err == ""
    assert out.strip() == "meteoswiss-async 1.0.0"

    code, out, err = _run(["weather", "--version"])
    assert code == 0 and err == ""
    assert out.strip() == "meteoswiss-async 1.0.0"

    code, out, err = _run(["--help"])
    assert code == 0 and err == ""
    assert "usage: meteoswiss" in out

    with pytest.raises(SystemExit) as exc_info, pytest.MonkeyPatch.context() as mp:
        mp.setattr(sys, "argv", ["meteoswiss", "--version"])
        entrypoint()
    assert exc_info.value.code == 0

    with pytest.raises(SystemExit) as main_exc, pytest.MonkeyPatch.context() as mp:
        mp.setattr(sys, "argv", ["meteoswiss", "--version"])
        runpy.run_module("meteoswiss_async", run_name="__main__")
    assert main_exc.value.code == 0

    proc = subprocess.run(
        [sys.executable, "-m", "meteoswiss_async", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == "meteoswiss-async 1.0.0"


def test_weather_and_global_flags(
    mock_api: tuple[str, MockApiState],
) -> None:
    _, state = mock_api

    # Global flags before and after subcommand, PLZ skips Swisstopo.
    # Default fixture has currentWeather.time = 17:10 UTC and hourly 12:00..17:00 UTC -> 1 upcoming hour.
    code, out, err = _run(["--json", "weather", "8001", "--hourly", "3", "--days", "2"])
    assert code == 0 and err == ""
    data = json.loads(out)
    assert data["ok"] is True
    assert data["schema_version"] == SCHEMA_VERSION
    assert data["command"] == "weather"
    assert data["source"] == "MeteoSwiss"
    assert data["data"]["location"] is None
    assert data["data"]["postal_code"] == "8001"
    assert len(data["data"]["hourly_forecasts"]) == 1
    assert (
        data["data"]["hourly_forecasts"][0]["datetime"] == "2026-12-28T17:00:00+00:00"
    )
    assert len(data["data"]["forecast"]) == 2
    assert state.requests[-1][0] == "/v1/plzDetail"
    assert state.requests[-1][1]["plz"] == "800100"
    assert "time_local" in data["data"]["current_weather"]

    # Earlier currentWeather.time (13:10 UTC) drops 12:00 UTC and slices next 3 upcoming hours.
    state.plz_current_time_ms = 1798463400000
    code, out, err = _run(["--json", "weather", "8001", "--hourly", "3", "--days", "2"])
    assert code == 0 and err == ""
    data = json.loads(out)
    assert [h["datetime"] for h in data["data"]["hourly_forecasts"]] == [
        "2026-12-28T13:00:00+00:00",
        "2026-12-28T14:00:00+00:00",
        "2026-12-28T15:00:00+00:00",
    ]

    # When currentWeather.time is past all graph entries, falls back to full list rather than empty.
    state.plz_current_time_ms = 1798500000000
    code, out, err = _run(["--json", "weather", "8001", "--hourly", "3"])
    assert code == 0 and err == ""
    data = json.loads(out)
    assert len(data["data"]["hourly_forecasts"]) == 3
    assert (
        data["data"]["hourly_forecasts"][0]["datetime"] == "2026-12-28T12:00:00+00:00"
    )
    state.plz_current_time_ms = None

    # Flags after subcommand + language + UTC timezone.
    code, out, err = _run(
        ["weather", "Zurich", "--json", "--lang", "de", "--tz", "UTC"]
    )
    assert code == 0 and err == ""
    data = json.loads(out)
    assert data["data"]["location"]["postal_code"] == "8001"
    assert data["data"]["current_weather"]["time_local"].endswith("+00:00")
    plz_req = [r for r in state.requests if r[0] == "/v1/plzDetail"][-1]
    assert plz_req[2]["Accept-Language"] == "de"

    # Coordinates lookup + Markdown + Rich.
    code, out, err = _run(
        ["weather", "--lat", "47.3769", "--lon", "8.5417", "--format", "markdown"]
    )
    assert code == 0 and err == ""
    assert "# Weather — Zürich (8001)" in out
    assert "## Warnings" in out
    assert "https://www.slf.ch/qr/wr" in out
    assert "slfwhiterisk://" not in out
    assert "## Hourly Forecast" in out
    assert "## Daily Forecast" in out
    assert "*Source: MeteoSwiss*" in out

    # Direct PLZ lookup uses "PLZ 8001" fallback title instead of "Switzerland".
    code, out, err = _run(["weather", "8001", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "# Weather — PLZ 8001" in out

    code, out, err = _run(["weather", "8001", "--format", "rich"])
    assert code == 0 and err == ""
    assert "MeteoSwiss Weather" in out
    assert "PLZ 8001" in out
    assert "Clear Night" in out
    assert "Hourly Forecast" in out
    assert "Daily Forecast" in out
    assert "Level 3 — Rain" in out
    assert "Level 2 — Avalanche" in out

    # Auto format: non-TTY -> JSON, TTY + rich -> Rich, TTY no rich -> Markdown.
    code, out, err = _run(["weather", "8001"], tty=False)
    assert code == 0 and err == ""
    assert json.loads(out)["ok"] is True

    code, out, err = _run(["weather", "8001"], tty=True)
    assert code == 0 and err == ""
    assert "MeteoSwiss Weather" in out

    # City not found -> exit 3.
    code, _, err = _run(["--json", "weather", "Atlantis"])
    assert code == 3
    assert json.loads(err)["error"]["type"] == "MeteoSwissNotFoundError"

    # Format=json with equals sign on parse error.
    code, _, err = _run(["--format=json", "weather", "--bogus"])
    assert code == 2
    assert json.loads(err)["error"]["type"] == "UsageError"


def test_auto_format_tty_without_rich_and_missing_rich(
    mock_api: tuple[str, MockApiState],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli_main_module = importlib.import_module("meteoswiss_async.cli.main")
    monkeypatch.setattr(cli_main_module, "is_rich_available", lambda: False)
    code, out, err = _run(["weather", "8001"], tty=True)
    assert code == 0 and err == ""
    assert out.startswith("# Weather —")

    code, _, err = _run(["--format", "rich", "weather", "8001"])
    assert code == 2
    assert "pip install 'meteoswiss-async[cli]'" in err

    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("rich"):
            raise ImportError("No module named 'rich'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MissingCliDependencyError, match=r"meteoswiss-async\[cli\]"):
        _import_rich()


def test_warnings_station_stations(
    mock_api: tuple[str, MockApiState],
) -> None:
    _, state = mock_api

    code, out, err = _run(["warnings", "8001", "--json"])
    assert code == 0 and err == ""
    warn_data = json.loads(out)["data"]
    assert warn_data["postal_code"] == "8001"
    assert warn_data["count"] == 2
    assert warn_data["warnings"][0]["warn_type_name"] == "rain"
    assert warn_data["warnings"][1]["warn_type_name"] == "avalanche"

    code, out, err = _run(["warnings", "Zurich", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "Heavy rain expected" in out
    assert "Avalanche bulletin" in out
    assert "https://www.slf.ch/qr/wr" in out
    assert "slfwhiterisk://" not in out

    code, out, err = _run(
        ["warnings", "--lat", "47.3769", "--lon", "8.5417", "--format", "rich"]
    )
    assert code == 0 and err == ""
    assert "Active warnings for" in out

    state.plz_drop_warnings = True
    code, out, err = _run(["warnings", "8001", "--format", "rich"])
    assert code == 0 and err == ""
    assert "No active warnings for PLZ 8001" in out
    code, out, err = _run(["warnings", "8001", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "# Warnings — PLZ 8001" in out
    assert "No active warnings." in out
    state.plz_drop_warnings = False

    # station subcommand
    code, out, err = _run(["station", "klo", "--json"])
    assert code == 0 and err == ""
    st = json.loads(out)["data"]
    assert st["station_id"] == "KLO"
    assert st["wind_cardinal_direction"] is not None
    assert st["station"] is None

    code, out, err = _run(
        [
            "station",
            "--lat",
            "47.48",
            "--lon",
            "8.53",
            "--type",
            "weather",
            "--format",
            "rich",
        ]
    )
    assert code == 0 and err == ""
    assert "Zürich / Kloten (KLO)" in out

    code, out, err = _run(
        [
            "station",
            "--lat",
            "46.3",
            "--lon",
            "7.4",
            "--type",
            "precipitation",
            "--format",
            "markdown",
        ]
    )
    assert code == 0 and err == ""
    assert "VSANZ" in out

    # stations subcommand
    code, out, err = _run(
        ["stations", "--canton", "ZH", "--type", "weather", "--limit", "1", "--json"]
    )
    assert code == 0 and err == ""
    sts = json.loads(out)["data"]
    assert sts["count"] == 1
    assert sts["stations"][0]["canton"] == "ZH"

    code, out, err = _run(
        [
            "stations",
            "--lat",
            "47.48",
            "--lon",
            "8.53",
            "--limit",
            "2",
            "--format",
            "rich",
        ]
    )
    assert code == 0 and err == ""
    assert "Dist." in out
    assert "KLO" in out

    code, out, err = _run(
        ["stations", "--lat", "47.48", "--lon", "8.53", "--format", "markdown"]
    )
    assert code == 0 and err == ""
    assert "Distance" in out

    code, out, err = _run(["stations", "--canton", "XX", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "No stations matched." in out

    code, out, err = _run(["stations", "--canton", "XX", "--format", "rich"])
    assert code == 0 and err == ""
    assert "No stations matched." in out


def test_pollen_location_and_webcams(
    mock_api: tuple[str, MockApiState],
    tmp_path: Path,
) -> None:
    _, state = mock_api

    # pollen
    code, out, err = _run(["pollen", "pbe", "--json"])
    assert code == 0 and err == ""
    pdata = json.loads(out)["data"]
    assert pdata["station_code"] == "PBE"
    assert pdata["latest"]["values"]["hazel"] == 3.0

    code, out, err = _run(
        ["pollen", "--lat", "46.95", "--lon", "7.45", "--format", "rich"]
    )
    assert code == 0 and err == ""
    assert "Pollen: Bern (PBE)" in out
    assert "Measured " in out
    assert "No/m³" in out

    code, out, err = _run(["pollen", "PBE", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "# Pollen — PBE" in out
    assert "Hazel" in out

    code, out, err = _run(["pollen", "--list", "--json"])
    assert code == 0 and err == ""
    assert json.loads(out)["data"]["count"] == 2

    code, out, err = _run(["pollen", "--list", "--format", "rich"])
    assert code == 0 and err == ""
    assert "MeteoSwiss Pollen Stations" in out

    code, out, err = _run(["pollen", "--list", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "# Pollen Stations (2)" in out

    code, _, err = _run(["pollen", "ZZZ", "--json"])
    assert code == 3
    assert json.loads(err)["error"]["status"] == 403

    state.empty_pollen = True
    code, out, err = _run(["pollen", "PBE", "--format", "rich"])
    assert code == 0 and err == ""
    assert "No pollen measurements available" in out
    code, out, err = _run(["pollen", "PBE", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "No pollen measurements available." in out
    state.empty_pollen = False

    # location
    code, out, err = _run(["location", "Zürich", "--limit", "1", "--json"])
    assert code == 0 and err == ""
    loc_env = json.loads(out)
    assert loc_env["source"] == "swisstopo (geo.admin.ch)"
    ldata = loc_env["data"]
    assert ldata["count"] == 1
    assert ldata["locations"][0]["postal_code"] == "8001"

    code, out, err = _run(
        ["location", "--lat", "47.3769", "--lon", "8.5417", "--format", "rich"]
    )
    assert code == 0 and err == ""
    assert "Zürich" in out
    assert "swisstopo (geo.admin.ch)" in out

    code, out, err = _run(["location", "Zürich", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "# Locations (2)" in out
    assert "*Source: swisstopo (geo.admin.ch)*" in out

    state.empty_locations = True
    code, out, err = _run(["location", "Atlantis", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "No locations found." in out
    code, out, err = _run(["location", "Atlantis", "--format", "rich"])
    assert code == 0 and err == ""
    assert "No locations found." in out
    assert "swisstopo (geo.admin.ch)" in out
    state.empty_locations = False

    # webcams
    code, out, err = _run(["webcams", "--json"])
    assert code == 0 and err == ""
    wdata = json.loads(out)["data"]
    assert wdata["count"] == 1
    assert wdata["webcams"][0]["station_id"] == "BIV"
    assert "preview_base64" not in wdata["webcams"][0]
    assert "distance_km" not in wdata["webcams"][0]
    assert wdata["webcams"][0]["preview_size_bytes"] > 0

    save_target = tmp_path / "cams" / "bivio.jpg"
    code, out, err = _run(
        ["webcams", "--station", "biv", "--save", str(save_target), "--format", "rich"]
    )
    assert code == 0 and err == ""
    assert save_target.read_bytes().startswith(b"\xff\xd8")
    assert "Saved preview to:" in out

    code, out, err = _run(
        [
            "webcams",
            "--lat",
            "46.46",
            "--lon",
            "9.67",
            "--save",
            str(save_target),
            "--format",
            "markdown",
        ]
    )
    assert code == 0 and err == ""
    assert "Saved preview to:" in out
    assert "Distance" in out
    assert "BIV" in out

    code, out, err = _run(
        ["webcams", "--lat", "46.46", "--lon", "9.67", "--format", "rich"]
    )
    assert code == 0 and err == ""
    assert "Dist." in out
    assert "BIV" in out

    code, out, err = _run(["webcams", "--lat", "46.46", "--lon", "9.67", "--json"])
    assert code == 0 and err == ""
    assert "distance_km" in json.loads(out)["data"]["webcams"][0]

    code, _, err = _run(["webcams", "--station", "NOPE", "--json"])
    assert code == 3

    state.empty_webcams = True
    code, _, err = _run(["webcams", "--lat", "46.46", "--lon", "9.67", "--json"])
    assert code == 3
    code, _, err = _run(["webcams", "--save", str(save_target), "--json"])
    assert code == 3
    code, out, err = _run(["webcams", "--format", "markdown"])
    assert code == 0 and err == ""
    assert "No webcam previews found." in out
    code, out, err = _run(["webcams", "--format", "rich"])
    assert code == 0 and err == ""
    assert "No webcam previews found." in out


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["weather"],
        ["weather", "   "],
        ["weather", "8001", "--lat", "47.0", "--lon", "8.0"],
        ["weather", "--lat", "47.0"],
        ["weather", "--lat", "99.0", "--lon", "8.0"],
        ["weather", "--lat", "47.0", "--lon", "200.0"],
        ["weather", "8001", "--hourly", "-1"],
        ["weather", "8001", "--days", "0"],
        ["weather", "8001", "--tz", "Mars/Olympus"],
        ["weather", "8001", "--timeout", "0"],
        ["weather", "8001", "--timeout", "nan"],
        ["station"],
        ["station", "KLO", "--lat", "47.0", "--lon", "8.0"],
        ["stations", "--limit", "0"],
        ["pollen"],
        ["pollen", "--list", "PBE"],
        ["pollen", "PBE", "--lat", "47.0", "--lon", "8.0"],
        ["location"],
        ["location", "Zurich", "--lat", "47.0", "--lon", "8.0"],
        ["location", "Zurich", "--limit", "0"],
        ["webcams", "--station", "BIV", "--lat", "47.0", "--lon", "8.0"],
    ],
)
def test_usage_and_validation_exit_2(
    mock_api: tuple[str, MockApiState], argv: list[str]
) -> None:
    code, _, err = _run([*argv, "--json"])
    assert code == 2
    payload = json.loads(err)
    assert payload["ok"] is False
    assert payload["schema_version"] == SCHEMA_VERSION


def test_error_exit_codes(
    mock_api: tuple[str, MockApiState],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _, state = mock_api

    # 3: NotFound
    state.plz_status = 404
    code, _, err = _run(["weather", "8001", "--json"])
    assert code == 3
    err_obj = json.loads(err)["error"]
    assert err_obj["type"] == "MeteoSwissNotFoundError"
    assert err_obj["status"] == 404

    # 4: Rate limit with Retry-After
    state.plz_status = 429
    state.plz_headers = {"Retry-After": "12"}
    code, _, err = _run(["weather", "8001", "--json"])
    assert code == 4
    err_obj = json.loads(err)["error"]
    assert err_obj["type"] == "MeteoSwissRateLimitError"
    assert err_obj["status"] == 429
    assert err_obj["retry_after"] == 12.0

    # 5: Server API error
    state.plz_status = 500
    state.plz_headers = {}
    code, _, err = _run(["weather", "8001", "--json"])
    assert code == 5
    err_obj = json.loads(err)["error"]
    assert err_obj["type"] == "MeteoSwissApiError"
    assert err_obj["status"] == 500

    # 5: Invalid JSON response
    state.plz_status = 200
    state.plz_body = "{not-json"
    code, _, err = _run(["weather", "8001", "--json"])
    assert code == 5
    assert json.loads(err)["error"]["type"] == "MeteoSwissInvalidResponseError"

    # 4: Timeout
    state.plz_body = None
    state.plz_delay = 0.2
    code, _, err = _run(["weather", "8001", "--timeout", "0.02", "--json"])
    assert code == 4
    assert json.loads(err)["error"]["type"] == "MeteoSwissTimeoutError"

    # 4: Connection error
    state.plz_delay = 0.0
    monkeypatch.setattr(client_module, "METEOSWISS_API_URL", "http://127.0.0.1:1/v1")
    code, _, err = _run(["weather", "8001", "--timeout", "1.0", "--json"])
    assert code == 4
    assert json.loads(err)["error"]["type"] == "MeteoSwissConnectionError"

    # 2: OSError when --save points at an existing directory
    bad_dir = tmp_path / "existing_dir"
    bad_dir.mkdir()
    code, _, err = _run(["webcams", "--save", str(bad_dir), "--format", "markdown"])
    assert code == 2
    assert "Error (" in err


def test_render_helpers_edge_cases() -> None:
    assert is_rich_available() is True

    w = Weather.from_dict(json.loads(_load_text("plz_detail.json")))
    loc = Location(
        postal_code="8001",
        plz="800100",
        name="Zürich",
        canton="ZH",
        latitude=47.3769,
        longitude=8.5417,
    )
    weather_payload = serialize_weather(
        w, location=loc, tz=TZ_ZH, hourly_limit=4, days_limit=2
    )
    assert "ok" in json.loads(format_json_success("weather", weather_payload))
    err_json = json.loads(
        format_json_error("Boom", "oops", status=503, retry_after=2.5)
    )
    assert err_json["error"] == {
        "type": "Boom",
        "message": "oops",
        "status": 503,
        "retry_after": 2.5,
    }

    assert render_markdown("custom", {"a": 1}, tz=TZ_ZH) == '{\n  "a": 1\n}'
    empty_pollen_md = render_markdown(
        "pollen_stations", {"count": 0, "stations": []}, tz=TZ_ZH
    )
    assert "No pollen stations available." in empty_pollen_md

    # Ensure Rich renderers tolerate minimal/edge payloads cleanly (naive ISO, unknown condition, bools).
    minimal_weather: dict[str, Any] = {
        "location": {"plz": "800100"},
        "current_weather": {
            "temperature": True,
            "condition": "not-a-real-condition",
            "time": "2026-12-28T10:00:00",
        },
        "warnings": [
            {
                "warn_type_name": "wind",
                "warn_level": 5,
                "outlook": True,
                "valid_from": "not-iso",
                "valid_to": None,
                "links": [
                    "not-a-mapping",
                    {"text": "Plain reference", "url": ""},
                    {"text": "App link", "url": "custom://app"},
                ],
            }
        ],
        "forecast": [],
        "hourly_forecasts": [
            {
                "datetime": "2026-12-28T10:00:00",
                "temperature": 5.0,
                "precipitation": None,
                "precipitation_probability": None,
                "wind_speed": 10.0,
                "wind_cardinal_direction": "W",
                "condition": "windy",
            },
            {
                "datetime": "2026-12-28T11:00:00",
                "temperature": 5.5,
                "precipitation": None,
                "precipitation_probability": None,
                "wind_speed": 8.0,
                "wind_cardinal_direction": "VAR",
                "condition": "windy",
            },
        ],
        "sunrise": [],
        "sunset": [],
    }
    buf = io.StringIO()
    render_weather(minimal_weather, tz=TZ_ZH, stream=buf)
    assert "800100" in buf.getvalue()
    assert "(outlook)" in buf.getvalue()
    assert "Plain reference" in buf.getvalue()
    assert "VAR" in buf.getvalue()

    md_minimal = render_markdown("weather", minimal_weather, tz=TZ_ZH)
    assert "800100" in md_minimal
    assert "True" in md_minimal
    assert "not-iso" in md_minimal
    assert "[App link](custom://app)" in md_minimal

    warn_buf = io.StringIO()
    render_warnings(
        serialize_warnings(w, location=None, tz=TZ_ZH), tz=TZ_ZH, stream=warn_buf
    )
    assert "Switzerland" in warn_buf.getvalue()
    info = StationInformation.from_dict(
        json.loads(_load_text("station_overview.json"))["KLO"]
    )
    render_station(
        serialize_station(info, station=None, tz=TZ_ZH), tz=TZ_ZH, stream=io.StringIO()
    )
    render_stations(serialize_stations([]), stream=io.StringIO())
    pollen_data = PollenData(station_code="PBE", measurements=[])
    render_pollen(
        serialize_pollen(pollen_data, station=None, tz=TZ_ZH),
        tz=TZ_ZH,
        stream=io.StringIO(),
    )
    render_pollen(
        serialize_pollen_stations(
            [
                PollenStation(
                    code="PBE",
                    name="Bern",
                    canton="BE",
                    station_type="Pollen",
                    data_owner="MeteoSwiss",
                    coordinates_east=2600000.0,
                    coordinates_north=1200000.0,
                    latitude=46.95,
                    longitude=7.45,
                )
            ]
        ),
        tz=TZ_ZH,
        stream=io.StringIO(),
    )
    render_locations(serialize_locations([loc]), stream=io.StringIO())
    render_webcams(serialize_webcams([]), stream=io.StringIO())

    # Naive datetime normalization in serialize_station
    naive_info = StationInformation(
        station_id="TST",
        time=datetime.datetime(2026, 12, 28, 12, 0),
        temperature=1.0,
    )
    serialized_naive = serialize_station(naive_info, station=None, tz=TZ_ZH)
    assert serialized_naive["time"].endswith("+00:00")
    assert serialized_naive["time_local"].endswith("+01:00")
    assert "TST" in render_markdown("station", serialized_naive, tz=TZ_ZH)
    assert json.loads(format_json_success("x", {}))["source"] == "MeteoSwiss"

    # Render pollen rich with None values and high count color branches.
    high_pollen: dict[str, Any] = {
        "station_code": "PZH",
        "station": {"name": "Zürich"},
        "latest": {
            "timestamp": "2026-12-28T17:00:00+00:00",
            "values": {"hazel": 60.0, "birch": 15.0, "alder": 2.0, "oak": None},
        },
        "measurements": [],
    }
    pbuf = io.StringIO()
    render_pollen(high_pollen, tz=TZ_ZH, stream=pbuf)
    assert "Zürich (PZH)" in pbuf.getvalue()
