"""
encounter/analysis/aggro.py

Aggro from the WCL Threat data. WCL Threat events carry no threat values: an NPC's melee swing names
the player it is attacking, and a taunt shows as the taunt debuff landing on the NPC.

``aggro_bands`` turns those into spans of "this NPC instance was on this player": a band starts at a
swing or taunt on a new player and ends at the next switch, the NPC's death, ``AGGRO_QUIET_MS`` without
a swing or taunt, or the pull end. Merged per NPC actor and player, this rule reproduces WCL's own
threat table on the reference pull (see docs/wcl/report-data.md). ``aggro_summaries`` is the digest view;
``boss_bands`` and ``boss_taunts`` are what the dashboard draws, over the same bosses.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Sequence

import polars as pl

from khadbot.encounter.annotate import Annotated, aggro_events, type_is
from khadbot.encounter.models import Actor, AggroBand, AggroSummary, AggroTarget, AggroTaunt

AGGRO_TARGET_CAP = 3

# A band with no swing or taunt for this long ends at its last event (the NPC stopped attacking).
# 20 s matches WCL's bands best on the reference pull: shorter splits real bands, longer joins
# separate ones across a phase where the boss is away.
AGGRO_QUIET_MS = 20_000


def _by_count(counts: Counter[str]) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def _npc_bands(
    npc: int, inst: int | None, events: list[tuple[int, int, str, int | None]], quiet_ms: int, duration_ms: int
) -> list[AggroBand]:
    """Bands for one NPC instance from its (seq, t_ms, kind, player) events in order."""
    spans: list[tuple[int, int, int, str, int, int]] = []  # (player, start, end, how, swings, seq)
    holder: int | None = None
    start = last = swings = first = 0
    how = "melee"
    for seq, t, kind, player in events:
        if holder is not None and t - last > quiet_ms:  # went quiet: ends at its last swing or taunt
            spans.append((holder, start, last, how, swings, first))
            holder = None
        if kind == "death":
            if holder is not None:
                spans.append((holder, start, t, how, swings, first))
            holder = None
            continue
        if holder is not None and player != holder:
            spans.append((holder, start, t, how, swings, first))
            holder = None
        if holder is None:
            holder, start, how, swings, first = player, t, kind, 0, seq
        swings += kind == "melee"
        last = t
    if holder is not None:
        end = duration_ms if duration_ms - last <= quiet_ms else last
        spans.append((holder, start, end, how, swings, first))
    return [
        AggroBand(npc_id=npc, npc_instance=inst, player_id=p, start_ms=s, end_ms=e, start=h, swings=n, seq=q)  # type: ignore[arg-type]
        for p, s, e, h, n, q in spans
    ]


def aggro_bands(a: Annotated, quiet_ms: int = AGGRO_QUIET_MS) -> list[AggroBand]:
    """Every aggro band in the pull, per NPC instance, in start order."""
    return bands_of(aggro_events(a.frame).iter_rows(), a.pull.duration_ms, quiet_ms)


def bands_of(rows: Iterable[tuple], duration_ms: int, quiet_ms: int = AGGRO_QUIET_MS) -> list[AggroBand]:
    """``aggro_bands`` of ``aggro_events`` rows the caller already has."""
    by_npc: dict[tuple[int, int | None], list[tuple[int, int, str, int | None]]] = {}
    for seq, t, npc, inst, player, kind in rows:
        by_npc.setdefault((npc, inst), []).append((seq, t, kind, player))
    out = [b for (npc, inst), ev in by_npc.items() for b in _npc_bands(npc, inst, ev, quiet_ms, duration_ms)]
    return sorted(out, key=lambda b: (b.start_ms, b.npc_id, b.npc_instance or 0))


def boss_bands(a: Annotated, actors: Sequence[Actor]) -> list[AggroBand]:
    """The bands of the bosses that swung at a player: the NPCs ``aggro_summaries`` reports, span by span."""
    bands = aggro_bands(a)
    held = {x.actor_id for x in actors if x.kind == "boss"} & {b.npc_id for b in bands if b.swings}
    return [b for b in bands if b.npc_id in held]


def boss_taunts(a: Annotated, npc_ids: Collection[int]) -> list[AggroTaunt]:
    """Every taunt that landed on one of ``npc_ids``, in log order."""
    return [
        AggroTaunt(npc_id=npc, npc_instance=inst, player_id=player, t_ms=t, seq=seq)
        for seq, t, npc, inst, player, kind in aggro_events(a.frame).iter_rows()
        if kind == "taunt" and npc in npc_ids
    ]


def aggro_holder(bands: list[AggroBand], npc_ids: set[int], t_ms: int, instance: int | None = None) -> int | None:
    """The player one of ``npc_ids`` (optionally one instance) was attacking at ``t_ms``; None if none was."""
    held = [
        b
        for b in bands
        if b.npc_id in npc_ids and (instance is None or b.npc_instance == instance) and b.start_ms <= t_ms < b.end_ms
    ]
    return max(held, key=lambda b: b.start_ms).player_id if held else None


def aggro_summaries(a: Annotated, actors: list[Actor]) -> list[AggroSummary]:
    """One summary per boss NPC that swung at a friendly target, in actor order; [] without Threat data."""
    threat = a.frame.filter(pl.col("data_type").cast(pl.Utf8) == "Threat")
    if threat.is_empty():
        return []
    names = {x.actor_id: x.name for x in actors}
    swings = threat.filter(type_is("cast") & ~pl.col("source_friendly") & pl.col("target_friendly"))
    taunts = threat.filter(type_is("applydebuff") & pl.col("source_friendly") & ~pl.col("target_friendly"))
    out = []
    for boss in sorted((x for x in actors if x.kind == "boss"), key=lambda x: x.actor_id):
        targets = swings.filter(pl.col("source_id") == boss.actor_id)["target_id"].to_list()
        if not targets:
            continue
        counts = Counter(names.get(t, f"actor-{t}") for t in targets)
        tauntees = taunts.filter(pl.col("target_id") == boss.actor_id)["source_id"].to_list()
        out.append(
            AggroSummary(
                npc=boss.name,
                swings=len(targets),
                targets=[
                    AggroTarget(name=name, swings=n, share_pct=round(n / len(targets) * 100, 1))
                    for name, n in _by_count(counts)[:AGGRO_TARGET_CAP]
                ],
                taunts=dict(_by_count(Counter(names.get(s, f"actor-{s}") for s in tauntees))),
            )
        )
    return out
