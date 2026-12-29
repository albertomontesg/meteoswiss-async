# Security Policy

## Supported Versions

Only the latest stable release series receives security fixes:

| Version | Supported          |
| ------- | ------------------ |
| 1.0.x   | :white_check_mark: |
| < 1.0   | :x:                |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Report vulnerabilities privately using one of the following channels:

1. **GitHub Security Advisories** (preferred):
   <https://github.com/albertomontesg/meteoswiss-async/security/advisories/new>
2. **Maintainer email**:
   `al.montes.gomez@gmail.com`

Include as much detail as possible to reproduce the issue (affected version, Python version, minimal reproduction steps, and potential impact).

You can expect an initial acknowledgment within a few days and follow-up updates as the report is triaged, fixed, and released. Please allow reasonable time for a fix and coordinated disclosure before sharing details publicly.

## Security Model & Scope

- `meteoswiss-async` only communicates with **public, unauthenticated** Swiss government endpoints: the MeteoSwiss App API, MeteoSwiss Open Government Data (OGD) datasets, and Swisstopo (`api3.geo.admin.ch`).
- The library and CLI do **not** require, transmit, or store user credentials, API keys, or personal data.
- XML fallback responses are parsed with Python's standard library XML parser and reject payloads containing `<!DOCTYPE` or `<!ENTITY` declarations.
- Postal codes and station codes are validated and normalized before building upstream requests.
