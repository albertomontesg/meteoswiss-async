"""Pure-stdlib JSON and Markdown rendering for agent and script consumption."""

from __future__ import annotations

import datetime
import json
from collections.abc import Mapping, Sequence
from typing import Any
from zoneinfo import ZoneInfo

from ..model import (
    Location,
    PollenData,
    PollenStation,
    Station,
    StationInformation,
    Weather,
    WebcamPreview,
)

__all__ = [
    "SCHEMA_VERSION",
    "format_json_error",
    "format_json_success",
    "render_markdown",
    "serialize_locations",
    "serialize_pollen",
    "serialize_pollen_stations",
    "serialize_station",
    "serialize_stations",
    "serialize_warnings",
    "serialize_weather",
    "serialize_webcams",
]

SCHEMA_VERSION = "1"


def _format_utc(dt: datetime.datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.UTC)
    return dt.astimezone(datetime.UTC).isoformat()


def _format_local(dt: datetime.datetime | None, tz: ZoneInfo) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.UTC)
    return dt.astimezone(tz).isoformat()


def _serialize_warnings(
    weather: Weather, tz: ZoneInfo
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    overview: list[dict[str, Any]] = []
    for item in weather.warnings_overview:
        entry = item.to_dict()
        entry["warn_type_name"] = item.warn_type.name.lower()
        overview.append(entry)

    details: list[dict[str, Any]] = []
    for warning in weather.warnings:
        entry = warning.to_dict()
        entry["warn_type_name"] = warning.warn_type.name.lower()
        entry["valid_from"] = _format_utc(warning.valid_from)
        entry["valid_from_local"] = _format_local(warning.valid_from, tz)
        entry["valid_to"] = _format_utc(warning.valid_to)
        entry["valid_to_local"] = _format_local(warning.valid_to, tz)
        details.append(entry)

    return overview, details


def _preferred_link_url(link: Mapping[str, Any]) -> str:
    """Prefer an HTTP(S) URL (falling back to alt_url over mobile app schemes)."""
    url = str(link.get("url") or "").strip()
    alt_url = str(link.get("alt_url") or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    if alt_url.startswith(("http://", "https://")):
        return alt_url
    return url or alt_url


def serialize_weather(
    weather: Weather,
    *,
    location: Location | None,
    tz: ZoneInfo,
    hourly_limit: int,
    days_limit: int,
    postal_code: str | None = None,
) -> dict[str, Any]:
    """Serialize a Weather payload into a JSON-compatible dictionary."""
    cw = weather.current_weather
    current_dict = cw.to_dict()
    current_dict["condition"] = cw.condition.value
    current_dict["time"] = _format_utc(cw.time)
    current_dict["time_local"] = _format_local(cw.time, tz)

    overview, warnings = _serialize_warnings(weather, tz)

    forecast_days: list[dict[str, Any]] = []
    for day in weather.forecast[: max(0, days_limit)]:
        entry = day.to_dict()
        entry["condition"] = day.condition.value
        forecast_days.append(entry)

    obs_utc = (
        cw.time.replace(tzinfo=datetime.UTC)
        if cw.time.tzinfo is None
        else cw.time.astimezone(datetime.UTC)
    )
    current_hour = obs_utc.replace(minute=0, second=0, microsecond=0)

    all_hourly = weather.graph.hourly_forecasts
    upcoming_hourly = [h for h in all_hourly if h.datetime >= current_hour]
    selected_hourly = upcoming_hourly if upcoming_hourly else all_hourly

    hourly_items: list[dict[str, Any]] = []
    for hour in selected_hourly[: max(0, hourly_limit)]:
        entry = hour.to_dict()
        entry["condition"] = hour.condition.value
        entry["wind_cardinal_direction"] = (
            hour.wind_cardinal_direction.value
            if hour.wind_cardinal_direction is not None
            else None
        )
        entry["datetime"] = _format_utc(hour.datetime)
        entry["datetime_local"] = _format_local(hour.datetime, tz)
        hourly_items.append(entry)

    all_three_hour = weather.graph.three_hour_forecasts
    upcoming_three_hour = [
        slot
        for slot in all_three_hour
        if slot.datetime + datetime.timedelta(hours=3) > obs_utc
    ]
    selected_three_hour = upcoming_three_hour if upcoming_three_hour else all_three_hour

    three_hour_items: list[dict[str, Any]] = []
    for slot in selected_three_hour:
        entry = slot.to_dict()
        entry["condition"] = slot.condition.value
        entry["wind_cardinal_direction"] = (
            slot.wind_cardinal_direction.value
            if slot.wind_cardinal_direction is not None
            else None
        )
        entry["datetime"] = _format_utc(slot.datetime)
        entry["datetime_local"] = _format_local(slot.datetime, tz)
        three_hour_items.append(entry)

    resolved_postal = (
        location.postal_code
        if location is not None
        else (postal_code[:4] if postal_code else None)
    )

    return {
        "postal_code": resolved_postal,
        "location": location.to_dict() if location is not None else None,
        "current_weather": current_dict,
        "warnings_overview": overview,
        "warnings": warnings,
        "forecast": forecast_days,
        "hourly_forecasts": hourly_items,
        "three_hour_forecasts": three_hour_items,
        "sunrise": [
            iso
            for dt in weather.graph.sunrise
            if (iso := _format_local(dt, tz)) is not None
        ],
        "sunset": [
            iso
            for dt in weather.graph.sunset
            if (iso := _format_local(dt, tz)) is not None
        ],
    }


def serialize_warnings(
    weather: Weather,
    *,
    location: Location | None,
    tz: ZoneInfo,
    postal_code: str | None = None,
) -> dict[str, Any]:
    """Serialize active weather warnings into a JSON-compatible dictionary."""
    overview, warnings = _serialize_warnings(weather, tz)
    resolved_postal = (
        location.postal_code
        if location is not None
        else (postal_code[:4] if postal_code else None)
    )
    return {
        "postal_code": resolved_postal,
        "location": location.to_dict() if location is not None else None,
        "count": len(warnings),
        "warnings_overview": overview,
        "warnings": warnings,
    }


def serialize_station(
    info: StationInformation,
    *,
    station: Station | None,
    tz: ZoneInfo,
) -> dict[str, Any]:
    """Serialize a StationInformation snapshot with optional metadata."""
    data: dict[str, Any] = dict(info.to_dict())
    data["time"] = _format_utc(info.time)
    data["time_local"] = _format_local(info.time, tz)
    data["wind_cardinal_direction"] = (
        info.wind_cardinal_direction.value
        if info.wind_cardinal_direction is not None
        else None
    )
    data["station"] = station.to_dict() if station is not None else None
    return data


def serialize_stations(
    stations: Sequence[Station],
    *,
    distances_km: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Serialize a list of ground stations."""
    items: list[dict[str, Any]] = []
    for station in stations:
        entry = station.to_dict()
        if distances_km is not None and station.code in distances_km:
            entry["distance_km"] = round(distances_km[station.code], 2)
        items.append(entry)
    return {"count": len(items), "stations": items}


def serialize_pollen(
    data: PollenData,
    *,
    station: PollenStation | None,
    tz: ZoneInfo,
) -> dict[str, Any]:
    """Serialize hourly pollen measurements for a station."""
    measurements: list[dict[str, Any]] = []
    for item in data.measurements:
        measurements.append(
            {
                "station_code": item.station_code,
                "timestamp": _format_utc(item.timestamp),
                "timestamp_local": _format_local(item.timestamp, tz),
                "values": {
                    allergen.value: val for allergen, val in item.as_dict().items()
                },
            }
        )

    latest_item = data.latest
    latest: dict[str, Any] | None = None
    if latest_item is not None:
        latest = {
            "station_code": latest_item.station_code,
            "timestamp": _format_utc(latest_item.timestamp),
            "timestamp_local": _format_local(latest_item.timestamp, tz),
            "values": {
                allergen.value: val for allergen, val in latest_item.as_dict().items()
            },
        }

    return {
        "station_code": data.station_code,
        "station": station.to_dict() if station is not None else None,
        "latest": latest,
        "measurements": measurements,
    }


def serialize_pollen_stations(
    stations: Sequence[PollenStation],
    *,
    distances_km: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Serialize a list of pollen monitoring stations."""
    items: list[dict[str, Any]] = []
    for station in stations:
        entry = station.to_dict()
        if distances_km is not None and station.code in distances_km:
            entry["distance_km"] = round(distances_km[station.code], 2)
        items.append(entry)
    return {"count": len(items), "stations": items}


def serialize_locations(locations: Sequence[Location]) -> dict[str, Any]:
    """Serialize Swisstopo location lookup results."""
    items = [loc.to_dict() for loc in locations]
    return {"count": len(items), "locations": items}


def serialize_webcams(
    previews: Sequence[WebcamPreview],
    *,
    saved_path: str | None = None,
    distances_km: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Serialize webcam preview metadata without embedding base64 payloads."""
    items: list[dict[str, Any]] = []
    for preview in previews:
        entry: dict[str, Any] = {
            "station_id": preview.station_id,
            "station_name": preview.station_name,
            "lat": preview.lat,
            "lon": preview.lon,
            "preview_size_bytes": len(preview.preview_image_bytes),
        }
        if distances_km is not None and preview.station_id in distances_km:
            entry["distance_km"] = round(distances_km[preview.station_id], 2)
        items.append(entry)
    return {
        "count": len(items),
        "saved_path": saved_path,
        "webcams": items,
    }


def format_json_success(
    command: str,
    data: dict[str, Any],
    *,
    source: str | None = None,
) -> str:
    """Wrap command output in the JSON v1 success envelope."""
    resolved_source = (
        source
        if source is not None
        else ("swisstopo (geo.admin.ch)" if command == "location" else "MeteoSwiss")
    )
    payload = {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "source": resolved_source,
        "data": data,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def format_json_error(
    error_type: str,
    message: str,
    *,
    status: int | None = None,
    retry_after: float | None = None,
) -> str:
    """Format an error in the JSON v1 error envelope."""
    error: dict[str, Any] = {"type": error_type, "message": message}
    if status is not None:
        error["status"] = status
    if retry_after is not None:
        error["retry_after"] = retry_after
    payload = {
        "ok": False,
        "schema_version": SCHEMA_VERSION,
        "error": error,
    }
    return json.dumps(payload, ensure_ascii=False)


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


def _location_heading(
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


def _render_warnings_md(warnings: Sequence[Mapping[str, Any]], tz: ZoneInfo) -> str:
    if not warnings:
        return "No active warnings."
    lines: list[str] = []
    for warning in warnings:
        warn_type = (
            str(warning.get("warn_type_name") or warning.get("warn_type") or "warning")
            .replace("_", " ")
            .title()
        )
        level = warning.get("warn_level", "?")
        start = _fmt_iso(
            warning.get("valid_from_local") or warning.get("valid_from"), tz
        )
        end = _fmt_iso(warning.get("valid_to_local") or warning.get("valid_to"), tz)
        outlook = " (outlook)" if warning.get("outlook") else ""
        lines.append(f"- **Level {level} — {warn_type}**{outlook} ({start} → {end})")
        text = warning.get("text")
        if text:
            lines.append(f"  {text}")
        links = warning.get("links") or []
        if links and not text:
            rendered_links: list[str] = []
            for lk in links:
                if not isinstance(lk, Mapping):
                    continue
                href = _preferred_link_url(lk)
                if href:
                    rendered_links.append(f"[{lk.get('text', 'link')}]({href})")
            if rendered_links:
                lines.append(f"  Links: {', '.join(rendered_links)}")
    return "\n".join(lines)


def _render_weather_md(data: Mapping[str, Any], tz: ZoneInfo) -> str:
    loc = _location_heading(data.get("location"), postal_code=data.get("postal_code"))
    cw = data.get("current_weather") or {}
    lines = [f"# Weather — {loc}", ""]
    temp = _fmt_num(cw.get("temperature"), " °C")
    cond = str(cw.get("condition") or "unknown")
    obs_time = _fmt_iso(cw.get("time_local") or cw.get("time"), tz)
    lines.append(f"- **Current:** {temp}, `{cond}` ({obs_time} {tz.key})")

    forecast = data.get("forecast") or []
    if forecast:
        today = forecast[0]
        low = _fmt_num(today.get("temperature_min"), " °C")
        high = _fmt_num(today.get("temperature_max"), " °C")
        lines.append(f"- **Today:** {low} to {high}")

    sunrises = data.get("sunrise") or []
    sunsets = data.get("sunset") or []
    if sunrises or sunsets:
        sr = _fmt_iso(sunrises[0], tz, "%H:%M") if sunrises else "—"
        ss = _fmt_iso(sunsets[0], tz, "%H:%M") if sunsets else "—"
        lines.append(f"- **Sun:** Sunrise {sr}, Sunset {ss}")

    warnings = data.get("warnings") or []
    if warnings:
        lines.extend(["", "## Warnings", _render_warnings_md(warnings, tz)])

    hourly = data.get("hourly_forecasts") or []
    if hourly:
        lines.extend(
            [
                "",
                "## Hourly Forecast",
                "| Time | Temp | Precip | Prob | Wind | Condition |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for hour in hourly:
            t_str = _fmt_iso(hour.get("datetime_local") or hour.get("datetime"), tz)
            t_val = _fmt_num(hour.get("temperature"), " °C")
            p_val = _fmt_num(hour.get("precipitation"), " mm")
            prob = _fmt_num(hour.get("precipitation_probability"), "%", digits=0)
            ws = hour.get("wind_speed")
            wd = hour.get("wind_cardinal_direction")
            wind = f"{_fmt_num(ws, ' km/h', digits=0)} {wd or ''}".strip()
            hcond = str(hour.get("condition") or "unknown")
            lines.append(
                f"| {t_str} | {t_val} | {p_val} | {prob} | {wind} | `{hcond}` |"
            )

    if forecast:
        lines.extend(
            [
                "",
                "## Daily Forecast",
                "| Date | Low | High | Precip | Condition |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for day in forecast:
            date_s = str(day.get("day_date") or "—")
            low_s = _fmt_num(day.get("temperature_min"), " °C")
            high_s = _fmt_num(day.get("temperature_max"), " °C")
            prec_s = _fmt_num(day.get("precipitation"), " mm")
            dcond = str(day.get("condition") or "unknown")
            lines.append(f"| {date_s} | {low_s} | {high_s} | {prec_s} | `{dcond}` |")

    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def _render_station_md(data: Mapping[str, Any], tz: ZoneInfo) -> str:
    station = data.get("station")
    station_id = str(data.get("station_id") or "")
    title = (
        f"{station.get('name')} ({station_id})"
        if isinstance(station, Mapping) and station.get("name")
        else station_id
    )
    obs_time = _fmt_iso(data.get("time_local") or data.get("time"), tz)
    lines = [f"# Station — {title}", "", f"Observed: {obs_time} {tz.key}", ""]
    lines.append("| Metric | Value |")
    lines.append("| --- | --- |")

    wd = data.get("wind_cardinal_direction")
    wind_val = _fmt_num(data.get("wind_speed"), " km/h")
    if wd:
        wind_val = f"{wind_val} ({wd})"

    rows: tuple[tuple[str, str], ...] = (
        ("Temperature", _fmt_num(data.get("temperature"), " °C")),
        ("Humidity", _fmt_num(data.get("humidity"), "%", digits=0)),
        ("Dew Point", _fmt_num(data.get("dew_point"), " °C")),
        ("Precipitation", _fmt_num(data.get("precipitation"), " mm")),
        ("Wind", wind_val),
        ("Wind Gust", _fmt_num(data.get("wind_gust"), " km/h")),
        ("Pressure (QFE)", _fmt_num(data.get("pressure_station"), " hPa")),
        ("Pressure (QFF)", _fmt_num(data.get("pressure_sea"), " hPa")),
        ("Pressure (QNH)", _fmt_num(data.get("pressure_standard"), " hPa")),
        ("Sunshine", _fmt_num(data.get("sunshine"), " min", digits=0)),
        ("Global Radiation", _fmt_num(data.get("global_radiation"), " W/m²", digits=0)),
        ("Snow (new)", _fmt_num(data.get("snow_new"), " cm", digits=0)),
        ("Snow (total)", _fmt_num(data.get("snow_total"), " cm", digits=0)),
    )
    for label, value in rows:
        if value != "—":
            lines.append(f"| {label} | {value} |")

    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def _render_stations_md(data: Mapping[str, Any]) -> str:
    stations = data.get("stations") or []
    lines = [f"# Stations ({data.get('count', len(stations))})", ""]
    if not stations:
        lines.append("No stations matched.")
    else:
        has_dist = any("distance_km" in s for s in stations if isinstance(s, Mapping))
        header = "| Code | Name | Canton | Elevation | Type |"
        sep = "| --- | --- | --- | --- | --- |"
        if has_dist:
            header += " Distance |"
            sep += " --- |"
        lines.extend([header, sep])
        for st in stations:
            row = (
                f"| `{st.get('code', '')}` | {st.get('name', '')} "
                f"| {st.get('canton', '')} | {_fmt_num(st.get('station_height'), ' m', digits=0)} "
                f"| {st.get('station_type', '')} |"
            )
            if has_dist:
                row += f" {_fmt_num(st.get('distance_km'), ' km', digits=2)} |"
            lines.append(row)
    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def _render_pollen_md(data: Mapping[str, Any], tz: ZoneInfo) -> str:
    station = data.get("station")
    code = str(data.get("station_code") or "")
    title = (
        f"{station.get('name')} ({code})"
        if isinstance(station, Mapping) and station.get("name")
        else code
    )
    lines = [f"# Pollen — {title}", ""]
    latest = data.get("latest")
    if not isinstance(latest, Mapping):
        lines.append("No pollen measurements available.")
    else:
        ts = _fmt_iso(latest.get("timestamp_local") or latest.get("timestamp"), tz)
        lines.extend(
            [
                f"Latest: {ts} {tz.key}",
                "",
                "| Allergen | Concentration (No/m³) |",
                "| --- | --- |",
            ]
        )
        values = latest.get("values") or {}
        for allergen, val in values.items():
            lines.append(f"| {str(allergen).title()} | {_fmt_num(val, '', digits=1)} |")
    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def _render_pollen_stations_md(data: Mapping[str, Any]) -> str:
    stations = data.get("stations") or []
    lines = [f"# Pollen Stations ({data.get('count', len(stations))})", ""]
    if not stations:
        lines.append("No pollen stations available.")
    else:
        lines.extend(
            [
                "| Code | Name | Canton | Elevation |",
                "| --- | --- | --- | --- |",
            ]
        )
        for st in stations:
            lines.append(
                f"| `{st.get('code', '')}` | {st.get('name', '')} "
                f"| {st.get('canton', '')} | {_fmt_num(st.get('station_height'), ' m', digits=0)} |"
            )
    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def _render_locations_md(data: Mapping[str, Any]) -> str:
    locations = data.get("locations") or []
    lines = [f"# Locations ({data.get('count', len(locations))})", ""]
    if not locations:
        lines.append("No locations found.")
    else:
        lines.extend(
            [
                "| PLZ | Name | Canton | Lat | Lon |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for loc in locations:
            lines.append(
                f"| `{loc.get('postal_code', '')}` | {loc.get('name', '')} "
                f"| {loc.get('canton') or '—'} "
                f"| {_fmt_num(loc.get('latitude'), '', digits=5)} "
                f"| {_fmt_num(loc.get('longitude'), '', digits=5)} |"
            )
    lines.extend(["", "*Source: swisstopo (geo.admin.ch)*"])
    return "\n".join(lines)


def _render_webcams_md(data: Mapping[str, Any]) -> str:
    webcams = data.get("webcams") or []
    lines = [f"# Webcams ({data.get('count', len(webcams))})", ""]
    saved_path = data.get("saved_path")
    if saved_path:
        lines.append(f"Saved preview to: `{saved_path}`\n")
    if not webcams:
        lines.append("No webcam previews found.")
    else:
        has_dist = any("distance_km" in c for c in webcams if isinstance(c, Mapping))
        header = "| Station | Name | Lat | Lon | Size |"
        sep = "| --- | --- | --- | --- | --- |"
        if has_dist:
            header += " Distance |"
            sep += " --- |"
        lines.extend([header, sep])
        for cam in webcams:
            row = (
                f"| `{cam.get('station_id', '')}` | {cam.get('station_name', '')} "
                f"| {_fmt_num(cam.get('lat'), '', digits=4)} "
                f"| {_fmt_num(cam.get('lon'), '', digits=4)} "
                f"| {_fmt_num(cam.get('preview_size_bytes'), ' B', digits=0)} |"
            )
            if has_dist:
                row += f" {_fmt_num(cam.get('distance_km'), ' km', digits=2)} |"
            lines.append(row)
    lines.extend(["", "*Source: MeteoSwiss*"])
    return "\n".join(lines)


def render_markdown(command: str, data: dict[str, Any], *, tz: ZoneInfo) -> str:
    """Render serialized command data as concise Markdown."""
    if command == "weather":
        return _render_weather_md(data, tz)
    if command == "warnings":
        loc = _location_heading(
            data.get("location"), postal_code=data.get("postal_code")
        )
        warnings = data.get("warnings") or []
        return (
            f"# Warnings — {loc}\n\n"
            f"{_render_warnings_md(warnings, tz)}\n\n"
            "*Source: MeteoSwiss*"
        )
    if command == "station":
        return _render_station_md(data, tz)
    if command == "stations":
        return _render_stations_md(data)
    if command == "pollen":
        return _render_pollen_md(data, tz)
    if command == "pollen_stations":
        return _render_pollen_stations_md(data)
    if command == "location":
        return _render_locations_md(data)
    if command == "webcams":
        return _render_webcams_md(data)
    return json.dumps(data, ensure_ascii=False, indent=2)
