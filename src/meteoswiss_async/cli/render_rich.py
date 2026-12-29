"""Lazy Rich terminal rendering for meteoswiss-async CLI."""

from __future__ import annotations

import datetime
import importlib.util
from collections.abc import Mapping, Sequence
from typing import Any, TextIO
from zoneinfo import ZoneInfo

from ..model import Condition
from .art import bar_gauge, get_weather_art, temp_sparkline, wind_arrow
from .render_agent import _preferred_link_url

__all__ = [
    "MissingCliDependencyError",
    "is_rich_available",
    "render_locations",
    "render_pollen",
    "render_station",
    "render_stations",
    "render_warnings",
    "render_weather",
    "render_webcams",
]

_WARN_LEVEL_STYLES: dict[int, str] = {
    1: "green",
    2: "yellow",
    3: "orange3",
    4: "red",
    5: "bold magenta",
}


class MissingCliDependencyError(RuntimeError):
    """Raised when Rich terminal output is requested without optional CLI deps."""


def is_rich_available() -> bool:
    """Return True if the optional ``rich`` dependency is importable."""
    return importlib.util.find_spec("rich") is not None


def _import_rich() -> tuple[Any, Any, Any, Any]:
    """Lazily import Rich components, raising MissingCliDependencyError if absent."""
    try:
        from rich.console import Console
        from rich.panel import Panel
        from rich.table import Table
        from rich.text import Text
    except ImportError as err:
        raise MissingCliDependencyError(
            "Rich output requires optional CLI dependencies. "
            "Install with: pip install 'meteoswiss-async[cli]'"
        ) from err
    return Console, Panel, Table, Text


def _make_console(console_cls: Any, stream: TextIO | None) -> Any:
    return console_cls() if stream is None else console_cls(file=stream)


def _fmt_iso(raw: str | None, tz: ZoneInfo, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if not raw:
        return "—"
    try:
        dt = datetime.datetime.fromisoformat(raw)
    except ValueError:
        return raw
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.UTC)
    return dt.astimezone(tz).strftime(fmt)


def _fmt_num(value: Any, unit: str = "", digits: int = 1) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value}{unit}"
    if isinstance(value, float):
        return f"{value:.{digits}f}{unit}"
    return f"{value}{unit}"


_CONDITION_LABELS: dict[Condition, str] = {
    Condition.UNKNOWN: "Unknown",
    Condition.CLEAR_NIGHT: "Clear Night",
    Condition.CLOUDY: "Cloudy",
    Condition.FOG: "Fog",
    Condition.HAIL: "Hail",
    Condition.LIGHTNING: "Lightning",
    Condition.LIGHTNING_RAINY: "Thunderstorm",
    Condition.PARTLY_CLOUDY: "Partly Cloudy",
    Condition.POURING: "Heavy Rain",
    Condition.RAINY: "Rainy",
    Condition.SNOWY: "Snowy",
    Condition.SNOWY_RAINY: "Sleet / Rain & Snow",
    Condition.SUNNY: "Sunny",
    Condition.WINDY: "Windy",
    Condition.WINDY_VARIANT: "Windy & Cloudy",
    Condition.EXCEPTIONAL: "Exceptional",
}


def _condition_label(value: Any) -> str:
    cond = _parse_condition(value)
    return _CONDITION_LABELS.get(cond, cond.value)


def _location_title(
    location: Mapping[str, Any] | None, *, postal_code: str | None = None
) -> str:
    if not location:
        return f"PLZ {postal_code[:4]}" if postal_code else "Switzerland"
    name = str(location.get("name") or "").strip()
    plz_code = str(location.get("postal_code") or "").strip()
    canton = location.get("canton")
    parts: list[str] = []
    if name:
        parts.append(name)
    if plz_code:
        parts.append(f"({plz_code})")
    if canton:
        parts.append(f"[{canton}]")
    return " ".join(parts) if parts else str(location.get("plz") or "Switzerland")


def _parse_condition(value: Any) -> Condition:
    try:
        return Condition(str(value))
    except ValueError:
        return Condition.UNKNOWN


def _render_warning_panels(
    console: Any,
    panel_cls: Any,
    warnings: Sequence[Mapping[str, Any]],
    tz: ZoneInfo,
) -> None:
    for warning in warnings:
        raw_level = warning.get("warn_level")
        level = int(raw_level) if isinstance(raw_level, int) else 0
        style = _WARN_LEVEL_STYLES.get(level, "cyan")
        warn_type = (
            str(warning.get("warn_type_name") or warning.get("warn_type") or "warning")
            .replace("_", " ")
            .title()
        )
        outlook = " [dim](outlook)[/]" if warning.get("outlook") else ""
        start = _fmt_iso(
            warning.get("valid_from_local") or warning.get("valid_from"), tz
        )
        end = _fmt_iso(warning.get("valid_to_local") or warning.get("valid_to"), tz)
        body_lines = [f"[{style}]Valid:[/] {start} → {end}"]
        text = warning.get("text")
        if text:
            body_lines.append(str(text))
        else:
            links = warning.get("links") or []
            if links:
                formatted_links: list[str] = []
                for link in links:
                    if not isinstance(link, Mapping):
                        continue
                    label = str(link.get("text") or link.get("url") or "").strip()
                    href = _preferred_link_url(link)
                    if label and href:
                        formatted_links.append(f"[link={href}][underline]{label}[/][/]")
                    elif label:
                        formatted_links.append(label)
                if formatted_links:
                    body_lines.append(f"References: {', '.join(formatted_links)}")
        console.print(
            panel_cls(
                "\n".join(body_lines),
                title=f"[{style}]Level {level} — {warn_type}[/]{outlook}",
                border_style=style,
            )
        )


def render_weather(
    payload: dict[str, Any],
    *,
    tz: ZoneInfo,
    hourly_limit: int = 12,
    days_limit: int = 6,
    stream: TextIO | None = None,
) -> None:
    """Render weather overview, warnings, hourly sparkline table, and daily forecast."""
    console_cls, panel_cls, table_cls, text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    loc_title = _location_title(
        payload.get("location"), postal_code=payload.get("postal_code")
    )
    cw = payload.get("current_weather") or {}
    condition = _parse_condition(cw.get("condition"))
    art_lines = "\n".join(get_weather_art(condition))

    forecast = list(payload.get("forecast") or [])[: max(0, days_limit)]
    hourly = list(payload.get("hourly_forecasts") or [])[: max(0, hourly_limit)]

    stat_lines = [
        f"[bold]{loc_title}[/]",
        f"[bold cyan]{_fmt_num(cw.get('temperature'), ' °C')}[/]  [white]{_condition_label(condition)}[/]",
    ]
    if forecast:
        today = forecast[0]
        stat_lines.append(
            f"Today: [blue]{_fmt_num(today.get('temperature_min'), '°')}[/] / "
            f"[red]{_fmt_num(today.get('temperature_max'), '°')}[/]"
        )
    sunrises = payload.get("sunrise") or []
    sunsets = payload.get("sunset") or []
    if sunrises or sunsets:
        sr = _fmt_iso(sunrises[0], tz, "%H:%M") if sunrises else "—"
        ss = _fmt_iso(sunsets[0], tz, "%H:%M") if sunsets else "—"
        stat_lines.append(f"Sun:   [yellow]↑ {sr}[/]   [orange3]↓ {ss}[/]")
    obs_time = _fmt_iso(cw.get("time_local") or cw.get("time"), tz)
    stat_lines.append(f"[dim]Observed {obs_time} ({tz.key})[/]")

    grid = table_cls.grid(padding=(0, 3))
    grid.add_column(justify="left")
    grid.add_column(justify="left")
    grid.add_row(
        text_cls.from_markup(art_lines), text_cls.from_markup("\n".join(stat_lines))
    )

    console.print(panel_cls(grid, title="MeteoSwiss Weather", border_style="cyan"))

    warnings = list(payload.get("warnings") or [])
    if warnings:
        _render_warning_panels(console, panel_cls, warnings, tz)

    if hourly:
        temps = [
            float(h["temperature"])
            for h in hourly
            if isinstance(h.get("temperature"), (int, float))
            and not isinstance(h.get("temperature"), bool)
        ]
        max_precip = max(
            (
                float(h["precipitation"])
                for h in hourly
                if isinstance(h.get("precipitation"), (int, float))
                and not isinstance(h.get("precipitation"), bool)
            ),
            default=0.0,
        )
        spark = temp_sparkline(temps)
        title = f"Hourly Forecast  [yellow]{spark}[/]" if spark else "Hourly Forecast"
        hourly_table = table_cls(title=title, header_style="bold cyan")
        hourly_table.add_column("Time", no_wrap=True)
        hourly_table.add_column("Temp", justify="right")
        hourly_table.add_column("Precip", justify="left")
        hourly_table.add_column("Prob", justify="right")
        hourly_table.add_column("Wind", justify="right")
        hourly_table.add_column("Condition")

        for hour in hourly:
            raw_time = hour.get("datetime_local") or hour.get("datetime")
            t_str = _fmt_iso(raw_time, tz, "%a %H:%M")
            p_raw = hour.get("precipitation")
            p_val = (
                float(p_raw)
                if isinstance(p_raw, (int, float)) and not isinstance(p_raw, bool)
                else 0.0
            )
            p_bar = bar_gauge(p_val, max(max_precip, 1.0), width=6)
            p_cell = f"{_fmt_num(p_raw, ' mm')} [cyan]{p_bar}[/]"
            wd = hour.get("wind_cardinal_direction")
            arrow = wind_arrow(str(wd) if wd is not None else None)
            wind_parts = [_fmt_num(hour.get("wind_speed"), " km/h", digits=0)]
            if arrow and wd:
                wind_parts.append(f"{arrow} {wd}")
            elif wd:
                wind_parts.append(str(wd))
            hourly_table.add_row(
                t_str,
                _fmt_num(hour.get("temperature"), " °C"),
                p_cell,
                _fmt_num(hour.get("precipitation_probability"), "%", digits=0),
                " ".join(wind_parts),
                _condition_label(hour.get("condition")),
            )
        console.print(hourly_table)

    if forecast:
        daily_table = table_cls(title="Daily Forecast", header_style="bold green")
        daily_table.add_column("Date", no_wrap=True)
        daily_table.add_column("Low", justify="right")
        daily_table.add_column("High", justify="right")
        daily_table.add_column("Precip", justify="right")
        daily_table.add_column("Condition")

        for day in forecast:
            daily_table.add_row(
                str(day.get("day_date") or "—"),
                f"[blue]{_fmt_num(day.get('temperature_min'), ' °C')}[/]",
                f"[red]{_fmt_num(day.get('temperature_max'), ' °C')}[/]",
                _fmt_num(day.get("precipitation"), " mm"),
                _condition_label(day.get("condition")),
            )
        console.print(daily_table)

    console.print("[dim]Source: MeteoSwiss[/]")


def render_warnings(
    payload: dict[str, Any],
    *,
    tz: ZoneInfo,
    stream: TextIO | None = None,
) -> None:
    """Render active weather and natural-hazard warnings."""
    console_cls, panel_cls, _table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    loc_title = _location_title(
        payload.get("location"), postal_code=payload.get("postal_code")
    )
    warnings = list(payload.get("warnings") or [])
    if not warnings:
        console.print(
            panel_cls(
                f"No active warnings for {loc_title}.",
                title="MeteoSwiss Warnings",
                border_style="green",
            )
        )
    else:
        console.print(f"[bold]Active warnings for {loc_title}[/]")
        _render_warning_panels(console, panel_cls, warnings, tz)
    console.print("[dim]Source: MeteoSwiss[/]")


def render_station(
    payload: dict[str, Any],
    *,
    tz: ZoneInfo,
    stream: TextIO | None = None,
) -> None:
    """Render live observations for a single measurement station."""
    console_cls, panel_cls, table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    station = payload.get("station")
    station_id = str(payload.get("station_id") or "")
    title = (
        f"{station.get('name')} ({station_id})"
        if isinstance(station, Mapping) and station.get("name")
        else station_id
    )
    obs_time = _fmt_iso(payload.get("time_local") or payload.get("time"), tz)

    table = table_cls(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value")

    wd = payload.get("wind_cardinal_direction")
    arrow = wind_arrow(str(wd) if wd is not None else None)
    wind_val = _fmt_num(payload.get("wind_speed"), " km/h")
    if wd:
        wind_val = f"{wind_val} {arrow} {wd}"

    rows: tuple[tuple[str, str], ...] = (
        ("Observed", f"{obs_time} ({tz.key})"),
        ("Temperature", _fmt_num(payload.get("temperature"), " °C")),
        ("Humidity", _fmt_num(payload.get("humidity"), "%", digits=0)),
        ("Dew point", _fmt_num(payload.get("dew_point"), " °C")),
        ("Precipitation", _fmt_num(payload.get("precipitation"), " mm")),
        ("Wind", wind_val),
        ("Wind gust", _fmt_num(payload.get("wind_gust"), " km/h")),
        ("Pressure (QFE)", _fmt_num(payload.get("pressure_station"), " hPa")),
        ("Pressure (QFF)", _fmt_num(payload.get("pressure_sea"), " hPa")),
        ("Pressure (QNH)", _fmt_num(payload.get("pressure_standard"), " hPa")),
        ("Sunshine", _fmt_num(payload.get("sunshine"), " min", digits=0)),
        (
            "Global radiation",
            _fmt_num(payload.get("global_radiation"), " W/m²", digits=0),
        ),
        ("Snow (new)", _fmt_num(payload.get("snow_new"), " cm", digits=0)),
        ("Snow (total)", _fmt_num(payload.get("snow_total"), " cm", digits=0)),
    )
    for label, value in rows:
        if value != "—":
            table.add_row(label, value)

    console.print(panel_cls(table, title=f"Station: {title}", border_style="cyan"))
    console.print("[dim]Source: MeteoSwiss[/]")


def render_stations(
    payload: dict[str, Any],
    *,
    stream: TextIO | None = None,
) -> None:
    """Render a table of automatic measurement stations."""
    console_cls, panel_cls, table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    stations = list(payload.get("stations") or [])
    if not stations:
        console.print(
            panel_cls(
                "No stations matched.",
                title="MeteoSwiss Stations",
                border_style="yellow",
            )
        )
        console.print("[dim]Source: MeteoSwiss[/]")
        return

    has_dist = any("distance_km" in s for s in stations if isinstance(s, Mapping))

    table = table_cls(
        title=f"MeteoSwiss Stations ({payload.get('count', len(stations))})",
        header_style="bold cyan",
    )
    table.add_column("Code", style="bold")
    table.add_column("Name")
    table.add_column("Canton")
    table.add_column("Elev.", justify="right")
    table.add_column("Type")
    if has_dist:
        table.add_column("Dist.", justify="right")

    for st in stations:
        row = [
            str(st.get("code") or ""),
            str(st.get("name") or ""),
            str(st.get("canton") or ""),
            _fmt_num(st.get("station_height"), " m", digits=0),
            str(st.get("station_type") or ""),
        ]
        if has_dist:
            row.append(_fmt_num(st.get("distance_km"), " km", digits=2))
        table.add_row(*row)

    console.print(table)
    console.print("[dim]Source: MeteoSwiss[/]")


def render_pollen(
    payload: dict[str, Any],
    *,
    tz: ZoneInfo,
    stream: TextIO | None = None,
) -> None:
    """Render pollen concentrations with bar gauges or pollen station list."""
    console_cls, panel_cls, table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    if "stations" in payload and "measurements" not in payload:
        stations = list(payload.get("stations") or [])
        table = table_cls(
            title=f"MeteoSwiss Pollen Stations ({payload.get('count', len(stations))})",
            header_style="bold green",
        )
        table.add_column("Code", style="bold")
        table.add_column("Name")
        table.add_column("Canton")
        table.add_column("Elev.", justify="right")
        for st in stations:
            table.add_row(
                str(st.get("code") or ""),
                str(st.get("name") or ""),
                str(st.get("canton") or ""),
                _fmt_num(st.get("station_height"), " m", digits=0),
            )
        console.print(table)
        console.print("[dim]Source: MeteoSwiss[/]")
        return

    station = payload.get("station")
    code = str(payload.get("station_code") or "")
    title = (
        f"{station.get('name')} ({code})"
        if isinstance(station, Mapping) and station.get("name")
        else code
    )
    latest = payload.get("latest")
    if not isinstance(latest, Mapping):
        console.print(
            panel_cls(
                f"No pollen measurements available for {title}.",
                title=f"Pollen: {title}",
                border_style="yellow",
            )
        )
        console.print("[dim]Source: MeteoSwiss[/]")
        return

    ts = _fmt_iso(latest.get("timestamp_local") or latest.get("timestamp"), tz)
    values = latest.get("values") or {}
    numeric_vals = [
        float(v)
        for v in values.values()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    ]
    scale_max = max(max(numeric_vals, default=0.0), 10.0)

    table = table_cls(
        title=f"Pollen: {title}",
        caption=f"Measured {ts} ({tz.key})",
        header_style="bold green",
    )
    table.add_column("Allergen", style="bold")
    table.add_column("Level")
    table.add_column("Count", justify="right")

    for allergen, raw_val in values.items():
        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            gauge = bar_gauge(float(raw_val), scale_max, width=16)
            color = "red" if raw_val >= 50 else ("yellow" if raw_val >= 10 else "green")
            bar_cell = f"[{color}]{gauge}[/]"
            val_cell = f"{raw_val:.1f} No/m³"
        else:
            bar_cell = f"[dim]{'░' * 16}[/]"
            val_cell = "—"
        table.add_row(str(allergen).title(), bar_cell, val_cell)

    console.print(table)
    console.print("[dim]Source: MeteoSwiss[/]")


def render_locations(
    payload: dict[str, Any],
    *,
    stream: TextIO | None = None,
) -> None:
    """Render Swisstopo location lookup matches."""
    console_cls, panel_cls, table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    locations = list(payload.get("locations") or [])
    if not locations:
        console.print(
            panel_cls(
                "No locations found.",
                title="Locations",
                border_style="yellow",
            )
        )
        console.print("[dim]Source: swisstopo (geo.admin.ch)[/]")
        return

    table = table_cls(
        title=f"Locations ({payload.get('count', len(locations))})",
        header_style="bold cyan",
    )
    table.add_column("PLZ", style="bold")
    table.add_column("Name")
    table.add_column("Canton")
    table.add_column("Lat", justify="right")
    table.add_column("Lon", justify="right")

    for loc in locations:
        table.add_row(
            str(loc.get("postal_code") or ""),
            str(loc.get("name") or ""),
            str(loc.get("canton") or "—"),
            _fmt_num(loc.get("latitude"), "", digits=5),
            _fmt_num(loc.get("longitude"), "", digits=5),
        )
    console.print(table)
    console.print("[dim]Source: swisstopo (geo.admin.ch)[/]")


def render_webcams(
    payload: dict[str, Any],
    *,
    stream: TextIO | None = None,
) -> None:
    """Render webcam preview metadata table."""
    console_cls, panel_cls, table_cls, _text_cls = _import_rich()
    console = _make_console(console_cls, stream)

    saved_path = payload.get("saved_path")
    if saved_path:
        console.print(f"[green]Saved preview to:[/] {saved_path}")

    webcams = list(payload.get("webcams") or [])
    if not webcams:
        console.print(
            panel_cls(
                "No webcam previews found.",
                title="MeteoSwiss Webcams",
                border_style="yellow",
            )
        )
        console.print("[dim]Source: MeteoSwiss[/]")
        return

    has_dist = any("distance_km" in c for c in webcams if isinstance(c, Mapping))

    table = table_cls(
        title=f"MeteoSwiss Webcams ({payload.get('count', len(webcams))})",
        header_style="bold cyan",
    )
    table.add_column("Station", style="bold")
    table.add_column("Name")
    table.add_column("Lat", justify="right")
    table.add_column("Lon", justify="right")
    table.add_column("Size", justify="right")
    if has_dist:
        table.add_column("Dist.", justify="right")

    for cam in webcams:
        row = [
            str(cam.get("station_id") or ""),
            str(cam.get("station_name") or ""),
            _fmt_num(cam.get("lat"), "", digits=4),
            _fmt_num(cam.get("lon"), "", digits=4),
            _fmt_num(cam.get("preview_size_bytes"), " B", digits=0),
        ]
        if has_dist:
            row.append(_fmt_num(cam.get("distance_km"), " km", digits=2))
        table.add_row(*row)
    console.print(table)
    console.print("[dim]Source: MeteoSwiss[/]")
