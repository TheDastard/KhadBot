"""
api/schemas/art.py

``GET /v1/art/encounters``: each raid boss's art, as the web app draws it (a journal portrait and a kill-achievement
thumbnail) and the attribution line that goes with it. ``GET /v1/art/spells``: the icon paths of the cooldown spells,
the dispel spells and the mechanic icon abilities. Every image is a PNG served by ``GET /v1/art/files/{filename}``.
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
