"""Argument parsing and async command dispatch for the meteoswiss CLI."""

from __future__ import annotations

import argparse
import asyncio
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, NoReturn, TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..client import MeteoSwissClient
from ..const import DEFAULT_TIMEOUT, PACKAGE_VERSION, Language
from ..errors import (
    MeteoSwissApiError,
    MeteoSwissConnectionError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissRateLimitError,
    MeteoSwissTimeoutError,
)
from ..helpers import (
    haversine_distance_km,
    normalize_postal_code,
    normalize_station_code,
)
from ..model import Location, StationType
from .render_agent import (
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
from .render_rich import (
    MissingCliDependencyError,
    is_rich_available,
    render_locations,
    render_pollen,
    render_station,
    render_stations,
    render_warnings,
    render_weather,
    render_webcams,
)
from .skill import get_skill_path, get_skill_text, install_skill

__all__ = ["entrypoint", "main"]

OutputFormat = Literal["rich", "json", "markdown"]

_STATION_TYPE_MAP: dict[str, StationType] = {
    "weather": StationType.WEATHER_STATION,
    "precipitation": StationType.PRECIPITATION_STATION,
}


class _UsageError(ValueError):
    """Raised when CLI arguments fail parsing or validation."""


class _CliParser(argparse.ArgumentParser):
    """ArgumentParser that routes output to injected streams and raises _UsageError."""

    def __init__(
        self,
        *args: Any,
        stdout_stream: TextIO | None = None,
        stderr_stream: TextIO | None = None,
        **kwargs: Any,
    ) -> None:
        self._stdout_stream = stdout_stream
        self._stderr_stream = stderr_stream
        super().__init__(*args, **kwargs)

    def _print_message(self, message: str, file: Any = None) -> None:
        if not message:
            return
        if file is sys.stderr or file is None:
            target = (
                self._stderr_stream if self._stderr_stream is not None else sys.stderr
            )
        else:
            target = (
                self._stdout_stream if self._stdout_stream is not None else sys.stdout
            )
        target.write(message)

    def error(self, message: str) -> NoReturn:
        raise _UsageError(message)


def _build_parser(stdout_stream: TextIO, stderr_stream: TextIO) -> _CliParser:
    def _make_sub(*args: Any, **kwargs: Any) -> _CliParser:
        return _CliParser(
            *args,
            stdout_stream=stdout_stream,
            stderr_stream=stderr_stream,
            **kwargs,
        )

    global_parent = _make_sub(add_help=False)
    global_parent.add_argument(
        "--format",
        choices=("auto", "rich", "json", "markdown"),
        default=argparse.SUPPRESS,
        help="Output format (default: auto).",
    )
    global_parent.add_argument(
        "--json",
        dest="json_flag",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Shorthand for --format json.",
    )
    global_parent.add_argument(
        "--lang",
        choices=("de", "fr", "it", "en"),
        default=argparse.SUPPRESS,
        help="Response language (default: en).",
    )
    global_parent.add_argument(
        "--tz",
        default=argparse.SUPPRESS,
        help="IANA timezone for local timestamps (default: Europe/Zurich).",
    )
    global_parent.add_argument(
        "--timeout",
        type=float,
        default=argparse.SUPPRESS,
        help=f"HTTP request timeout in seconds (default: {DEFAULT_TIMEOUT}).",
    )
    global_parent.add_argument(
        "--version",
        dest="show_version",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Show package version and exit.",
    )

    parser = _make_sub(
        prog="meteoswiss",
        description="CLI for live Swiss weather, warnings, stations, webcams, and pollen.",
        parents=[global_parent],
    )
    subparsers = parser.add_subparsers(dest="command", parser_class=_CliParser)

    weather = subparsers.add_parser(
        "weather",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Show current weather and forecasts for a PLZ, city, or coordinates.",
    )
    weather.add_argument("query", nargs="?", help="4/6-digit PLZ or city name.")
    weather.add_argument("--lat", type=float, default=None, help="WGS84 latitude.")
    weather.add_argument("--lon", type=float, default=None, help="WGS84 longitude.")
    weather.add_argument(
        "--hourly",
        type=int,
        default=12,
        help="Maximum hourly forecast rows (default: 12).",
    )
    weather.add_argument(
        "--days",
        type=int,
        default=6,
        help="Maximum daily forecast rows (default: 6).",
    )

    warnings = subparsers.add_parser(
        "warnings",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Show active weather and natural-hazard warnings.",
    )
    warnings.add_argument("query", nargs="?", help="4/6-digit PLZ or city name.")
    warnings.add_argument("--lat", type=float, default=None, help="WGS84 latitude.")
    warnings.add_argument("--lon", type=float, default=None, help="WGS84 longitude.")

    station = subparsers.add_parser(
        "station",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Show live observations for a ground station or nearest coordinates.",
    )
    station.add_argument(
        "code", nargs="?", help="Station abbreviation (e.g. KLO, BER)."
    )
    station.add_argument("--lat", type=float, default=None, help="WGS84 latitude.")
    station.add_argument("--lon", type=float, default=None, help="WGS84 longitude.")
    station.add_argument(
        "--type",
        dest="station_type",
        choices=("weather", "precipitation"),
        default=None,
        help="Filter station type when searching by coordinates.",
    )

    stations = subparsers.add_parser(
        "stations",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="List automatic MeteoSwiss measurement stations.",
    )
    stations.add_argument(
        "--canton", default=None, help="Filter by canton code (e.g. ZH)."
    )
    stations.add_argument(
        "--type",
        dest="station_type",
        choices=("weather", "precipitation"),
        default=None,
        help="Filter by station type.",
    )
    stations.add_argument(
        "--lat", type=float, default=None, help="Sort by distance from latitude."
    )
    stations.add_argument(
        "--lon", type=float, default=None, help="Sort by distance from longitude."
    )
    stations.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum stations to display (default: 20).",
    )

    pollen = subparsers.add_parser(
        "pollen",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Show pollen concentrations or list pollen stations.",
    )
    pollen.add_argument("code", nargs="?", help="Pollen station code (e.g. PBE, PZH).")
    pollen.add_argument("--lat", type=float, default=None, help="WGS84 latitude.")
    pollen.add_argument("--lon", type=float, default=None, help="WGS84 longitude.")
    pollen.add_argument(
        "--list",
        dest="list_stations",
        action="store_true",
        help="List all pollen monitoring stations.",
    )

    location = subparsers.add_parser(
        "location",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Search Swiss locations or reverse-geocode coordinates to a PLZ.",
    )
    location.add_argument("query", nargs="?", help="City name or PLZ query.")
    location.add_argument("--lat", type=float, default=None, help="WGS84 latitude.")
    location.add_argument("--lon", type=float, default=None, help="WGS84 longitude.")
    location.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Maximum results to return (default: 5).",
    )

    webcams = subparsers.add_parser(
        "webcams",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="List webcam previews or save a thumbnail JPEG.",
    )
    webcams.add_argument(
        "--station", default=None, help="Filter by station ID (e.g. BIV)."
    )
    webcams.add_argument(
        "--lat", type=float, default=None, help="Find nearest webcam to latitude."
    )
    webcams.add_argument(
        "--lon", type=float, default=None, help="Find nearest webcam to longitude."
    )
    webcams.add_argument(
        "--save",
        dest="save_path",
        default=None,
        help="Save the first matched webcam JPEG thumbnail to PATH.",
    )

    skill = subparsers.add_parser(
        "skill",
        parents=[global_parent],
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
        help="Display, locate, or install the bundled agent SKILL.md.",
    )
    skill.add_argument(
        "action",
        choices=("show", "path", "install"),
        help="Skill action to perform.",
    )
    skill.add_argument(
        "--target",
        default=None,
        help="Destination directory or .md path for `skill install`.",
    )

    return parser


def _resolve_format(
    raw_format: str, json_flag: bool, stdout_stream: TextIO
) -> OutputFormat:
    if json_flag:
        return "json"
    if raw_format == "auto":
        is_tty = stdout_stream.isatty()
        if is_tty and is_rich_available():
            return "rich"
        if is_tty:
            return "markdown"
        return "json"
    if raw_format == "rich":
        return "rich"
    if raw_format == "markdown":
        return "markdown"
    return "json"


def _parse_coords(lat: float | None, lon: float | None) -> tuple[float, float] | None:
    if lat is None and lon is None:
        return None
    if lat is None or lon is None:
        raise ValueError("Both --lat and --lon must be provided together.")
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0):
        raise ValueError(f"Invalid latitude {lat!r}: expected -90 to 90.")
    if not (math.isfinite(lon) and -180.0 <= lon <= 180.0):
        raise ValueError(f"Invalid longitude {lon!r}: expected -180 to 180.")
    return (lat, lon)


async def _resolve_plz_and_location(
    client: MeteoSwissClient,
    query: str | None,
    coords: tuple[float, float] | None,
) -> tuple[str, Location | None]:
    if query is not None and coords is not None:
        raise ValueError("Provide either a location query or --lat/--lon, not both.")
    if coords is not None:
        loc = await client.resolve_postal_code(latitude=coords[0], longitude=coords[1])
        return loc.plz, loc
    if query is None:
        raise ValueError("Provide a postal code, city name, or --lat/--lon.")
    stripped = query.strip()
    if not stripped:
        raise ValueError("Location query cannot be empty.")
    if len(stripped) in (4, 6) and stripped.isascii() and stripped.isdigit():
        return normalize_postal_code(stripped), None
    matches = await client.search_locations(query=stripped, limit=1)
    if not matches:
        raise MeteoSwissNotFoundError(
            f"No Swiss location found matching {stripped!r}", status=404
        )
    return matches[0].plz, matches[0]


async def _dispatch_async(
    args: argparse.Namespace,
    *,
    language: Language,
    request_timeout: float,
    tz: ZoneInfo,
) -> tuple[str, dict[str, Any], bytes | None]:
    command: str = args.command
    async with MeteoSwissClient(
        language=language, request_timeout=request_timeout
    ) as client:
        if command == "weather":
            if args.hourly < 0:
                raise ValueError("--hourly must be >= 0.")
            if args.days < 1:
                raise ValueError("--days must be >= 1.")
            coords = _parse_coords(args.lat, args.lon)
            plz, loc = await _resolve_plz_and_location(client, args.query, coords)
            weather = await client.get_weather(postal_code=plz)
            return (
                "weather",
                serialize_weather(
                    weather,
                    location=loc,
                    tz=tz,
                    hourly_limit=args.hourly,
                    days_limit=args.days,
                    postal_code=plz,
                ),
                None,
            )

        if command == "warnings":
            coords = _parse_coords(args.lat, args.lon)
            plz, loc = await _resolve_plz_and_location(client, args.query, coords)
            weather = await client.get_weather(postal_code=plz)
            return (
                "warnings",
                serialize_warnings(weather, location=loc, tz=tz, postal_code=plz),
                None,
            )

        if command == "station":
            coords = _parse_coords(args.lat, args.lon)
            if args.code is not None and coords is not None:
                raise ValueError(
                    "Provide either a station code or --lat/--lon, not both."
                )
            if args.code is not None:
                code = normalize_station_code(args.code)
                info = await client.get_station_information(station_code=code)
                return "station", serialize_station(info, station=None, tz=tz), None
            if coords is not None:
                st_type = (
                    _STATION_TYPE_MAP[args.station_type]
                    if args.station_type is not None
                    else None
                )
                station = await client.find_nearest_station(
                    latitude=coords[0],
                    longitude=coords[1],
                    station_type=st_type,
                )
                info = await client.get_station_information(station_code=station.code)
                return "station", serialize_station(info, station=station, tz=tz), None
            raise ValueError("Provide a station code or --lat/--lon.")

        if command == "stations":
            if args.limit < 1:
                raise ValueError("--limit must be >= 1.")
            coords = _parse_coords(args.lat, args.lon)
            all_stations = await client.get_stations()
            filtered = all_stations
            if args.canton is not None:
                target_canton = args.canton.strip().upper()
                filtered = [s for s in filtered if s.canton.upper() == target_canton]
            if args.station_type is not None:
                target_type = _STATION_TYPE_MAP[args.station_type]
                filtered = [s for s in filtered if s.station_type == target_type]
            distances: dict[str, float] | None = None
            if coords is not None:
                distances = {
                    s.code: haversine_distance_km(
                        coords[0], coords[1], s.latitude, s.longitude
                    )
                    for s in filtered
                }
                filtered = sorted(filtered, key=lambda s: distances[s.code])
            return (
                "stations",
                serialize_stations(filtered[: args.limit], distances_km=distances),
                None,
            )

        if command == "pollen":
            coords = _parse_coords(args.lat, args.lon)
            if args.list_stations:
                if args.code is not None or coords is not None:
                    raise ValueError(
                        "--list cannot be combined with a station code or --lat/--lon."
                    )
                pollen_stations = await client.get_pollen_stations()
                return (
                    "pollen_stations",
                    serialize_pollen_stations(pollen_stations),
                    None,
                )
            if args.code is not None and coords is not None:
                raise ValueError(
                    "Provide either a pollen station code or --lat/--lon, not both."
                )
            if args.code is not None:
                code = normalize_station_code(args.code)
                pollen_data = await client.get_pollen_data(station_code=code)
                return (
                    "pollen",
                    serialize_pollen(pollen_data, station=None, tz=tz),
                    None,
                )
            if coords is not None:
                p_station = await client.find_nearest_pollen_station(
                    latitude=coords[0], longitude=coords[1]
                )
                pollen_data = await client.get_pollen_data(station_code=p_station.code)
                return (
                    "pollen",
                    serialize_pollen(pollen_data, station=p_station, tz=tz),
                    None,
                )
            raise ValueError("Provide a pollen station code, --lat/--lon, or --list.")

        if command == "location":
            if args.limit < 1:
                raise ValueError("--limit must be >= 1.")
            coords = _parse_coords(args.lat, args.lon)
            if args.query is not None and coords is not None:
                raise ValueError(
                    "Provide either a search query or --lat/--lon, not both."
                )
            if coords is not None:
                loc = await client.resolve_postal_code(
                    latitude=coords[0], longitude=coords[1]
                )
                return "location", serialize_locations([loc]), None
            if args.query is not None:
                locations = await client.search_locations(
                    query=args.query, limit=args.limit
                )
                return "location", serialize_locations(locations), None
            raise ValueError("Provide a search query or --lat/--lon.")

        if command == "webcams":
            coords = _parse_coords(args.lat, args.lon)
            if args.station is not None and coords is not None:
                raise ValueError("Provide either --station or --lat/--lon, not both.")
            previews = list((await client.get_webcam_previews()).stations)
            webcam_distances: dict[str, float] | None = None
            if args.station is not None:
                norm_id = normalize_station_code(args.station)
                previews = [p for p in previews if p.station_id.upper() == norm_id]
                if not previews:
                    raise MeteoSwissNotFoundError(
                        f"Webcam for station {norm_id!r} not found", status=404
                    )
            elif coords is not None:
                if not previews:
                    raise MeteoSwissNotFoundError("No webcams available", status=404)
                cam_dists = {
                    p.station_id: haversine_distance_km(
                        coords[0], coords[1], p.lat, p.lon
                    )
                    for p in previews
                }
                nearest = min(previews, key=lambda p: cam_dists[p.station_id])
                previews = [nearest]
                webcam_distances = {nearest.station_id: cam_dists[nearest.station_id]}
            preview_bytes: bytes | None = None
            if args.save_path is not None:
                if not previews:
                    raise MeteoSwissNotFoundError(
                        "No webcam preview available to save", status=404
                    )
                preview_bytes = previews[0].preview_image_bytes
            return (
                "webcams",
                serialize_webcams(previews, distances_km=webcam_distances),
                preview_bytes,
            )

    raise _UsageError(f"Unknown command: {command!r}")


def _write_output(
    command: str,
    payload: dict[str, Any],
    *,
    output_format: OutputFormat,
    tz: ZoneInfo,
    stdout_stream: TextIO,
    hourly_limit: int = 12,
    days_limit: int = 6,
) -> None:
    if output_format == "json":
        stdout_stream.write(format_json_success(command, payload) + "\n")
        return
    if output_format == "markdown":
        stdout_stream.write(render_markdown(command, payload, tz=tz) + "\n")
        return
    if command == "weather":
        render_weather(
            payload,
            tz=tz,
            hourly_limit=hourly_limit,
            days_limit=days_limit,
            stream=stdout_stream,
        )
    elif command == "warnings":
        render_warnings(payload, tz=tz, stream=stdout_stream)
    elif command == "station":
        render_station(payload, tz=tz, stream=stdout_stream)
    elif command == "stations":
        render_stations(payload, stream=stdout_stream)
    elif command in ("pollen", "pollen_stations"):
        render_pollen(payload, tz=tz, stream=stdout_stream)
    elif command == "location":
        render_locations(payload, stream=stdout_stream)
    elif command == "webcams":
        render_webcams(payload, stream=stdout_stream)


def _write_error(
    error_type: str,
    message: str,
    *,
    output_format: OutputFormat,
    stderr_stream: TextIO,
    status: int | None = None,
    retry_after: float | None = None,
) -> None:
    if output_format == "json":
        stderr_stream.write(
            format_json_error(
                error_type,
                message,
                status=status,
                retry_after=retry_after,
            )
            + "\n"
        )
        return
    stderr_stream.write(f"Error ({error_type}): {message}\n")


def _handle_skill(
    args: argparse.Namespace,
    *,
    output_format: OutputFormat,
    stdout_stream: TextIO,
) -> int:
    action: str = args.action
    if action == "show":
        text = get_skill_text()
        if not text.endswith("\n"):
            text += "\n"
        stdout_stream.write(text)
        return 0
    if action == "path":
        path_str = str(get_skill_path())
        if output_format == "json":
            stdout_stream.write(
                format_json_success("skill", {"action": "path", "path": path_str})
                + "\n"
            )
        else:
            stdout_stream.write(path_str + "\n")
        return 0
    target = Path(args.target) if args.target is not None else None
    written = install_skill(target)
    if output_format == "json":
        stdout_stream.write(
            format_json_success("skill", {"action": "install", "path": str(written)})
            + "\n"
        )
    else:
        stdout_stream.write(f"Installed MeteoSwiss skill to {written}\n")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the meteoswiss CLI and return a deterministic process exit code."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    wants_json = "--json" in raw_argv or any(
        (
            raw_argv[idx] == "--format"
            and idx + 1 < len(raw_argv)
            and raw_argv[idx + 1] == "json"
        )
        or raw_argv[idx] == "--format=json"
        for idx in range(len(raw_argv))
    )
    fallback_format: OutputFormat = "json" if wants_json else "markdown"

    parser = _build_parser(out, err)
    try:
        args = parser.parse_args(raw_argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 0
    except _UsageError as exc:
        _write_error(
            "UsageError",
            str(exc),
            output_format=fallback_format,
            stderr_stream=err,
        )
        return 2

    if getattr(args, "show_version", False):
        out.write(f"meteoswiss-async {PACKAGE_VERSION}\n")
        return 0

    raw_format = str(getattr(args, "format", "auto"))
    json_flag = bool(getattr(args, "json_flag", False))
    output_format = _resolve_format(raw_format, json_flag, out)

    if not args.command:
        _write_error(
            "UsageError",
            "Missing command. Run `meteoswiss --help` for usage.",
            output_format=output_format,
            stderr_stream=err,
        )
        return 2

    try:
        timeout = float(getattr(args, "timeout", DEFAULT_TIMEOUT))
        if not (math.isfinite(timeout) and timeout > 0):
            raise ValueError(
                f"Invalid --timeout {timeout!r}: must be positive and finite."
            )
        tz_name = str(getattr(args, "tz", "Europe/Zurich"))
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Invalid timezone {tz_name!r}: {exc}") from exc
        lang = Language(str(getattr(args, "lang", "en")))

        if args.command == "skill":
            return _handle_skill(
                args,
                output_format=output_format,
                stdout_stream=out,
            )

        if output_format == "rich" and not is_rich_available():
            raise MissingCliDependencyError(
                "Rich output requires optional CLI dependencies. "
                "Install with: pip install 'meteoswiss-async[cli]'"
            )

        resolved_command, payload, preview_bytes = asyncio.run(
            _dispatch_async(args, language=lang, request_timeout=timeout, tz=tz)
        )
        if preview_bytes is not None and args.save_path is not None:
            dest = Path(args.save_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(preview_bytes)
            payload["saved_path"] = str(dest.resolve())
        _write_output(
            resolved_command,
            payload,
            output_format=output_format,
            tz=tz,
            stdout_stream=out,
            hourly_limit=getattr(args, "hourly", 12),
            days_limit=getattr(args, "days", 6),
        )
        return 0
    except MissingCliDependencyError as exc:
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
        )
        return 2
    except (ValueError, OSError) as exc:
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
        )
        return 2
    except MeteoSwissNotFoundError as exc:
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
            status=exc.status,
        )
        return 3
    except MeteoSwissRateLimitError as exc:
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
            status=exc.status,
            retry_after=exc.retry_after,
        )
        return 4
    except (MeteoSwissTimeoutError, MeteoSwissConnectionError) as exc:
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
        )
        return 4
    except (MeteoSwissApiError, MeteoSwissInvalidResponseError) as exc:
        status = exc.status if isinstance(exc, MeteoSwissApiError) else None
        _write_error(
            type(exc).__name__,
            str(exc),
            output_format=output_format,
            stderr_stream=err,
            status=status,
        )
        return 5


def entrypoint() -> NoReturn:
    """Console script entrypoint for ``meteoswiss``."""
    raise SystemExit(main())
