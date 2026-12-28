"""
encounter/scene/reach.py

How big a player's spell was, how long it stood and how far they could cast it: the values the game data and its talents
allow (``config/registries/spell_reach.yaml``), less the ones this player can't have had.

- The player's build settles it: their talents and sets, and their specialization, since a talent of another spec never
  applies.
- Without a build, what a talent may change stays open. Nothing else in the log is read to guess it.
"""

from __future__ import annotations

from dataclasses import dataclass

from khadbot.encounter.analysis.availability import modifier_applies
from khadbot.encounter.config_files import PlacedSpellEntry, ReachModifier, ReachProperty, reach_values
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.scene.models import SceneSource


@dataclass(frozen=True)
class Reach:
    """One player's version of a spell. More than one value: nothing says which they had."""

    radii_yd: tuple[float, ...] = ()  # largest first
    radii_complete: bool = True  # False when something they may have changes the size by an unknown amount
    lengths_ms: tuple[int, ...] = ()  # shortest first
    lengths_complete: bool = True
    range_yd: float | None = None  # None on or around the caster, or when not settled


def reach_of(src: SceneSource, entry: PlacedSpellEntry, build: PlayerBuild | None) -> Reach:
    """``entry`` as cast by a player with ``build`` (None: the pull has none for them)."""
    spell = src.reach.get(entry.spell_id)

    def applies(m: ReachModifier) -> bool | None:
        if build is not None and build.spec_id is not None and m.spec_ids and build.spec_id not in m.spec_ids:
            return False
        return {"yes": True, "no": False, "maybe": None}[modifier_applies(m, build)]

    def values(what: ReachProperty) -> tuple[list[float], bool]:
        if spell is None:
            return [], True
        unvalued = any(m.of(what) and m.proc and applies(m) is not False for m in spell.modifiers)
        return reach_values(spell, what, applies), not unvalued

    radii, radii_complete = values("radius") if entry.radius_yd else ([], True)
    lengths, lengths_complete = values("duration") if entry.stands_s else ([], True)
    # The list's own values are for what the game data doesn't state.
    if entry.radius_yd and not radii:
        radii = [entry.radius_yd]
    if entry.stands_s and not lengths:
        lengths = [entry.stands_s * 1000]
    ranges, range_complete = values("range")
    return Reach(
        radii_yd=tuple(sorted(radii, reverse=True)),
        radii_complete=radii_complete,
        lengths_ms=tuple(sorted(round(v) for v in lengths)),
        lengths_complete=lengths_complete,
        range_yd=ranges[0] if len(ranges) == 1 and range_complete else None,
    )


__all__ = ["Reach", "reach_of"]
