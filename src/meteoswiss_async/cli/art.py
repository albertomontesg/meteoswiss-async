"""Pure-stdlib weather ASCII art, sparklines, and text bar gauges for the CLI."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..model import Condition

__all__ = [
    "CONDITION_ART",
    "bar_gauge",
    "get_weather_art",
    "strip_markup",
    "temp_sparkline",
    "wind_arrow",
]

_MARKUP_RE = re.compile(
    r"\[/(?:[a-zA-Z0-9_ ]*)\]|\[(?:#[0-9a-fA-F]{3,6}|[a-zA-Z][a-zA-Z0-9_ ]*)\]"
)
_SPARK_BLOCKS = "▁▂▃▄▅▆▇█"

_WIND_ARROWS: dict[str, str] = {
    "N": "↓",
    "NNE": "↓",
    "NE": "↙",
    "ENE": "←",
    "E": "←",
    "ESE": "←",
    "SE": "↖",
    "SSE": "↑",
    "S": "↑",
    "SSW": "↑",
    "SW": "↗",
    "WSW": "→",
    "W": "→",
    "WNW": "→",
    "NW": "↘",
    "NNW": "↓",
}

CONDITION_ART: dict[Condition, tuple[str, str, str, str, str]] = {
    Condition.SUNNY: (
        "    [yellow]\\   /[/]    ",
        "     [yellow].-.[/]" + "     ",
        " [yellow]―  (   )  ―[/] ",
        "     [yellow]`-'[/]" + "     ",
        "    [yellow]/   \\ [/]   ",
    ),
    Condition.CLEAR_NIGHT: (
        "      [bright_white].[/]      ",
        "  [cyan]__[/]    [bright_white]+[/]    ",
        " [cyan]/  )[/]  [bright_white].[/]     ",
        " [cyan]\\__\\ [/]       ",
        "    [bright_white]*[/]   [bright_white].[/]    ",
    ),
    Condition.PARTLY_CLOUDY: (
        "   [yellow]\\  /[/]      ",
        " [yellow]― (  )[/]      ",
        "   [bright_white].-(    ).[/] ",
        "  [bright_white](___.__)__)[/]",
        "             ",
    ),
    Condition.CLOUDY: (
        "             ",
        "     [white].--.[/]" + "    ",
        "  [white].-(    ).[/]  ",
        " [white](___.__)__)[/] ",
        "             ",
    ),
    Condition.FOG: (
        "             ",
        " [dim white]~ ~ ~ ~ ~ ~[/] ",
        "  [white]~ ~ ~ ~ ~[/]  ",
        " [dim white]~ ~ ~ ~ ~ ~[/] ",
        "             ",
    ),
    Condition.RAINY: (
        "     [white].--.[/]" + "    ",
        "  [white].-(    ).[/]  ",
        " [white](___.__)__)[/] ",
        "  [cyan]/  /  /[/]    ",
        " [cyan]/  /  /[/]     ",
    ),
    Condition.POURING: (
        "     [bright_black].--.[/]" + "    ",
        "  [bright_black].-(    ).[/]  ",
        " [bright_black](___.__)__)[/] ",
        " [blue]/// /// ///[/] ",
        " [blue]/// /// ///[/] ",
    ),
    Condition.SNOWY: (
        "     [white].--.[/]" + "    ",
        "  [white].-(    ).[/]  ",
        " [white](___.__)__)[/] ",
        "  [bright_white]*  *  *[/]    ",
        " [bright_white]*  *  *[/]     ",
    ),
    Condition.SNOWY_RAINY: (
        "     [white].--.[/]" + "    ",
        "  [white].-(    ).[/]  ",
        " [white](___.__)__)[/] ",
        "  [cyan]/[/]  [bright_white]*[/]  [cyan]/[/]    ",
        " [bright_white]*[/]  [cyan]/[/]  [bright_white]*[/]     ",
    ),
    Condition.LIGHTNING: (
        "     [bright_black].--.[/]" + "    ",
        "  [bright_black].-(    ).[/]  ",
        " [bright_black](___.__)__)[/] ",
        "     [bold yellow]/_[/]      ",
        "     [bold yellow]/[/]       ",
    ),
    Condition.LIGHTNING_RAINY: (
        "     [bright_black].--.[/]" + "    ",
        "  [bright_black].-(    ).[/]  ",
        " [bright_black](___.__)__)[/] ",
        "  [cyan]/[/] [bold yellow]/_[/]  [cyan]/[/]    ",
        " [cyan]/[/]  [bold yellow]/[/]  [cyan]/[/]     ",
    ),
    Condition.HAIL: (
        "     [bright_black].--.[/]" + "    ",
        "  [bright_black].-(    ).[/]  ",
        " [bright_black](___.__)__)[/] ",
        "  [bright_cyan]o  o  o[/]    ",
        " [bright_cyan]o  o  o[/]     ",
    ),
    Condition.WINDY: (
        "             ",
        " [cyan]~~~~~~~>[/]    ",
        "   [bright_cyan]~~~~~~~~>[/] ",
        " [cyan]~~~~~>[/]      ",
        "             ",
    ),
    Condition.WINDY_VARIANT: (
        "     [white].--.[/]" + "    ",
        "  [white].-(    ).[/]  ",
        " [white](___.__)__)[/] ",
        " [cyan]~~~~~~~>[/]    ",
        "   [bright_cyan]~~~~~>[/]    ",
    ),
    Condition.EXCEPTIONAL: (
        "    [bold red].-^-.[/]" + "    ",
        "   [bold red]/  !  \\ [/]  ",
        "  [bold red]/   !   \\ [/] ",
        " [bold red]/    .    \\ [/]",
        " [bold red]`---------'[/] ",
    ),
    Condition.UNKNOWN: (
        "    [dim white].---.[/]" + "    ",
        "   [dim white]/  ?  \\ [/]  ",
        "  [dim white](   ?   )[/]  ",
        "   [dim white]\\     /[/]   ",
        "    [dim white]`---'[/]    ",
    ),
}


def get_weather_art(condition: Condition) -> tuple[str, ...]:
    """Return 5-line Rich-markup ASCII art for a weather condition."""
    return CONDITION_ART.get(condition, CONDITION_ART[Condition.UNKNOWN])


def strip_markup(text: str) -> str:
    """Remove Rich markup tags from text."""
    return _MARKUP_RE.sub("", text)


def temp_sparkline(values: Sequence[float]) -> str:
    """Render a compact Unicode sparkline for a numeric series."""
    if not values:
        return ""
    low = min(values)
    high = max(values)
    if high == low:
        return _SPARK_BLOCKS[3] * len(values)
    span = high - low
    last_idx = len(_SPARK_BLOCKS) - 1
    chars: list[str] = []
    for val in values:
        idx = round(((val - low) / span) * last_idx)
        idx = max(0, min(last_idx, idx))
        chars.append(_SPARK_BLOCKS[idx])
    return "".join(chars)


def bar_gauge(value: float, maximum: float, width: int = 12) -> str:
    """Render a fixed-width horizontal Unicode bar gauge."""
    if width <= 0:
        return ""
    if maximum <= 0 or value <= 0:
        return "░" * width
    ratio = max(0.0, min(1.0, value / maximum))
    filled = round(ratio * width)
    return ("█" * filled) + ("░" * (width - filled))


def wind_arrow(cardinal: str | None) -> str:
    """Return a directional arrow indicating where wind blows toward."""
    if not cardinal:
        return ""
    return _WIND_ARROWS.get(cardinal.upper(), "")
