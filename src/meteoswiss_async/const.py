"""Constants for the MeteoSwiss async client."""

from __future__ import annotations

import enum

__all__ = [
    "DEFAULT_TIMEOUT",
    "METEOSWISS_API_URL",
    "MISSING_VALUE_SENTINEL",
    "POLLEN_HOURLY_NOW_URL_TEMPLATE",
    "POLLEN_STATIONS_CSV_URL",
    "STATIONS_CSV_URL",
    "WEBCAM_OVERVIEW_URL",
    "Language",
]


class Language(enum.StrEnum):
    """Supported MeteoSwiss API languages."""

    DE = "de"
    FR = "fr"
    IT = "it"
    EN = "en"


METEOSWISS_API_URL = "https://app-prod-ws.meteoswiss-app.ch/v1"
STATIONS_CSV_URL = "https://data.geo.admin.ch/ch.meteoschweiz.messnetz-automatisch/ch.meteoschweiz.messnetz-automatisch_en.csv"
WEBCAM_OVERVIEW_URL = "https://s3-eu-central-1.amazonaws.com/app-prod-static-fra.meteoswiss-app.ch/v1/webcam_overview.json"
POLLEN_STATIONS_CSV_URL = (
    "https://data.geo.admin.ch/ch.meteoschweiz.ogd-pollen/ogd-pollen_meta_stations.csv"
)
POLLEN_HOURLY_NOW_URL_TEMPLATE = "https://data.geo.admin.ch/ch.meteoschweiz.ogd-pollen/{station}/ogd-pollen_{station}_h_now.csv"
DEFAULT_TIMEOUT: float = 10.0
MISSING_VALUE_SENTINEL: int = 32767
