# meteoswiss-async

Asynchronous Python client for the public [MeteoSwiss](https://www.meteoswiss.admin.ch/) App API and Open Government Data (OGD) endpoints.

## Features

- **Weather, forecasts, and warnings (App API)**: current observations, daily forecasts, hourly and 3-hour forecast views, and weather or avalanche warnings by Swiss postal code (`plzDetail` and batched `vorortdetail`).
- **Automatic weather stations**: station metadata catalog (OGD CSV) and latest measurements (`stationOverview`, `currentweather`).
- **Webcams**: webcam overview metadata with base64-decoded JPEG preview bytes.
- **Pollen observations (OGD)**: pollen station catalog and latest hourly pollen counts (`alder`, `birch`, `hazel`, `beech`, `ash`, `oak`, `grasses`).
- **Localization**: supports `de`, `fr`, `it`, and `en` via `Language`.
- **Helpers**: postal-code normalization (`normalize_postal_code`), great-circle distance (`haversine_distance_km`), and nearest-station lookup (`find_nearest_station`, `find_nearest_pollen_station`).
- **Home Assistant Platinum readiness**: 100% async on `aiohttp`, injectable `aiohttp.ClientSession` (shared sessions are never closed by the client), strict `mypy` typing with PEP 561 `py.typed`, frozen dataclasses via `mashumaro`, and typed exceptions.

## Installation

Requires Python 3.11 or newer.

```bash
pip install meteoswiss-async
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

Pass Home Assistant's shared `aiohttp.ClientSession` to `MeteoSwissClient`. When a session is injected, the client never closes it—even if `close()` is called or `async with client:` exits—so Home Assistant remains in full control of the shared session lifecycle:

```python
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from meteoswiss_async import MeteoSwissClient

session = async_get_clientsession(hass)
client = MeteoSwissClient(session=session)

weather = await client.get_weather(postal_code="8001")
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

## Error Handling

All client exceptions inherit from `MeteoSwissError`:

| Exception | Description |
| --- | --- |
| `MeteoSwissError` | Base exception for all errors raised by this package. |
| `MeteoSwissConnectionError` | Network or transport-level failure communicating with MeteoSwiss. |
| `MeteoSwissTimeoutError` | Subclass of `MeteoSwissConnectionError` raised on request timeouts. |
| `MeteoSwissApiError` | Unexpected HTTP error response (exposes `.status`). |
| `MeteoSwissNotFoundError` | Subclass of `MeteoSwissApiError` raised on HTTP 404 responses. |
| `MeteoSwissInvalidResponseError` | Malformed JSON/CSV payload or unexpected response schema. |

```python
from meteoswiss_async import (
    MeteoSwissApiError,
    MeteoSwissClient,
    MeteoSwissConnectionError,
    MeteoSwissError,
    MeteoSwissInvalidResponseError,
    MeteoSwissNotFoundError,
    MeteoSwissTimeoutError,
)


async def fetch_weather(client: MeteoSwissClient, postal_code: str) -> None:
    try:
        weather = await client.get_weather(postal_code=postal_code)
    except MeteoSwissTimeoutError:
        print("Request timed out.")
    except MeteoSwissConnectionError:
        print("Network error while contacting MeteoSwiss.")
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
- Weather forecasts, station observations, warnings, and webcam previews are retrieved from the public, unauthenticated MeteoSwiss App API (`app-prod-ws.meteoswiss-app.ch` and its static S3 overview endpoint). These endpoints are not officially documented as stable public APIs and may change without notice.
