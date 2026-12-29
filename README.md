# meteoswiss-async

Asynchronous Python client, CLI, and agent skill for the public [MeteoSwiss](https://www.meteoswiss.admin.ch/) App API, Open Government Data (OGD) endpoints, and Swisstopo location services.

## Features

- **Weather, forecasts, and warnings (App API)**: current observations, daily forecasts, hourly and 3-hour forecast views, and weather or avalanche warnings by Swiss postal code (`plzDetail` and batched `vorortdetail`), with automatic Jackson XML fallback when XML payloads are returned.
- **Swisstopo location lookup**: search Swiss cities, municipalities, and postal codes (`search_locations`) and reverse-geocode WGS84 coordinates to a Swiss PLZ (`resolve_postal_code`).
- **Automatic weather stations**: station metadata catalog (OGD CSV), single-station observations (`get_station_information`, `get_current_weather`), and batched multi-station queries (`get_stations_information`).
- **Webcams**: webcam overview metadata with base64-decoded JPEG preview bytes.
- **Pollen observations (OGD)**: pollen station catalog and latest hourly pollen counts (`alder`, `birch`, `hazel`, `beech`, `ash`, `oak`, `grasses`).
- **Localization**: supports `de`, `fr`, `it`, and `en` via `Language`.
- **Helpers**: postal-code normalization (`normalize_postal_code`), station-code normalization (`normalize_station_code`), great-circle distance (`haversine_distance_km`), and nearest-station lookup (`find_nearest_station`, `find_nearest_pollen_station`).
- **CLI & Agent Skill**: `meteoswiss` command-line tool featuring colorful Rich ASCII weather drawings, token-efficient Markdown summaries, structured JSON v1 envelopes (without requiring `rich`), and a bundled `agentskills.io` `SKILL.md`.
- **Home Assistant Platinum readiness**: 100% async on `aiohttp`, injectable `aiohttp.ClientSession` (shared sessions are never closed by the client), configurable `user_agent`, strict `mypy` typing with PEP 561 `py.typed`, frozen dataclasses via `mashumaro`, and typed exceptions including `MeteoSwissRateLimitError`.

## Installation

Requires Python 3.11 or newer.

Library only (zero `rich` dependency; JSON and Markdown CLI modes also work):

```bash
pip install meteoswiss-async
```

With optional Rich terminal UI support for the `meteoswiss` CLI:

```bash
pip install 'meteoswiss-async[cli]'
```

Run the CLI ephemerally without installing it:

```bash
uvx --from 'meteoswiss-async[cli]' meteoswiss weather Zurich
```

## Quickstart

Use `MeteoSwissClient` as an async context manager when using it standalone. It manages and closes its own `aiohttp.ClientSession`:

```python
import asyncio

from meteoswiss_async import MeteoSwissClient


async def main() -> None:
    async with MeteoSwissClient() as client:
        weather = await client.get_weather(postal_code="8152")
        print(weather.current_weather.temperature, weather.current_weather.condition)
        print(weather.forecast[0].day_date, weather.forecast[0].temperature_max)

        station = await client.get_station_information(station_code="KLO")
        print(station.station_id, station.temperature, station.wind_cardinal_direction)


asyncio.run(main())
```

## Home Assistant Usage

Pass Home Assistant's shared `aiohttp.ClientSession` to `MeteoSwissClient` (and optionally a custom `user_agent`). When a session is injected, the client never closes it—even if `close()` is called or `async with client:` exits—so Home Assistant remains in full control of the shared session lifecycle:

```python
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from meteoswiss_async import MeteoSwissClient

session = async_get_clientsession(hass)
client = MeteoSwissClient(
    session=session,
    user_agent="HomeAssistant/meteoswiss",
)

weather = await client.get_weather(postal_code="8001")
```

## Location Lookup & Batched Stations

```python
import asyncio

from meteoswiss_async import MeteoSwissClient


async def main() -> None:
    async with MeteoSwissClient() as client:
        locations = await client.search_locations(query="Zurich", limit=3)
        for loc in locations:
            print(loc.postal_code, loc.plz, loc.name, loc.canton)

        resolved = await client.resolve_postal_code(
            latitude=47.3769,
            longitude=8.5417,
        )
        weather = await client.get_weather(postal_code=resolved.plz)
        print(resolved.name, weather.current_weather.temperature)

        # Fetch multiple stations in one request
        obs = await client.get_stations_information(station_codes=["KLO", "SMA"])
        for code, info in obs.items():
            temp = info.temperature if info is not None else None
            print(code, temp)


asyncio.run(main())
```

## Forecasts, Nearest Station, and Pollen

```python
import asyncio

from meteoswiss_async import (
    MeteoSwissClient,
    StationType,
    find_nearest_pollen_station,
    find_nearest_station,
)


async def main() -> None:
    async with MeteoSwissClient() as client:
        # Hourly and 3-hour forecasts
        weather = await client.get_weather(postal_code="8152")
        for hour in weather.graph.hourly_forecasts[:3]:
            print(hour.datetime.isoformat(), hour.temperature, hour.precipitation)
        for slot in weather.graph.three_hour_forecasts[:3]:
            print(
                slot.datetime.isoformat(),
                slot.condition,
                slot.precipitation_probability,
            )

        # Nearest automatic weather station
        stations = await client.get_stations()
        nearest = find_nearest_station(
            stations,
            latitude=47.436,
            longitude=8.556,
            station_type=StationType.WEATHER_STATION,
        )
        print(nearest.code, nearest.name)

        # Pollen stations and latest hourly counts
        pollen_stations = await client.get_pollen_stations()
        nearest_pollen = find_nearest_pollen_station(
            pollen_stations,
            latitude=46.948,
            longitude=7.447,
        )
        pollen = await client.get_pollen_data(station_code=nearest_pollen.code)
        if pollen.latest is not None:
            print(pollen.latest.timestamp.isoformat(), pollen.latest.as_dict())


asyncio.run(main())
```

## Command-Line Interface (`meteoswiss`)

Install with `pip install 'meteoswiss-async[cli]'` for Rich terminal dashboards with ASCII weather drawings, sparklines, and gauges. Piped output and `--format json` / `--format markdown` work even without `[cli]` installed.

```bash
meteoswiss weather Zurich
meteoswiss weather Zermatt --lang de
meteoswiss warnings 3920 --format markdown
meteoswiss station KLO
meteoswiss stations --canton ZH --limit 10
meteoswiss pollen PBE
meteoswiss location --lat 47.3769 --lon 8.5417
meteoswiss webcams --station BIV --save bivio.jpg
```

Global flags work before or after any subcommand:

- `--format json|markdown|rich|auto` (default `auto`: `rich` on a TTY with `[cli]`, `markdown` on a TTY without `rich`, `json` when piped)
- `--json` (shorthand for `--format json`)
- `--lang de|fr|it|en` (default `en`)
- `--tz <IANA>` (default `Europe/Zurich`)
- `--timeout <seconds>` (default `10.0`)
- `--version`

### CLI Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `2` | Usage or validation error, invalid `--tz`/`--timeout`, or missing `[cli]` extra |
| `3` | Resource not found (`MeteoSwissNotFoundError`) |
| `4` | Connection error, timeout, or rate limit (`MeteoSwissRateLimitError`) |
| `5` | Unexpected HTTP status or invalid response payload |

## Agent Skill

`meteoswiss-async` ships an [`agentskills.io`](https://agentskills.io/)-compatible skill at [`skills/meteoswiss/SKILL.md`](skills/meteoswiss/SKILL.md) (and bundled inside the wheel) so AI coding agents can invoke `meteoswiss ... --json` reliably:

```bash
# Install into .agents/skills/meteoswiss/SKILL.md (or pass --target DIR)
meteoswiss skill install

# Print the bundled SKILL.md to stdout
meteoswiss skill show

# Show the packaged path
meteoswiss skill path
```

## Error Handling

All client exceptions inherit from `MeteoSwissError`:

| Exception | Description |
| --- | --- |
| `MeteoSwissError` | Base exception for all errors raised by this package. |
| `MeteoSwissConnectionError` | Network or transport-level failure communicating with MeteoSwiss. |
| `MeteoSwissTimeoutError` | Subclass of `MeteoSwissConnectionError` raised on request timeouts. |
| `MeteoSwissApiError` | Unexpected HTTP error response (exposes `.status`). |
| `MeteoSwissRateLimitError` | Subclass of `MeteoSwissApiError` raised on HTTP 429 (exposes `.retry_after`). |
| `MeteoSwissNotFoundError` | Subclass of `MeteoSwissApiError` raised on HTTP 404 responses, as well as unknown pollen stations (HTTP 403) and empty `currentweather` station responses. |
| `MeteoSwissInvalidResponseError` | Malformed JSON, XML, or CSV payload or unexpected response schema. |

```python
from meteoswiss_async import (
    MeteoSwissApiError,
    MeteoSwissClient,
    MeteoSwissConnectionError,
    MeteoSwissError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissRateLimitError,
    MeteoSwissTimeoutError,
)


async def fetch_weather(client: MeteoSwissClient, postal_code: str) -> None:
    try:
        weather = await client.get_weather(postal_code=postal_code)
    except MeteoSwissTimeoutError:
        print("Request timed out.")
    except MeteoSwissConnectionError:
        print("Network error while contacting MeteoSwiss.")
    except MeteoSwissRateLimitError as err:
        print(f"Rate limited; retry after {err.retry_after}s.")
    except MeteoSwissNotFoundError:
        print(f"Postal code {postal_code} was not found.")
    except MeteoSwissApiError as err:
        print(f"Unexpected HTTP status: {err.status}")
    except MeteoSwissInvalidResponseError:
        print("Response could not be parsed.")
    except MeteoSwissError as err:
        print(f"Client error: {err}")
    else:
        print(weather.current_weather.temperature)
```

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy src tests
pytest
python -m build
```

## Data Attribution

- **Source: MeteoSwiss** — Automatic weather station metadata and hourly pollen datasets are fetched from MeteoSwiss Open Government Data on `data.geo.admin.ch`.
- **Source: swisstopo** — Swiss locality, postal code search, and coordinate reverse-geocoding use the Federal Office of Topography `api3.geo.admin.ch` REST API.
- Weather forecasts, station observations, warnings, and webcam previews are retrieved from the public, unauthenticated MeteoSwiss App API (`app-prod-ws.meteoswiss-app.ch` and its static S3 overview endpoint). These endpoints are not officially documented as stable public APIs and may change without notice.
