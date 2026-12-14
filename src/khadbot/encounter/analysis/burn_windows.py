"""
encounter/analysis/burn_windows.py

Burn-window occurrences. A window marked by ``ability_ids`` alone spans each ``burn_occurrence`` annotate tagged, from
its first marker to its last. A window with ``aura_ids`` spans what ``annotate.burns.span_occurrences`` builds, which
annotate tagged by the same call: from the first marker or aura start to the last marker or aura end, so an aura up
at the pull's end runs to it and one up before the pull starts at 0. Each span carries its window's ``stakes``.
"""

from __future__ import annotations

from collections.abc import Sequence

import polars as pl

from khadbot.encounter.annotate import Annotated
from khadbot.encounter.annotate.burns import span_occurrences
from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Actor, BurnWindowSpan, make_ref


def burn_spans(a: Annotated, enc: EncounterFile | None, actors: Sequence[Actor]) -> list[BurnWindowSpan]:
    """
    One span per burn-window occurrence in the pull, ordered by start, then burn ID and occurrence. ``enc`` is the
    view ``a`` was annotated with; ``actors`` are the report's, for a window's ``npc_game_id``.
    """
    by_aura = [b for b in enc.burn_windows if b.aura_ids] if enc else []
    stakes = {b.id: b.stakes for b in enc.burn_windows} if enc else {}
    rows = (
        a.frame.filter(
            pl.col("burn_occurrence").is_not_null() & pl.col("burn_id").is_in([b.id for b in by_aura]).not_()
        )
        .group_by("burn_id", "burn_occurrence")
        .agg(pl.col("t_ms").min().alias("start"), pl.col("t_ms").max().alias("end"))
        .rows()
    )
    if by_aura:
        game_ids = {x.actor_id: x.game_id for x in actors}
        rows += [
            (b.id, n, occ.start_ms, occ.end_ms)
            for b in by_aura
            for n, occ in enumerate(span_occurrences(a.frame, b, a.phases, a.pull.duration_ms, game_ids), start=1)
        ]
    return [
        BurnWindowSpan(
            ref=make_ref(a.pull.pull_key, "burn", burn_id, n),
            burn_id=burn_id,
            occurrence=n,
            start_ms=start,
            end_ms=end,
            stakes=stakes[burn_id],
        )
        for burn_id, n, start, end in sorted(rows, key=lambda r: (r[2], r[0], r[1]))
    ]
