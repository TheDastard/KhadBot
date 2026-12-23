"""
api/schemas/art.py

``GET /v1/art/encounters``: each raid boss's art, as the web app draws it (a journal portrait and a kill-achievement
thumbnail) and the attribution line that goes with it. ``GET /v1/art/spells``: the icon paths of the cooldown spells,
the dispel spells and the mechanic icon abilities. Every image is a PNG served by ``GET /v1/art/files/{filename}``.
``GET /v1/art/floors``: the floors of the raids, each with its world bounds and the paths of its stitched images
(``GET /v1/art/floors/{filename}``), and the arena backgrounds drawn in place of them
(``GET /v1/art/arenas/{filename}``).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class EncounterArt(BaseModel):
    """One raid boss's art. Either image is null when it is not available; the web app then draws its fallback."""

    encounter_id: int = Field(description="WCL's encounter ID")
    name: str = Field(description="The boss's name as WCL spells it")
    portrait_url: str | None = Field(
        default=None,
        description="Path on this API's own origin of the boss's journal portrait (a 128 by 64 PNG), ending in `?v=` "
        "and a hash of the image, so a changed image changes the URL. Null when the boss has no portrait or it is not "
        "uploaded.",
    )
    thumbnail_url: str | None = Field(
        default=None,
        description="Path on this API's own origin of the boss's Mythic kill achievement icon (a 64 by 64 PNG), "
        "ending in `?v=` and a hash of the image. Null when the boss has no registered achievement, the achievement "
        "has no icon, or it is not uploaded.",
    )


class EncounterArtList(BaseModel):
    """The art of every boss in the registry, in registry order."""

    attribution: str = Field(description="The line to show wherever this art is drawn, naming Blizzard as its source")
    encounters: list[EncounterArt]


class SpellIconList(BaseModel):
    """Icon paths of the spells KhadBot draws icons for (cooldowns, dispels and mechanic icon abilities) that are uploaded now."""

    attribution: str = Field(description="The line to show wherever this art is drawn, naming Blizzard as its source")
    icons: dict[int, str] = Field(
        description="Path on this API's own origin of each spell's icon (a 64 by 64 PNG), ending in `?v=` and a hash "
        "of the image, by the game's spell ID. A spell whose icon is not uploaded is left out."
    )


class FloorBounds(BaseModel):
    """A floor's world rectangle in yards. World X is north and world Y is west."""

    min_x: float
    min_y: float
    max_x: float
    max_y: float


class FloorArt(BaseModel):
    """
    One floor of a raid (a `UiMap`, the `map_id` of its position samples) and the images drawn under its positions.

    Both images cover exactly `bounds`, so one placement serves either: with world X = `wcl_y / 100` and world Y =
    `-wcl_x / 100`, `u = (max_y - Y) / (max_y - min_y)` is the fraction from the left edge and
    `v = (max_x - X) / (max_x - min_x)` the fraction from the top.
    """

    uimap_id: int = Field(description="The floor's `UiMap` ID, the `map_id` of position samples on it")
    name: str = Field(description="The floor's name as the game client spells it (several floors can share one)")
    bounds: FloorBounds
    minimap_url: str | None = Field(
        default=None,
        description="Path on this API's own origin of the floor's minimap, a top-down render of the real geometry, "
        "ending in `?v=` and a hash of the image. Null when it is not uploaded or is blank (nothing drawn where "
        "the floor is); draw `world_map_url` then.",
    )
    world_map_url: str | None = Field(
        default=None,
        description="Path on this API's own origin of the floor's hand-painted world map (a 1002 by 668 PNG), ending "
        "in `?v=` and a hash of the image. Null when it is not uploaded.",
    )


class ArenaArt(BaseModel):
    """
    One boss's arena seen from above, drawn in place of the floor's images during that boss's pulls. It covers exactly
    `bounds`, placed by the same formula as a floor's images. An arena that changes shape has one entry per shape.
    """

    encounter_id: int = Field(description="WCL's encounter ID of the boss fought in it")
    uimap_id: int = Field(description="The `UiMap` ID its bounds lie on, the `map_id` of position samples there")
    phases: list[str] | None = Field(
        description="The phase IDs (`phases` of the pull's timeline) it is drawn in. Null for the boss's background in "
        "every phase no other entry names, and before any phase is known."
    )
    bounds: FloorBounds
    url: str = Field(
        description="Path on this API's own origin of the image (a WebP, 16 pixels per yard), ending in `?v=` and a "
        "hash of the image"
    )


class FloorList(BaseModel):
    """Every floor of the raids with encounter files, in `UiMap` order, and the arena backgrounds that are uploaded."""

    attribution: str = Field(description="The line to show wherever this art is drawn, naming Blizzard as its source")
    floors: list[FloorArt]
    arenas: list[ArenaArt] = Field(
        description="The arena backgrounds uploaded now, by encounter. A boss without one is drawn on its floor's images."
    )
