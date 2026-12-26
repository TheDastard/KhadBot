"""
encounter/analysis/burn_results.py

What a pull's burn windows came to: for each occurrence, how long its adds lived where the encounter file says the
window runs as long as they do and one set isn't split across two occurrences, the offensive cooldowns active in it, kept back through it and cast before it. The
occurrences and their cooldowns are the records' own (``digest.burn_windows``); words are ``burn_text``'s. Worked out
when asked and stored nowhere.

The rules and what they can't tell are in docs/encounter/burns-and-tanks.md.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import polars as pl

from khadbot.encounter.analysis.health import SECOND_MS
from khadbot.encounter.annotate.frame import Annotated, type_is
from khadbot.encounter.config_files import BurnWindow, CooldownRegistry
from khadbot.encounter.models import BurnWindowUse, SpentCooldown

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

# Why a window that runs as long as its adds live has no length: it was still going at the kill, or when the pull was
# decided or over, or its set's adds went quiet and hit again, which splits the set in two.
Unfinished = Literal["kill", "pull_end", "split"]


@dataclass(frozen=True)
class BurnFacts:
    """One occurrence of a burn window."""

    use: BurnWindowUse
    name: str
    ends_with_adds: bool
    after_wipe: bool  # it began once the pull was decided
    unfinished: Unfinished | None  # only where ``ends_with_adds``
    cast_before: tuple[SpentCooldown, ...]  # those a player could have kept, so no raid-wide offensive

    @property
    def length_ms(self) -> int | None:
        """How long the adds lived; None where the window isn't measured so, or they were still up."""
        if not self.ends_with_adds or self.after_wipe or self.unfinished is not None:
            return None
        return self.use.end_ms - self.use.start_ms


def raid_offensives(offensive: CooldownRegistry) -> frozenset[int]:
    """The raid-wide offensives' spell IDs (Bloodlust and its kin), which no one player decides to keep."""
    return frozenset(c.spell_id for c in offensive.cooldowns if c.target == "raid")


def enemy_damage_stored(a: Annotated) -> bool:
    """Whether the pull's events hold the damage its enemies took; ingests older than that fetch don't."""
    return not a.frame.filter(type_is("damage") & ~pl.col("target_friendly")).is_empty()


def set_openings(a: Annotated, windows: Sequence[BurnWindow]) -> dict[str, list[int]]:
    """By window ID, when the casts that open its sets (``opens_with``) went off; windows naming none are left out."""
    casts = a.frame.filter(type_is("cast") & ~pl.col("source_friendly"))
    return {
        w.id: sorted(casts.filter(pl.col("ability_id") == w.opens_with)["t_ms"].to_list())
        for w in windows
        if w.opens_with is not None
    }


def _split(uses: Sequence[BurnWindowUse], openings: Mapping[str, Collection[int]]) -> set[str]:
    """
    The refs of the occurrences that hold only part of a set: one with no opening cast is adds left from the one
    before it, and that one ended while they were alive. ``uses`` are in time order.
    """
    previous: dict[str, str] = {}
    out: set[str] = set()
    for use in uses:
        times = openings.get(use.burn_id)
        if times is not None and not any(use.start_ms <= t <= use.end_ms for t in times):
            out.add(use.ref)
            if use.burn_id in previous:
                out.add(previous[use.burn_id])
        previous[use.burn_id] = use.ref
    return out


def _quiet_ms(window: BurnWindow | None) -> int:
    """
    How long after a window's end the pull can go on before the end is known to be the adds'. Marked by hits and casts,
    a window ends at the last one, and the next could be as far off as the file's gap; a span of auras ends when the
    aura does.
    """
    if window is None or window.aura_ids:
        return SECOND_MS
    return window.cluster_window_ms


def burn_results(
    r: PullRecords, raid_spells: Collection[int], *, openings: Mapping[str, Collection[int]]
) -> tuple[BurnFacts, ...]:
    """
    Every burn-window occurrence of the pull, in time order.

    Args:
        r: The pull's records.
        raid_spells: ``raid_offensives``.
        openings: ``set_openings``.
    """
    windows = {w.id: w for w in r.enc.burn_windows} if r.enc else {}
    cutoff, duration = r.digest.cutoff_ms, r.pull.duration_ms
    until = duration if cutoff is None else cutoff
    uses = sorted(r.burns, key=lambda b: (b.start_ms, b.burn_id, b.occurrence))
    split = _split(uses, openings)
    found = []
    for use in uses:
        window = windows.get(use.burn_id)
        measured = window is not None and window.ends_with_adds
        after = cutoff is not None and use.start_ms > cutoff
        unfinished: Unfinished | None = None
        if measured and not after and use.end_ms + _quiet_ms(window) >= until:
            unfinished = "kill" if r.pull.kill else "pull_end"
        elif measured and not after and use.ref in split:
            unfinished = "split"
        found.append(
            BurnFacts(
                use=use,
                name=window.name if window else use.burn_id,
                ends_with_adds=measured,
                after_wipe=after,
                unfinished=unfinished,
                cast_before=tuple(
                    s for s in sorted(use.spent_before, key=lambda s: s.before_ms) if s.spell_id not in raid_spells
                ),
            )
        )
    return tuple(found)


__all__ = ["BurnFacts", "Unfinished", "burn_results", "enemy_damage_stored", "raid_offensives", "set_openings"]
