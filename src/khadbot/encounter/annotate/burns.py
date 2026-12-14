"""
encounter/annotate/burns.py

Burn-window occurrences. A window's markers are hits on players and casts by enemies of its ``ability_ids``; its
aura spans run from each apply of one of its ``aura_ids`` to that aura's remove on the same actor (buffs and debuffs,
on any actor, or only on actors with the window's ``npc_game_id``). ``phases`` keeps the markers and the spans that
start in one of them. Markers and spans whose gap is at most ``cluster_window_ms`` form one occurrence.

Annotate clusters a window without ``aura_ids`` with the other clusters (``pipeline._clusters``); windows with
``aura_ids`` go through ``span_occurrences``, which ``analysis/burn_windows.py`` calls again for their spans, since an
aura up at the pull's end, or up before it, has no row at that end.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

import polars as pl

from khadbot.encounter.annotate.frame import is_hit, type_is
from khadbot.encounter.config_files import BurnWindow
from khadbot.encounter.models import PhaseSpan

# Rows that open or extend an aura, and rows that end one. A removed stack leaves the aura up.
_AURA_OPEN = (
    "applybuff",
    "applybuffstack",
    "refreshbuff",
    "removebuffstack",
    "applydebuff",
    "applydebuffstack",
    "refreshdebuff",
    "removedebuffstack",
)
_AURA_CLOSE = ("removebuff", "removedebuff")


class Occurrence(NamedTuple):
    """One burn-window occurrence: its span and the ``seq`` of every row that marks it (markers and aura rows)."""

    start_ms: int
    end_ms: int
    seqs: list[int]


def is_burn_marker() -> pl.Expr:
    """Rows that can mark a burn window: hits on players and casts by enemies."""
    return is_hit() | (type_is("cast") & pl.col("source_friendly").not_())


def _phase_at(phases: list[PhaseSpan], t_ms: int) -> str | None:
    """The phase active at ``t_ms``: the last one started at or before it, as annotate's ``phase_id`` column is."""
    current = None
    for span in phases:
        if t_ms >= span.start_ms:
            current = span.phase_id
    return current


def aura_spans(
    frame: pl.DataFrame, aura_ids: list[int], end_ms: int, holders: set[int] | None = None
) -> list[Occurrence]:
    """
    Spans of ``aura_ids`` on any actor (or the actors in ``holders``), in start order. Rows pair by target actor,
    instance and aura ID. A span runs from an apply to its remove; another apply, a stack or a refresh while it is open
    extends it. A span still open at the pull's end (``end_ms``) ends there. A remove with nothing open starts at the
    pull's start when it is the first row of that aura on that actor (the aura was up before the pull); later, it is a
    repeated row or an apply the log left out, and adds nothing, as ``analysis/cooldowns.aura_intervals`` does without
    a duration.
    """
    rows = frame.filter(type_is(*_AURA_OPEN, *_AURA_CLOSE) & pl.col("ability_id").is_in(aura_ids))
    if holders is not None:
        rows = rows.filter(pl.col("target_id").is_in(list(holders)))
    open_at: dict[tuple[int, int | None, int], tuple[int, list[int]]] = {}
    seen: set[tuple[int, int | None, int]] = set()
    out: list[Occurrence] = []
    for seq, t, typ, target, inst, aura in (
        rows.sort("seq")
        .select("seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "target_instance", "ability_id")
        .rows()
    ):
        key = (target, inst, aura)
        if typ in _AURA_CLOSE:
            if key in open_at:
                start, seqs = open_at.pop(key)
                out.append(Occurrence(start, t, [*seqs, seq]))
            elif key not in seen:
                out.append(Occurrence(0, t, [seq]))
        elif key in open_at:
            open_at[key][1].append(seq)
        else:
            open_at[key] = (t, [seq])
        seen.add(key)
    out += [Occurrence(start, max(end_ms, start), seqs) for start, seqs in open_at.values()]
    return sorted(out)


def span_occurrences(
    frame: pl.DataFrame,
    burn: BurnWindow,
    phases: list[PhaseSpan],
    end_ms: int,
    game_ids: Mapping[int, int | None],
) -> list[Occurrence]:
    """
    The occurrences of ``burn`` in time order: its markers (each a span of one instant) and aura spans, kept by its
    ``phases``, merged while the next starts at most ``cluster_window_ms`` after the current one ends. ``game_ids``
    maps actor ID to game ID, for ``npc_game_id``; ``end_ms`` is the pull's duration.
    """
    holders = None if burn.npc_game_id is None else {a for a, g in game_ids.items() if g == burn.npc_game_id}
    pieces = aura_spans(frame, burn.aura_ids, end_ms, holders) if burn.aura_ids else []
    if burn.ability_ids:
        markers = frame.filter(is_burn_marker() & pl.col("ability_id").is_in(burn.ability_ids))
        pieces += [Occurrence(t, t, [seq]) for seq, t in markers.select("seq", "t_ms").rows()]
    if burn.phases is not None:
        pieces = [p for p in pieces if _phase_at(phases, p.start_ms) in burn.phases]
    merged: list[Occurrence] = []
    for piece in sorted(pieces):
        if merged and piece.start_ms <= merged[-1].end_ms + burn.cluster_window_ms:
            last = merged[-1]
            merged[-1] = Occurrence(last.start_ms, max(last.end_ms, piece.end_ms), last.seqs + piece.seqs)
        else:
            merged.append(Occurrence(piece.start_ms, piece.end_ms, list(piece.seqs)))
    return merged
