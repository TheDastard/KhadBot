"""
api/schemas/art.py

``GET /v1/art/encounters``: each raid boss's art, as the web app draws it (a journal portrait and a kill-achievement
thumbnail) and the attribution line that goes with it. ``GET /v1/art/spells``: the icon paths of the cooldown spells,
the dispel spells and the mechanic icon abilities. Every image is a PNG served by ``GET /v1/art/files/{filename}``.
``GET /v1/art/arenas``: the arena backgrounds drawn under positions, each a WebP served by
``GET /v1/art/arenas/{filename}``. ``GET /v1/art/npcs``: the boss and minion portraits drawn on the replay's markers, each
a WebP served by ``GET /v1/art/npcs/{filename}``.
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


class ArenaBounds(BaseModel):
    """A world rectangle in yards. World X is north and world Y is west."""

    min_x: float
    min_y: float
    max_x: float
    max_y: float


class ArenaArt(BaseModel):
    """
    One boss's arena seen from above, drawn under positions in that boss's pulls. An arena that changes shape has one
    entry per shape.

    The image covers exactly `bounds`: with world X = `wcl_y / 100` and world Y = `-wcl_x / 100`,
    `u = (max_y - Y) / (max_y - min_y)` is the fraction from the left edge and `v = (max_x - X) / (max_x - min_x)` the
    fraction from the top.
    """

    encounter_id: int = Field(description="WCL's encounter ID of the boss fought in it")
    uimap_id: int = Field(description="The `UiMap` ID its bounds lie on, the `map_id` of position samples there")
    phases: list[str] | None = Field(
        description="The phase IDs (`phases` of the pull's timeline) it is drawn in. Null for the boss's background in "
        "every phase no other entry names, and before any phase is known."
    )
    bounds: ArenaBounds
    url: str = Field(
        description="Path on this API's own origin of the image (a WebP, 16 pixels per yard), ending in `?v=` and a "
        "hash of the image"
    )


class ArenaList(BaseModel):
    """The arena backgrounds that are uploaded now."""

    attribution: str = Field(description="The line to show wherever this art is drawn, naming Blizzard as its source")
    arenas: list[ArenaArt] = Field(description="By encounter. A boss without one is drawn on a plain grid.")


class NpcPortraitList(BaseModel):
    """Portrait paths of the bosses and minions whose portrait is uploaded now."""

    attribution: str = Field(description="The line to show wherever this art is drawn, naming Blizzard as its source")
    portraits: dict[int, str] = Field(
        description="Path on this API's own origin of each NPC's portrait (a 256 by 256 WebP with a transparent "
        "background), ending in `?v=` and a hash of the image, by the NPC's game ID. NPCs that look the same share one."
    )
    radii: dict[int, float] = Field(
        default_factory=dict,
        description="Radius in yards of the circle the game draws under each listed NPC, by the NPC's game ID. An NPC "
        "the game client sets none for is left out.",
    )
