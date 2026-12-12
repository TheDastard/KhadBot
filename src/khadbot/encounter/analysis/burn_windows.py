"""
encounter/analysis/burn_windows.py

Burn-window occurrences: the span of each ``burn_occurrence`` annotate tagged, from its first marker to its last.
"""

from __future__ import annotations

import polars as pl

from khadbot.encounter.annotate import Annotated
from khadbot.encounter.models import BurnWindowSpan, make_ref


def burn_spans(a: Annotated) -> list[BurnWindowSpan]:
    """One span per burn-window occurrence in the pull, ordered by start, then burn ID and occurrence."""
    rows = (
        a.frame.filter(pl.col("burn_occurrence").is_not_null())
        .group_by("burn_id", "burn_occurrence")
        .agg(pl.col("t_ms").min().alias("start"), pl.col("t_ms").max().alias("end"))
        .sort("start", "burn_id", "burn_occurrence")
    )
    return [
        BurnWindowSpan(
            ref=make_ref(a.pull.pull_key, "burn", burn_id, n),
            burn_id=burn_id,
            occurrence=n,
            start_ms=start,
            end_ms=end,
        )
        for burn_id, n, start, end in rows.rows()
    ]
