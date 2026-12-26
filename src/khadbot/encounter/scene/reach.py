"""
encounter/scene/reach.py

How big a player's spell was, how long it stood and how far they could cast it: the values the game data and its talents
allow (``config/registries/spell_reach.yaml``), less the ones this player can't have had.

- The specialization goes first: a talent of another spec never applies. The player's build names their spec; without
  one, their casts may (``talent_guess``).
- The build's talents and sets then settle the rest. Without one, what a talent may change stays open.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from khadbot.encounter.analysis.availability import modifier_applies
from khadbot.encounter.config_files import PlacedSpellEntry, ReachModifier, ReachProperty, reach_values
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.scene.models import SceneSource
from khadbot.encounter.scene.talent_guess import specs_from_casts


@dataclass(frozen=True)
class Reach:
    """One player's version of a spell. More than one value: nothing says which they had."""

    radii_yd: tuple[float, ...] = ()  # largest first
    radii_complete: bool = True  # False when something they may have changes the size by an unknown amount
    lengths_ms: tuple[int, ...] = ()  # shortest first
    lengths_complete: bool = True
    range_yd: float | None = None  # None on or around the caster, or when not settled


def specs_of(src: SceneSource, players: Collection[int]) -> dict[int, frozenset[int]]:
    """The specs each player can have been, by actor ID; a player nothing is known of is left out."""
    out = {p: frozenset({b.spec_id}) for p in players if (b := src.builds.get(p)) is not None and b.spec_id is not None}
    return out | specs_from_casts(src, [p for p in players if p not in out])


def reach_of(
    src: SceneSource, entry: PlacedSpellEntry, build: PlayerBuild | None, specs: frozenset[int] | None
) -> Reach:
    """``entry`` as cast by a player with ``build`` who can have been one of ``specs`` (None: nothing is known)."""
    spell = src.reach.get(entry.spell_id)

    def applies(m: ReachModifier) -> bool | None:
        if specs and m.spec_ids and not specs & set(m.spec_ids):
            return False
        return {"yes": True, "no": False, "maybe": None}[modifier_applies(m, build)]

    def values(what: ReachProperty) -> tuple[list[float], bool]:
        if spell is None:
            return [], True
        unvalued = any(m.of(what) and m.proc and applies(m) is not False for m in spell.modifiers)
        return reach_values(spell, what, applies), not unvalued

    radii, radii_complete = values("radius") if entry.radii_yd else ([], True)
    lengths, lengths_complete = values("duration") if entry.stands_s else ([], True)
    ranges, range_complete = values("range")
    return Reach(
        radii_yd=tuple(sorted(radii or entry.radii_yd, reverse=True)),
        radii_complete=radii_complete,
        lengths_ms=tuple(sorted(round(v) for v in lengths or [s * 1000 for s in entry.stands_s])),
        lengths_complete=lengths_complete,
        range_yd=ranges[0] if len(ranges) == 1 and range_complete else None,
    )


__all__ = ["Reach", "reach_of", "specs_of"]
