# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-29

### Added

- Swisstopo `api3.geo.admin.ch` location lookup via `MeteoSwissClient.search_locations()` and `MeteoSwissClient.resolve_postal_code()`, returning the new `Location` model.
- Batched `MeteoSwissClient.get_stations_information()` method for querying multiple automatic weather stations in a single request.
- `MeteoSwissRateLimitError` exception (with optional `retry_after` seconds) for HTTP 429 Too Many Requests responses.
- `normalize_station_code()` helper for validating and normalizing ASCII station codes across client endpoints.
- Configurable `user_agent` parameter on `MeteoSwissClient` (defaults to `meteoswiss-async/1.0.0`).
- Pure stdlib Jackson XML fallback parser (`meteoswiss_async._xml.parse_jackson_xml`) with `DOCTYPE`/`ENTITY` rejection for XML API responses.
- Optional `meteoswiss` CLI (`meteoswiss_async.cli`, optional `[cli]` extra for `rich>=13.0`) with `weather`, `warnings`, `station`, `stations`, `pollen`, `location`, `webcams`, and `skill` subcommands, Rich terminal weather art, and structured JSON v1 / Markdown agent outputs.
- Packaged `agentskills.io`-compliant `SKILL.md` (`skills/meteoswiss/SKILL.md` and `meteoswiss_async/data/SKILL.md`) accessible via `meteoswiss skill show`, `path`, and `install`.
- `CHANGELOG.md`, `SECURITY.md`, and structured GitHub issue templates under `.github/ISSUE_TEMPLATE/`.
- Python 3.14 classifier and CI test matrix entry.

### Changed

- Made `HourlyForecast` and `ThreeHourForecast` frozen `MeteoSwissModel` subclasses with ISO-8601 and millisecond timestamp deserialization.
- Updated timestamp deserialization to accept ISO-8601 strings and `datetime` objects alongside epoch milliseconds (rejecting booleans) for clean model round-tripping.
- Normalized HTTP 403 pollen responses and empty `currentweather` responses to `MeteoSwissNotFoundError` for consistent error handling.
- Updated development status classifier to `Development Status :: 5 - Production/Stable` and added `Environment :: Console`.
- Upgraded GitHub Actions workflows to Node 24 releases (`checkout@v7`, `setup-python@v7`, `upload-artifact@v7`, `download-artifact@v8`, `action-semantic-pull-request@v6`) and added a `core-no-cli` wheel install verification step in CI.

### Fixed

- Fixed 6x hourly precipitation overcounting in `Graph.hourly_forecasts` by averaging 10-minute `mm/h` intensity values instead of summing them.
- Fixed `semantic-pr-check.yml` startup failure by declaring explicit `permissions: pull-requests: read`.
- Converted `SUPPORT.md` line endings from CRLF to LF.

### Removed

- Removed unused `aioresponses` from the `dev` dependency extra.
- Deleted redundant `.github/workflows/schedule-update-actions.yml` (superseded by `.github/dependabot.yml`).

## [0.2.0] - 2026-12-29

### Added

- Home Assistant Platinum readiness: optional injectable `aiohttp.ClientSession` (shared sessions are never closed by the client), `Language` enum with `Accept-Language` localization, explicit request timeouts, and structured exceptions (`MeteoSwissError`, `MeteoSwissApiError`, `MeteoSwissConnectionError`, `MeteoSwissNotFoundError`, `MeteoSwissTimeoutError`, `MeteoSwissInvalidResponseError`).
- Open Government Data (OGD) pollen endpoints (`get_pollen_stations`, `get_pollen_data`) and models (`PollenStation`, `PollenData`, `PollenMeasurement`, `PollenType`).
- Distance and lookup helpers (`find_nearest_station`, `find_nearest_pollen_station`, `haversine_distance_km`, `normalize_postal_code`).
- PEP 561 `py.typed` marker, `mypy --strict` typing, `ruff` linting and formatting, 95% branch coverage threshold, fixture-based unit tests, and PyPI Trusted Publishing (OIDC) workflow.

### Changed

- Replaced `dataclasses-json` and `asyncstdlib` with `mashumaro>=3.13` and pure `asyncio`/`aiohttp>=3.9.0`.
- Dropped Python 3.8–3.10 support; raised `requires-python` to `>=3.11` with Python 3.11–3.13 CI coverage.
- Migrated license metadata to PEP 639 (`license = "MIT"`, `license-files = ["LICENSE"]`) and tightened public exports with explicit `__all__`.
- Made warning text fields optional to support link-only advisories (such as avalanche bulletins).

### Removed

- Removed `.pypirc` and legacy linter/formatter tooling (`bandit`, `black`, `check-manifest`, `flake8`, `isort`, `pylint`, `pytype`).

## [0.1.1] - 2024-09-19

### Fixed

- Made `CurrentWeather` icon fields and `StationInformation` observation fields optional to reflect actual MeteoSwiss API responses.
- Added `Icon.OVERCAST_SOME_SHOWERS` (`109`).

## [0.1.0] - 2024-09-19

### Added

- Initial release of `meteoswiss-async` with `MeteoSwissClient` covering `get_weather`, `get_stations`, `get_station_information`, `get_current_weather`, `get_full_overview`, and `get_webcam_previews`.
- Initial typed weather models, `Icon` enum, and timestamp parsing.

[Unreleased]: https://github.com/albertomontesg/meteoswiss-async/compare/1.0.0...HEAD
[1.0.0]: https://github.com/albertomontesg/meteoswiss-async/compare/0.2.0...1.0.0
[0.2.0]: https://github.com/albertomontesg/meteoswiss-async/compare/0.1.1...0.2.0
[0.1.1]: https://github.com/albertomontesg/meteoswiss-async/compare/0.1.0...0.1.1
[0.1.0]: https://github.com/albertomontesg/meteoswiss-async/releases/tag/0.1.0
