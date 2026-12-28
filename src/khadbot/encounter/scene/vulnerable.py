"""
encounter/scene/vulnerable.py

Hits on a player who already had a debuff that makes that hit worse: a soak or a tank hit taken twice where players are
meant to take turns. The debuff's ``replay`` item names the hits in ``worsens``; nothing here knows a mechanic by name
or ID.

- The hit that puts the debuff on a player, or adds its next stack, never counts itself.
- Where the mechanic's own ``debuff_stacks_gt`` rule says how many stacks are fine, the hits that build them up are the
  plan, and only a hit on a player already at that many counts.
- A hit an immunity stopped is logged as one, so it is sent as ``immune`` and is no mistake.
- A hit a soak's landing lists carries that soak's ref. No other hit is part of one, however close in time.
- The figures behind the windows below are in ``docs/encounter/replay-scene.md``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.annotate import is_hit, type_is
from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.places import samples_at, spot
from khadbot.encounter.scene.soaks import SceneSoak

VULNERABLE_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer

SELF_MS = 150  # a debuff row this soon before a hit is the hit's own: a stack it adds, or the end when it kills
KILLED_MS = 500  # a death this soon after the hit is laid to it
HIT_TYPE_IMMUNE = 10  # WCL's hitType of a hit an immunity stopped


class SceneVulnerableHit(BaseModel):
    """One hit on a player who had a debuff that makes it worse."""

    event_ref: Ref = Field(description="Evidence ref of the hit")
    t_ms: int = Field(description="ms from fight start")
    player_id: int
    at: Spot | None = Field(description="Where they were; null without a recent position")
    mechanic_id: str = Field(description="The mechanic that hit them")
    ability_id: int = Field(description="The hit")
    aura_ability_id: int = Field(description="The debuff that made it worse")
    stacks: int = Field(description="How many stacks of the debuff they had before the hit")
    immune: bool = Field(description="An immunity stopped the hit, so taking it cost nothing")
    killed: bool = Field(description="They died within half a second of it")
    soak_ref: Ref | None = Field(
        description="The soak whose landing lists this hit, by that soak's `event_ref`; null when the hit is not "
        "part of a soak's landing"
    )


@dataclass(frozen=True)
class _Debuff:
    aura: int
    hits: frozenset[int]
    fine: int  # hits taken with fewer stacks than this are the plan


def _debuffs(enc: EncounterFile) -> list[_Debuff]:
    out: list[_Debuff] = []
    for mech in enc.mechanics:
        rule = mech.failure
        fine = rule.value if rule is not None and rule.rule == "debuff_stacks_gt" and rule.value else 1
        for debuff in mech.replay.debuffs if mech.replay is not None else ():
            if debuff.worsens:
                out.append(_Debuff(debuff.ability_id, frozenset(debuff.worsens), fine))
    return out


def _had(changes: Sequence[tuple[int, int]], t: int) -> int:
    """The stacks a player had when a hit landed at ``t``, from the rows more than ``SELF_MS`` before it."""
    return next((stacks for at, stacks in reversed(changes) if at < t - SELF_MS), 0)


def build_vulnerable(src: SceneSource, soaks: Sequence[SceneSoak]) -> tuple[list[SceneVulnerableHit], list[SceneGap]]:
    """The pull's hits on players a debuff had made vulnerable, in log order, and the gap when rows were cut short."""
    debuffs = _debuffs(src.enc) if src.enc is not None else []
    if not debuffs:
        return [], []
    worsened_by: dict[int, list[_Debuff]] = defaultdict(list)
    for d in debuffs:
        for ability in d.hits:
            worsened_by[ability].append(d)
    aura_rows = type_is("applydebuff", "applydebuffstack", "removedebuff", "removedebuffstack")
    rows = (
        src.events.filter(
            pl.col("target_id").is_in(src.pull.friendly_player_ids)
            & (
                (aura_rows & pl.col("ability_id").is_in([d.aura for d in debuffs]))
                | (is_hit() & pl.col("ability_id").is_in(list(worsened_by)))
                | type_is("death")
            )
        )
        .sort("seq")
        .select(
            "seq",
            "t_ms",
            pl.col("type").cast(pl.Utf8),
            "target_id",
            "ability_id",
            "stack",
            (pl.col("hit_type").fill_null(0) == HIT_TYPE_IMMUNE)
            & (pl.col("amount").fill_null(0) + pl.col("absorbed").fill_null(0) == 0),
        )
    )
    stacks: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)  # (player, aura) -> (t_ms, stacks) changes
    deaths: dict[int, list[int]] = defaultdict(list)
    hits: list[tuple[int, int, int, int, bool]] = []
    for seq, t, kind, player, ability, stack, immune in rows.iter_rows():
        if kind == "damage":
            hits.append((seq, t, player, ability, immune))
        elif kind == "death":
            deaths[player].append(t)
            for d in debuffs:
                stacks[(player, d.aura)].append((t, 0))
        elif kind == "removedebuff":
            stacks[(player, ability)].append((t, 0))
        else:
            stacks[(player, ability)].append((t, 1 if stack is None else stack))

    found: list[tuple[Ref, int, int, int, int, int, bool]] = []
    for seq, t, player, ability, immune in hits:
        for d in worsened_by[ability]:
            had = _had(stacks[(player, d.aura)], t)
            if had >= d.fine:
                found.append((make_ref(src.pull.pull_key, "event", seq), t, player, ability, d.aura, had, immune))
    places = samples_at(src, {(player, t) for _, t, player, *_ in found})
    listed = {p.event_ref: s.event_ref for s in soaks for landing in s.landings for p in landing.players}
    out = [
        SceneVulnerableHit(
            event_ref=ref,
            t_ms=t,
            player_id=player,
            at=spot(places.get((player, t))),
            mechanic_id=src.mechanic_of[ability],
            ability_id=ability,
            aura_ability_id=aura,
            stacks=had,
            immune=immune,
            killed=not immune and any(0 <= died - t <= KILLED_MS for died in deaths.get(player, ())),
            soak_ref=listed.get(ref),
        )
        for ref, t, player, ability, aura, had, immune in found
    ]
    cut = bool(src.truncated & {"DamageTaken", "Debuffs", "Deaths"})
    return out, [SceneGap(section="vulnerable", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["VULNERABLE_VERSION", "SceneVulnerableHit", "build_vulnerable"]
