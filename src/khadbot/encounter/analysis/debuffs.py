"""
encounter/analysis/debuffs.py

Each application of a debuff on a player, from its apply to its removal, with its stack count over time. The positions
route serves these for the encounter file's debuffs and the replay's scene reads them, so the two agree on every span
and count.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import NamedTuple

import polars as pl

_ROW_TYPES = ["applydebuff", "applydebuffstack", "removedebuffstack", "removedebuff"]


class Stack(NamedTuple):
    """The count from ``t_ms`` on, and the row that set it."""

    t_ms: int
    n: int
    seq: int


@dataclass
class DebuffSpan:
    """One application on one player. ``start_ms`` is 0 for a debuff already up when the pull began."""

    player_id: int
    ability_id: int
    start_ms: int
    end_ms: int  # the pull's end when it was never removed
    end_seq: int | None  # the removal row; None when it was never removed
    stacks: list[Stack] = field(default_factory=list)  # at the apply and at each change, in time order


def debuff_spans(
    events: pl.DataFrame, players: Collection[int], ability_ids: Collection[int], end_ms: int
) -> list[DebuffSpan]:
    """
    The spans of ``ability_ids`` on ``players``, by player, then start, then ability. An apply opens one, a stack row
    (gained or lost) records the new count, a removal closes it; one still open at the end of the pull ends with it. A
    removal with nothing open starts at 0 when it is the first row of that debuff on that player (it was up when the
    pull began); later it is a repeated row (the log carries some removals twice) or an apply the log left out, and
    adds nothing. A lost stack with nothing open adds nothing either.

    The log gives no count on an apply, so a debuff applied with several stacks reads as 1 until its first change.
    """
    if not ability_ids or not players:
        return []
    rows = events.filter(
        pl.col("type").is_in(_ROW_TYPES)
        & pl.col("ability_id").is_in(list(ability_ids))
        & pl.col("target_id").is_in(list(players))
    ).sort("t_ms", "seq")
    open_: dict[tuple[int, int], DebuffSpan] = {}
    seen: set[tuple[int, int]] = set()
    done: list[DebuffSpan] = []
    for seq, t, kind, player, ability, stack in rows.select(
        "seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "ability_id", "stack"
    ).iter_rows():
        key = (player, ability)
        now = Stack(t, stack or 1, seq)
        if kind == "applydebuff":
            open_.setdefault(key, DebuffSpan(player, ability, t, end_ms, None, [now]))
        elif kind == "applydebuffstack":
            open_.setdefault(key, DebuffSpan(player, ability, t, end_ms, None)).stacks.append(now)
        elif kind == "removedebuffstack":
            if (span := open_.get(key)) is None:
                continue  # not seen: a removal after it may still be of a debuff up since the pull began
            span.stacks.append(now)
        else:
            ended = open_.pop(key, None)
            if ended is None and key not in seen:
                ended = DebuffSpan(player, ability, 0, end_ms, None, [Stack(0, 1, seq)])
            if ended is not None:
                ended.end_ms, ended.end_seq = t, seq
                done.append(ended)
        seen.add(key)
    done.extend(open_.values())
    return sorted(done, key=lambda s: (s.player_id, s.start_ms, s.ability_id))


__all__ = ["DebuffSpan", "Stack", "debuff_spans"]
