"""Constants for the MeteoSwiss async client."""

from __future__ import annotations

import enum

__all__ = [
    "DEFAULT_TIMEOUT",
    "DEFAULT_USER_AGENT_PREFIX",
    "GEO_ADMIN_IDENTIFY_URL",
    "GEO_ADMIN_SEARCH_URL",
    "METEOSWISS_API_URL",
    "MISSING_VALUE_SENTINEL",
    "PACKAGE_VERSION",
    "POLLEN_HOURLY_NOW_URL_TEMPLATE",
    "POLLEN_STATIONS_CSV_URL",
    "STATIONS_CSV_URL",
    "SWISSTOPO_PLZ_LAYER",
    "WEBCAM_OVERVIEW_URL",
    "Language",
]


class Language(enum.StrEnum):
    """Supported MeteoSwiss API languages."""

    DE = "de"
    FR = "fr"
    IT = "it"
    EN = "en"


PACKAGE_VERSION = "1.0.0"
DEFAULT_USER_AGENT_PREFIX = "meteoswiss-async"
METEOSWISS_API_URL = "https://app-prod-ws.meteoswiss-app.ch/v1"
STATIONS_CSV_URL = "https://data.geo.admin.ch/ch.meteoschweiz.messnetz-automatisch/ch.meteoschweiz.messnetz-automatisch_en.csv"
WEBCAM_OVERVIEW_URL = "https://s3-eu-central-1.amazonaws.com/app-prod-static-fra.meteoswiss-app.ch/v1/webcam_overview.json"
POLLEN_STATIONS_CSV_URL = (
    "https://data.geo.admin.ch/ch.meteoschweiz.ogd-pollen/ogd-pollen_meta_stations.csv"
)
POLLEN_HOURLY_NOW_URL_TEMPLATE = "https://data.geo.admin.ch/ch.meteoschweiz.ogd-pollen/{station}/ogd-pollen_{station}_h_now.csv"
GEO_ADMIN_SEARCH_URL = "https://api3.geo.admin.ch/rest/services/api/SearchServer"
GEO_ADMIN_IDENTIFY_URL = (
    "https://api3.geo.admin.ch/rest/services/api/MapServer/identify"
)
SWISSTOPO_PLZ_LAYER = "ch.swisstopo-vd.ortschaftenverzeichnis_plz"
DEFAULT_TIMEOUT: float = 10.0
MISSING_VALUE_SENTINEL: int = 32767
