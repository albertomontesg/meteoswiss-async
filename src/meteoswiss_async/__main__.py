"""Module entrypoint for ``python -m meteoswiss_async``."""

from __future__ import annotations

from .cli import entrypoint

if __name__ == "__main__":
    entrypoint()
