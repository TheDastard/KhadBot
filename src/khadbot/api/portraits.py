"""
api/portraits.py

The NPC portraits: one file per season in ``config/portraits/<season>.yaml``, each listing the season's bosses and
minions with the recipe its picture is rendered from (``docs/npc-portraits.md``). The replay draws them on its markers.
A file holds:

- ``creatures``: one recipe per look: its ``name`` (the image's file name), the ``npc_ids`` (WCL game IDs) drawn with it,
  the ``display_id`` it is rendered from, its ``radius`` in yards when the client sets one, and what it overrides of
  the shared camera and light. The API reads only the first four; ``scripts/data/arena_capture/portraits.py`` renders from the rest;
- ``images``: name -> the SHA-256 of its finished image, which lies outside this repository (``KhadBot-Art``); written
  by that script's ``publish``;
- ``product``: the game install that has the creatures.

``load_portraits`` loads and checks every file; a malformed one stops the caller (``ConfigurationError``), as the arena
backgrounds do.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from khadbot.errors import ConfigurationError
from khadbot.yaml_loader import load_yaml

DEFAULT_PORTRAITS_DIR = Path(__file__).resolve().parents[3] / "config" / "portraits"

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

_Id = Annotated[int, Field(gt=0)]
_Rgb = Annotated[list[float], Field(min_length=3, max_length=3)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Light(_Strict):
    """Overrides of the shared light."""

    ambient: _Rgb | None = None
    diffuse: _Rgb | None = None
    dir: _Rgb | None = None
    rim: Annotated[list[float], Field(min_length=4, max_length=4)] | None = None
    spec: float | None = None


class Recipe(_Strict):
    """One creature: which NPCs it is the portrait of, what the client calls its look, and what to change."""

    name: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
    npc_ids: list[_Id]
    display_id: _Id
    radius: Annotated[float, Field(gt=0)] | None = None
    icon_file: _Id | None = None
    zoom: Annotated[float, Field(gt=0)] | None = None
    shift: Annotated[list[float], Field(min_length=2, max_length=2)] | None = None
    animation: int | None = None
    time: float | None = None
    light: Light | None = None


def _once(what: str, values: Iterable[Hashable]) -> None:
    repeated = [str(v) for v, n in Counter(values).items() if n > 1]
    if repeated:
        raise ValueError(f"{what} listed twice: {', '.join(repeated)}")


class PortraitFile(_Strict):
    """A season's portraits, and the game install that has their creatures (``wowxptr``: the PTR)."""

    product: Literal["wow", "wowxptr"] = "wow"
    creatures: Annotated[list[Recipe], Field(min_length=1)]
    images: dict[str, Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = {}

    @model_validator(mode="after")
    def _consistent(self) -> PortraitFile:
        _once("name", (c.name for c in self.creatures))
        if unknown := sorted(self.images.keys() - {c.name for c in self.creatures}):
            raise ValueError(f"images of no creature: {', '.join(unknown)}")
        return self


@dataclass(frozen=True)
class Portrait:
    """
    One finished portrait: where its image lies in the art repository, the NPCs it is drawn for, its hash, and the
    creature's radius in yards, if the client sets one.
    """

    season: str
    name: str
    npc_ids: tuple[int, ...]
    image: str | None
    radius: float | None = None


@dataclass(frozen=True)
class Portraits:
    """Every portrait by display ID, read-only."""

    by_display: Mapping[int, Portrait]


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def load_portrait_file(path: Path) -> PortraitFile:
    """
    Load and check one season's file.

    Raises:
        ConfigurationError: The file is missing or not YAML, a setting is missing, unknown or invalid, a name is listed
            twice, or an image belongs to no creature.
    """
    try:
        raw = load_yaml(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"{path}: cannot read the portraits: {exc}") from None
    try:
        return PortraitFile.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise ConfigurationError(f"{path}: invalid portraits: {problems}") from None


def load_portraits(folder: Path | str = DEFAULT_PORTRAITS_DIR) -> Portraits:
    """
    Load and check every season's portraits under ``folder`` (one that doesn't exist holds none).

    Raises:
        ConfigurationError: A file is invalid (``load_portrait_file``), or two recipes, of one season or two, share a
            display or an NPC.
    """
    found: dict[int, Portrait] = {}
    npcs: list[int] = []
    displays: list[int] = []
    for path in sorted(Path(folder).glob("*.yaml")):
        file = load_portrait_file(path)
        for c in file.creatures:
            npcs += c.npc_ids
            displays.append(c.display_id)
            found[c.display_id] = Portrait(path.stem, c.name, tuple(c.npc_ids), file.images.get(c.name), c.radius)
    try:
        _once("NPC", npcs)
        _once("display", displays)
    except ValueError as exc:
        raise ConfigurationError(f"{folder}: {exc}") from None
    return Portraits(by_display=MappingProxyType(found))


__all__ = [
    "DEFAULT_PORTRAITS_DIR",
    "Light",
    "Portrait",
    "PortraitFile",
    "Portraits",
    "Recipe",
    "load_portrait_file",
    "load_portraits",
]
