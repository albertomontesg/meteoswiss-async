"""Tests for the stdlib Jackson XML fallback parser."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from meteoswiss_async import Weather
from meteoswiss_async._xml import parse_jackson_xml

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_plz_detail_xml_matches_json_fixture() -> None:
    """plz_detail.xml deserializes identically to plz_detail.json via Weather."""
    xml_text = (FIXTURES_DIR / "plz_detail.xml").read_text(encoding="utf-8")
    json_data: Any = json.loads(
        (FIXTURES_DIR / "plz_detail.json").read_text(encoding="utf-8")
    )
    assert isinstance(json_data, dict)

    assert Weather.from_dict(parse_jackson_xml(xml_text)) == Weather.from_dict(
        json_data
    )


def test_list_normalization_zero_one_many_and_unwrapped() -> None:
    """Known list fields normalize to lists for 0, 1, N, and unwrapped elements."""
    xml_text = """
    <root>
      <warningsOverview/>
      <forecast>
        <forecast><dayDate>2026-12-29</dayDate></forecast>
      </forecast>
      <warnings>
        <warnings><warnType>2</warnType></warnings>
        <warnings><warnType>8</warnType></warnings>
      </warnings>
      <links><text>Single unwrapped</text><url>https://example.com</url></links>
      <temperatureMean1h>1.5</temperatureMean1h>
      <temperatureMin1h>1.0</temperatureMin1h>
      <temperatureMin1h>2.0</temperatureMin1h>
      <stations><stations><stationId>BIV</stationId></stations></stations>
    </root>
    """
    parsed = parse_jackson_xml(xml_text)
    assert parsed["warningsOverview"] == []
    assert parsed["forecast"] == [{"dayDate": "2026-12-29"}]
    assert parsed["warnings"] == [{"warnType": "2"}, {"warnType": "8"}]
    assert parsed["links"] == [
        {"text": "Single unwrapped", "url": "https://example.com"}
    ]
    assert parsed["temperatureMean1h"] == ["1.5"]
    assert parsed["temperatureMin1h"] == ["1.0", "2.0"]
    assert parsed["stations"] == [{"stationId": "BIV"}]


def test_namespaces_booleans_and_empty_leaf_elements() -> None:
    """Namespaces are stripped, booleans converted, and empty tags become None."""
    xml_text = """<?xml version="1.0" encoding="UTF-8"?>
    <ns:Weather xmlns:ns="https://example.com/meteoswiss">
      <ns:flagTrue> true </ns:flagTrue>
      <ns:flagFalse>FALSE</ns:flagFalse>
      <ns:emptySelfClosing/>
      <ns:emptyWhitespace>   </ns:emptyWhitespace>
      <ns:text>  Hello &amp; world  </ns:text>
    </ns:Weather>
    """
    assert parse_jackson_xml(xml_text) == {
        "flagTrue": True,
        "flagFalse": False,
        "emptySelfClosing": None,
        "emptyWhitespace": None,
        "text": "Hello & world",
    }


@pytest.mark.parametrize(
    ("xml_text", "match"),
    [
        ('<!DOCTYPE foo [<!ENTITY x "y">]><root/>', "DOCTYPE or ENTITY"),
        ("<!doctype html><html></html>", "DOCTYPE or ENTITY"),
        ('<!ENTITY a "b"><root/>', "DOCTYPE or ENTITY"),
        ("<root><unclosed></root>", "Malformed XML"),
        ("", "Malformed XML"),
        ("<forecast><forecast>a</forecast></forecast>", "object"),
        ("<root/>", "object"),
    ],
)
def test_parse_jackson_xml_rejects_unsafe_or_invalid_payloads(
    xml_text: str, match: str
) -> None:
    """Unsafe DTD/entity, malformed, and non-object XML payloads raise ValueError."""
    with pytest.raises(ValueError, match=match):
        parse_jackson_xml(xml_text)
