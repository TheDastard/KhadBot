"""
encounter/analysis/debuff_ends.py

How each debuff on a player ended (``debuff_ends``) and which application a dispel took off (``dispelled_spans``). The
positions route serves the first with its debuffs, and the replay's scene reads both for its dispels and drops, so
every reader gets one answer. Computed at request time; never feeds the digest or the analyst.

The first of these that holds is the outcome:

1. ``dispelled``: a dispel of that aura on that player within ``DISPEL_MATCH_MS`` of the removal.
2. ``carrier_died``: the player died within ``AURA_REMOVED_BY_MS`` of the removal, or was dead by then.
3. ``pull_ended``: never removed (when every row was loaded), or removed in the pull's last ``PULL_END_MS``.
4. ``reapplied``: put on again within ``REAPPLIED_MS``.
5. ``unknown``: nothing says how long it should have lasted, or since when it was on, or the rows that would explain the
   end weren't all loaded. "Not dispelled" names a failure, so it is never said on part of the log.
6. ``early``: gone more than ``LENGTH_SLACK_MS`` before its normal length.
7. It ran its length, counted from the last time it was reapplied: ``not_dispelled`` when a dispel could have taken it
   off, else ``ran_out``. One reapplied and gone sooner than that is ``unknown``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from typing import Literal, NamedTuple

import polars as pl

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.debuffs import DebuffSpan
from khadbot.encounter.analysis.dispels import friendly_dispel_rows
from khadbot.encounter.annotate import type_is
from khadbot.encounter.annotate.failures import AURA_REMOVED_BY_MS
from khadbot.encounter.config_files import ReplayViewDebuff

DISPEL_MATCH_MS = 100  # a dispel and the removal it causes are logged this close together
SAME_CAST_MS = 200  # one dispel cast's rows share a millisecond but for a few, the widest by 70 ms
PULL_END_MS = 50  # a removal this close to the pull's end is the pull's end
REAPPLIED_MS = 100  # an apply this soon after a removal carries the debuff on
LENGTH_SLACK_MS = 500  # a debuff that ends this close to its normal length ran it out
SAME_APPLY_MS = 50  # a stack or refresh this soon after the apply is part of it

_STREAMS = ("Debuffs", "Dispels", "Deaths")  # the fetch specs an outcome is read from

DebuffOutcome = Literal[
    "dispelled", "carrier_died", "pull_ended", "reapplied", "early", "not_dispelled", "ran_out", "unknown"
]


class DebuffEnd(NamedTuple):
    outcome: DebuffOutcome
    reapplied_ms: int | None  # when a stack or a refresh first renewed it; None if none did


class DispelRow(NamedTuple):
    """One aura a dispel took off a friendly actor."""

    seq: int
    t_ms: int
    source: int | None
    target: int
    spell: int
    aura: int


def dispel_rows(events: pl.DataFrame) -> list[DispelRow]:
    """
    Every aura taken off a friendly actor, in log order, each once. An actor who has two copies of one aura loses both
    to a dispel and the log has a row for each, so a cast's later rows of one aura on one actor are left out.
    """
    out: list[DispelRow] = []
    first: dict[tuple[int | None, int, int, int], int] = {}
    for row in (
        friendly_dispel_rows(events)
        .select("seq", "t_ms", "source_id", "target_id", "ability_id", "extra_ability_id")
        .iter_rows()
    ):
        dispel = DispelRow(*row)
        began = first.get(dispel[2:])
        if began is not None and dispel.t_ms - began <= SAME_CAST_MS:
            continue
        first[dispel[2:]] = dispel.t_ms
        out.append(dispel)
    return out


def dispelled_spans(dispels: Sequence[DispelRow], spans: Sequence[DebuffSpan]) -> dict[int, DebuffSpan]:
    """The application each dispel took off, by the dispel's ``seq``: the nearest removal, and each one's only."""
    removed: dict[tuple[int, int], list[DebuffSpan]] = defaultdict(list)
    for span in spans:
        if span.end_seq is not None:
            removed[(span.player_id, span.ability_id)].append(span)
    near = [
        (abs(span.end_ms - d.t_ms), d.seq, span)
        for d in dispels
        for span in removed.get((d.target, d.aura), ())
        if abs(span.end_ms - d.t_ms) <= DISPEL_MATCH_MS
    ]
    out: dict[int, DebuffSpan] = {}
    taken: set[int | None] = set()  # the removals' own seqs
    for _, seq, span in sorted(near, key=lambda n: n[:2]):
        if seq not in out and span.end_seq not in taken:
            out[seq] = span
            taken.add(span.end_seq)
    return out


def ends_recorded(truncated: Collection[str], fetched: Collection[str]) -> bool:
    """
    Whether the pull has every row an outcome rests on: none of their fetch specs cut short, and each named by the
    pull's manifest. ``fetched`` is empty for a pull without a manifest, whose fetch had them all.
    """
    return not any(s in truncated or (fetched and s not in fetched) for s in _STREAMS)


def applied_ms(span: DebuffSpan) -> int | None:
    """When the debuff went on; None when the log has only its removal, and ``start_ms`` stands for "before"."""
    return None if span.stacks[0].seq == span.end_seq else span.start_ms


def debuff_ends(
    events: pl.DataFrame,
    spans: Sequence[DebuffSpan],
    authored: Mapping[int, ReplayViewDebuff],
    pull_ms: int,
    *,
    recorded: bool,
) -> list[DebuffEnd]:
    """
    How each of ``spans`` ended, in their order: every span of the abilities they are of (``debuff_spans``).
    ``authored`` holds what the encounter file says of a debuff, by ability ID; ``recorded`` is ``ends_recorded``.
    """
    if not spans:
        return []
    abilities, players = {s.ability_id for s in spans}, sorted({s.player_id for s in spans})
    dispelled: set[int | None] = {s.end_seq for s in dispelled_spans(dispel_rows(events), spans).values()}
    lives = Lives.from_rows(events, players)
    refreshes: dict[tuple[int, int], list[int]] = defaultdict(list)
    for t, *key in (
        events.filter(type_is("refreshdebuff") & pl.col("ability_id").is_in(list(abilities)))
        .select("t_ms", "target_id", "ability_id")
        .iter_rows()
    ):
        refreshes[(key[0], key[1])].append(t)
    following: dict[int, int] = {}  # each span's place in ``spans`` to the start of the debuff's next one
    latest: dict[tuple[int, int], int] = {}
    for i, span in enumerate(spans):  # start order within a player
        key_ = (span.player_id, span.ability_id)
        if key_ in latest:
            following[latest[key_]] = span.start_ms
        latest[key_] = i

    def outcome(i: int, span: DebuffSpan, renewed: list[int]) -> DebuffOutcome:
        end, player = span.end_ms, span.player_id
        if span.end_seq in dispelled:
            return "dispelled"
        if any(abs(end - t) <= AURA_REMOVED_BY_MS for t in lives.deaths_of(player)) or not lives.alive_at(player, end):
            return "carrier_died"
        if span.end_seq is None and not recorded:
            return "unknown"  # its removal may be among the rows that weren't loaded
        if end >= pull_ms - PULL_END_MS:
            return "pull_ended"
        if i in following and following[i] - end <= REAPPLIED_MS:
            return "reapplied"
        debuff, start = authored.get(span.ability_id), applied_ms(span)
        if debuff is None or debuff.lasts_ms is None or start is None or not recorded:
            return "unknown"
        shortest = debuff.lasts_ms - LENGTH_SLACK_MS
        if end - start < shortest:
            return "early"
        if end - (renewed[-1] if renewed else start) < shortest:
            return "unknown"
        return "not_dispelled" if debuff.dispellable else "ran_out"

    out: list[DebuffEnd] = []
    for i, span in enumerate(spans):
        renewed = _renewed(span, refreshes.get((span.player_id, span.ability_id), ()))
        out.append(DebuffEnd(outcome(i, span, renewed), renewed[0] if renewed else None))
    return out


def _renewed(span: DebuffSpan, refreshes: Collection[int]) -> list[int]:
    """When the debuff was reapplied while it was on, in order: each stack gained and each refresh after the apply."""
    after = span.start_ms + SAME_APPLY_MS
    gained = [now.t_ms for had, now in zip(span.stacks, span.stacks[1:], strict=False) if now.n > had.n]
    return sorted(t for t in (*gained, *refreshes) if after < t <= span.end_ms)


__all__ = [
    "DISPEL_MATCH_MS",
    "SAME_CAST_MS",
    "DebuffEnd",
    "DebuffOutcome",
    "DispelRow",
    "applied_ms",
    "debuff_ends",
    "dispel_rows",
    "dispelled_spans",
    "ends_recorded",
]
