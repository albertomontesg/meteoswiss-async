"""Stdlib parser for Jackson-serialized XML responses from MeteoSwiss."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

__all__ = ["parse_jackson_xml"]

_LIST_FIELDS: frozenset[str] = frozenset(
    {
        "forecast",
        "warnings",
        "warningsOverview",
        "links",
        "stations",
        "precipitation10m",
        "precipitationMin10m",
        "precipitationMax10m",
        "temperatureMin1h",
        "temperatureMax1h",
        "temperatureMean1h",
        "precipitation1h",
        "precipitationMean1h",
        "precipitationMin1h",
        "precipitationMax1h",
        "weatherIcon3h",
        "weatherIcon3hV2",
        "windDirection3h",
        "windSpeed3h",
        "sunrise",
        "sunset",
        "gustSpeed1h",
        "windSpeed1h",
        "precipitationProbability3h",
        "sunshine1h",
    }
)


def _strip_ns(tag: str) -> str:
    """Strip an XML namespace URI prefix from an ElementTree tag."""
    if tag.startswith("{") and "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _convert_leaf(text: str | None) -> str | bool | None:
    """Convert an XML leaf element's text into a bool, None, or stripped string."""
    if text is None:
        return None
    stripped = text.strip()
    if not stripped:
        return None
    lowered = stripped.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return stripped


def _convert_element(element: ET.Element) -> Any:
    """Recursively convert a Jackson XML element into Python dicts/lists/scalars."""
    children = list(element)
    if not children:
        return _convert_leaf(element.text)

    tag = _strip_ns(element.tag)
    child_tags = [_strip_ns(child.tag) for child in children]
    if all(child_tag == tag for child_tag in child_tags):
        return [_convert_element(child) for child in children]

    grouped: dict[str, list[Any]] = {}
    for child, child_tag in zip(children, child_tags, strict=True):
        grouped.setdefault(child_tag, []).append(_convert_element(child))

    result: dict[str, Any] = {}
    for child_tag, values in grouped.items():
        if len(values) == 1:
            value = values[0]
            if child_tag in _LIST_FIELDS:
                if value is None:
                    result[child_tag] = []
                elif isinstance(value, list):
                    result[child_tag] = value
                else:
                    result[child_tag] = [value]
            else:
                result[child_tag] = value
        else:
            result[child_tag] = values
    return result


def parse_jackson_xml(xml_text: str) -> dict[str, Any]:
    """Parse a Jackson XML object payload into a dictionary.

    Rejects DTD/entity declarations to guard against XML expansion attacks,
    collapses Jackson repeated wrapper-child list elements, and normalizes
    known list fields to ``list`` even when 0 or 1 element is present.
    """
    lowered = xml_text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ValueError("Refusing to parse XML containing DOCTYPE or ENTITY")

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as err:
        raise ValueError(f"Malformed XML payload: {err}") from err

    parsed = _convert_element(root)
    if not isinstance(parsed, dict):
        raise ValueError(
            f"Expected XML root to represent an object, got {type(parsed).__name__}"
        )
    return parsed
