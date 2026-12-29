"""Example script exercising the MeteoSwiss async client."""

from __future__ import annotations

import asyncio

from rich.console import Console

from meteoswiss_async import (
    MeteoSwissClient,
    StationType,
    find_nearest_station,
)


async def main() -> None:
    """Fetch sample data from all MeteoSwiss client endpoints."""
    term = Console()

    async with MeteoSwissClient() as client:
        locations = await client.search_locations(query="Zurich")
        term.print("[bold]Location search (Zurich):[/bold]", locations)

        resolved = await client.resolve_postal_code(
            latitude=47.3769,
            longitude=8.5417,
        )
        term.print("[bold]Resolved PLZ (47.3769, 8.5417):[/bold]", resolved)

        weather = await client.get_weather(postal_code="8152")
        term.print("[bold]Weather (8152):[/bold]", weather.current_weather)
        term.print("[bold]Hourly forecast (first 3):[/bold]")
        term.print(weather.graph.hourly_forecasts[:3])

        stations = await client.get_stations()
        nearest = find_nearest_station(
            stations,
            latitude=47.436,
            longitude=8.556,
            station_type=StationType.WEATHER_STATION,
        )
        term.print(f"[bold]Total stations:[/bold] {len(stations)}")
        term.print("[bold]Nearest weather station:[/bold]", nearest)

        station_info = await client.get_station_information(station_code="KLO")
        term.print("[bold]Station info (KLO):[/bold]", station_info)

        batched_info = await client.get_stations_information(
            station_codes=["KLO", "SMA"]
        )
        term.print("[bold]Batched stations (KLO, SMA):[/bold]", batched_info)

        current_weather = await client.get_current_weather(station_code="KLO")
        term.print("[bold]Current weather (KLO):[/bold]", current_weather)

        overview = await client.get_full_overview(
            postal_codes=["8152", "8053"],
            station_codes=["KLO", "SMA"],
        )
        term.print("[bold]Full overview keys:[/bold]", list(overview.forecast.keys()))

        webcams = await client.get_webcam_previews()
        term.print("[bold]Webcams (first 2):[/bold]", webcams.stations[:2])

        pollen_stations = await client.get_pollen_stations()
        term.print(f"[bold]Total pollen stations:[/bold] {len(pollen_stations)}")

        pollen = await client.get_pollen_data(station_code="PBE")
        term.print("[bold]Latest pollen (PBE):[/bold]", pollen.latest)


if __name__ == "__main__":
    asyncio.run(main())
