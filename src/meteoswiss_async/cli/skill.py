"""Packaged agent skill lookup and installation helpers."""

from __future__ import annotations

import importlib.resources
from pathlib import Path

__all__ = ["get_skill_path", "get_skill_text", "install_skill"]

DEFAULT_SKILL_TARGET = Path(".agents/skills/meteoswiss/SKILL.md")


def get_skill_text() -> str:
    """Return the bundled MeteoSwiss agent SKILL.md content."""
    resource = importlib.resources.files("meteoswiss_async").joinpath(
        "data", "SKILL.md"
    )
    return resource.read_text(encoding="utf-8")


def get_skill_path() -> Path:
    """Return the filesystem path of the bundled SKILL.md resource."""
    resource = importlib.resources.files("meteoswiss_async").joinpath(
        "data", "SKILL.md"
    )
    return Path(str(resource))


def install_skill(target: Path | None = None) -> Path:
    """Copy the bundled SKILL.md to ``target`` (or default project skill path)."""
    if target is None:
        dest = DEFAULT_SKILL_TARGET
    elif target.suffix.lower() == ".md":
        dest = target
    else:
        dest = target / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(get_skill_text(), encoding="utf-8")
    return dest.resolve()
