"""
api/arenas.py

The arena backgrounds: one file per background in ``config/arenas/<season>/<encounter_id>-<slug>.yaml``, a render of the
room a boss is fought in, seen from above (``docs/arena-backgrounds/README.md``). The file's name without ``.yaml`` is
the background's name. It is the only art drawn under a boss's positions; without one the replay draws a plain grid. An
entry holds:

- ``encounter_id`` and ``uimap_id``: WCL's encounter ID and the floor (``UiMap`` ID) its samples are on;
- ``bounds``: the world rectangle in yards the image covers exactly, X north and Y west (a WCL sample's
  ``x, y`` are ``Y * -100, X * 100``, see ``khadbot.encounter.analysis.positions.to_world``);
- ``phases``: the encounter file's phase IDs this background is for; left out, it is the encounter's background in every
  phase no other one names. An arena that changes shape has one file per shape;
- ``image``: the SHA-256 of its finished image, which lies outside this repository (``KhadBot-Art``); left out until
  there is one;
- ``capture``: the settings ``scripts/data/arena_capture/`` renders it with. The API never reads them; the capture tool
  checks them.

``load_arenas`` loads and checks every file; a malformed one stops the caller (``ConfigurationError``), as the art
manifest does.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from khadbot.errors import ConfigurationError
from khadbot.yaml_loader import load_yaml

DEFAULT_ARENAS_DIR = Path(__file__).resolve().parents[3] / "config" / "arenas"

ARENA_NAME = re.compile(r"^([0-9]{1,12})-[a-z0-9_]{1,64}$")  # goes into blob keys and URLs

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

_Id = Annotated[int, Field(gt=0)]


class Bounds(BaseModel):
    """A world rectangle in yards."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_x: float
    min_y: float
    max_x: float
    max_y: float

    @model_validator(mode="after")
    def _ordered(self) -> Bounds:
        if not (self.min_x < self.max_x and self.min_y < self.max_y):
            raise ValueError("bounds must have min_x < max_x and min_y < max_y")
        return self

    def contains(self, x: float, y: float) -> bool:
        """Whether the world point ``(x, y)`` is inside the bounds, edges included."""
        return self.min_x <= x <= self.max_x and self.min_y <= y <= self.max_y


class Arena(BaseModel):
    """One arena background, named by its file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    encounter_id: _Id
    uimap_id: _Id
    bounds: Bounds
    phases: Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)] | None = None
    image: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    capture: dict[str, Any]

    @model_validator(mode="after")
    def _phases_once(self) -> Arena:
        if self.phases is not None and len(set(self.phases)) != len(self.phases):
            raise ValueError("a phase is listed twice")
        return self


@dataclass(frozen=True)
class Arenas:
    """Every arena background by name, read-only, in name order."""

    by_name: Mapping[str, Arena]


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def load_arena(path: Path) -> Arena:
    """
    Load and check one arena background file.

    Args:
        path: The file, ``<encounter_id>-<slug>.yaml``.

    Returns:
        The background.

    Raises:
        ConfigurationError: The file is missing or not YAML, a field is missing, unknown or invalid, or the file's name
            does not start with its encounter ID.
    """
    try:
        raw = load_yaml(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"{path}: cannot read the arena background: {exc}") from None
    try:
        arena = Arena.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise ConfigurationError(f"{path}: invalid arena background: {problems}") from None
    match = ARENA_NAME.match(path.stem)
    if match is None or int(match.group(1)) != arena.encounter_id:
        raise ConfigurationError(
            f"{path}: the file must be named {arena.encounter_id}-<slug>.yaml, the slug in a-z0-9_"
        )
    return arena


def load_arenas(folder: Path | str = DEFAULT_ARENAS_DIR) -> Arenas:
    """
    Load and check every arena background under ``folder``.

    Args:
        folder: The folder of season folders; the shipped one by default. A folder that doesn't exist holds none.

    Returns:
        Every background by name.

    Raises:
        ConfigurationError: A file is invalid (``load_arena``), two share a name, or two of one encounter and floor
            claim the same phase or both name none.
    """
    arenas: dict[str, Arena] = {}
    claimed: dict[tuple[int, int, str | None], str] = {}
    for path in sorted(Path(folder).glob("*/*.yaml"), key=lambda p: p.stem):
        arena = load_arena(path)
        if path.stem in arenas:
            raise ConfigurationError(f"{path}: another season's folder has an arena background of this name")
        for phase in arena.phases if arena.phases is not None else [None]:
            other = claimed.setdefault((arena.encounter_id, arena.uimap_id, phase), path.stem)
            if other != path.stem:
                raise ConfigurationError(f"{path}: {other} already covers {phase or 'every other phase'} on this floor")
        arenas[path.stem] = arena
    return Arenas(by_name=MappingProxyType(arenas))


__all__ = ["ARENA_NAME", "DEFAULT_ARENAS_DIR", "Arena", "Arenas", "Bounds", "load_arena", "load_arenas"]
