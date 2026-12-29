---
name: meteoswiss
description: Fetch live Swiss weather, hourly and daily forecasts, severe weather and avalanche warnings, automatic ground-station observations, webcam previews, pollen counts, and Swiss postal code (PLZ) lookups from MeteoSwiss using the meteoswiss CLI with structured JSON output. Use when the user asks about weather, rain, snow, wind, forecasts, pollen, or hazard warnings in Switzerland.
---

# MeteoSwiss CLI

Use the `meteoswiss` CLI with `--json` to query live Swiss weather data, hazard warnings, station observations, webcam previews, pollen counts, and Swiss postal codes.

## Invocation

Prefer the installed CLI:

```bash
meteoswiss weather Zurich --json
```

If `meteoswiss` is not installed, run it ephemerally with `uvx` (JSON and Markdown output do not require `rich`):

```bash
uvx meteoswiss-async weather Zurich --json
uvx --from 'meteoswiss-async[cli]' meteoswiss weather Zurich
```

## Global Flags

Global flags are accepted before or after any subcommand:

- `--format {auto,rich,json,markdown}` (default `auto`: `rich` on a TTY with `[cli]` installed, `markdown` on a TTY without `rich`, `json` when piped)
- `--json` (shorthand for `--format json`)
- `--lang {de,fr,it,en}` (default `en`)
- `--tz <IANA>` (default `Europe/Zurich`)
- `--timeout <seconds>` (default `10.0`)
- `--version`

## Commands

### Weather & Forecast

```bash
meteoswiss weather Zurich --json
meteoswiss weather 8001 --hourly 12 --days 6 --json
meteoswiss weather Zermatt --lang de --tz Europe/Zurich --json
meteoswiss weather --lat 47.3769 --lon 8.5417 --json
```

### Hazard & Avalanche Warnings

```bash
meteoswiss warnings Zurich --json
meteoswiss warnings 3920 --lang de --json
meteoswiss warnings --lat 46.0207 --lon 7.7491 --json
```

### Automatic Ground Station Observations

```bash
meteoswiss station KLO --json
meteoswiss station --lat 47.436 --lon 8.556 --type weather --json
meteoswiss station --lat 47.436 --lon 8.556 --type precipitation --json
```

### Station Catalog

```bash
meteoswiss stations --canton ZH --limit 20 --json
meteoswiss stations --type weather --lat 47.3769 --lon 8.5417 --limit 5 --json
```

### Pollen Counts & Stations

```bash
meteoswiss pollen --list --json
meteoswiss pollen PBE --json
meteoswiss pollen --lat 46.948 --lon 7.447 --json
```

### Location / PLZ Lookup

```bash
meteoswiss location Zurich --limit 5 --json
meteoswiss location 8001 --json
meteoswiss location --lat 47.3769 --lon 8.5417 --json
```

### Webcams

```bash
meteoswiss webcams --json
meteoswiss webcams --station BIV --json
meteoswiss webcams --lat 47.3769 --lon 8.5417 --save webcam.jpg --json
```

### Agent Skill Management

```bash
meteoswiss skill show
meteoswiss skill path
meteoswiss skill install --target .agents/skills/meteoswiss/SKILL.md
```

## Output JSON Schema (v1)

On success (exit code `0`), `stdout` contains:

```json
{
  "ok": true,
  "schema_version": "1",
  "command": "weather",
  "source": "MeteoSwiss",
  "data": {}
}
```

On failure (non-zero exit code) when using `--json` or `--format json`, `stderr` contains:

```json
{
  "ok": false,
  "schema_version": "1",
  "error": {
    "type": "MeteoSwissNotFoundError",
    "message": "No Swiss postal code found for ...",
    "status": 404,
    "retry_after": 2.0
  }
}
```

`status` and `retry_after` are included only when available. For human-readable agent summaries, pass `--format markdown`. For terminal dashboards with ASCII weather drawings, pass `--format rich` (requires `meteoswiss-async[cli]`).

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `2` | Usage or validation error (bad arguments, invalid `--tz`/`--timeout`, missing `[cli]` extra) |
| `3` | Resource not found (`MeteoSwissNotFoundError`) |
| `4` | Connection error, timeout, or rate limit (`MeteoSwissConnectionError`, `MeteoSwissTimeoutError`, `MeteoSwissRateLimitError`) |
| `5` | API error or invalid response (`MeteoSwissApiError`, `MeteoSwissInvalidResponseError`) |

## Gotchas

- **Postal codes (PLZ):** Swiss postal codes are 4 digits (e.g. `8001`), while the MeteoSwiss App API uses 6 digits (`800100`). Both formats are accepted and normalized automatically.
- **City names:** Names such as `"Zurich"`, `"Geneva"`, or `"Zermatt"` work directly in `weather` and `warnings` via Swisstopo lookup.
- **Pollen station codes:** Pollen stations use 3-letter `P*` codes (`PBE`, `PZH`, `PBS`, ...) that are distinct from weather station codes (`BER`, `SMA`, `KLO`, ...). Use `pollen --list` or `--lat --lon` to find the right station.
- **Timestamps:** JSON outputs include both UTC ISO-8601 timestamps and `*_local` strings converted to `--tz` (`Europe/Zurich` by default).
- **Attribution:** Open Government Data datasets (`stations`, `pollen`) require attribution `"Source: MeteoSwiss"` when reproducing or redistributing data.
- **Retries & stability:** App API endpoints are public, unauthenticated, and undocumented. Retry on exit code `4`, respecting `error.retry_after` when present.
