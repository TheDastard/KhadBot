"""
encounter/analysis/tank_hits.py

Who held each boss, and what that means for the hits that swap tanks: each application of a stacks rule that lands on
whoever holds a boss, whether it took the player past the limit, which defensives of theirs were up, and for one that
did, what happened from the hit before it. No player's role is read or guessed: a player is one who held a boss. The
spans come from the Threat data (``aggro.boss_bands``), the applications from ``occurrences.mechanic_occurrences``;
words are ``tank_text``'s. Worked out when asked and stored nowhere.

The rules and what they can't tell are in docs/encounter/burns-and-tanks.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from khadbot.encounter.analysis.cause_limits import DEFAULT_TANK_LIMITS, TankLimits
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.occurrences import MechanicOccurrence
from khadbot.encounter.config_files import CooldownRegistry, Mechanic
from khadbot.encounter.models import AggroBand, AggroTaunt, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

STACKS_RULE = "debuff_stacks_gt"

# A step of how a player came to be past a limit.
StepKind = Literal["hit", "taunt", "retaunt", "back", "again", "after"]


@dataclass(frozen=True)
class Defensive:
    """A personal cast by a player, or an external cast on them, while its effect lasted."""

    ref: str
    spell_id: int
    name: str
    caster: str
    on: int  # the player it protected
    t_ms: int
    end_ms: int


@dataclass(frozen=True)
class TankHit:
    """One application of a tank swap mechanic to one player."""

    ref: str  # the event row
    mechanic_id: str
    name: str
    t_ms: int
    player_id: int
    stacks: int  # what the player had once it landed
    past: bool  # more than the rule allows
    after_wipe: bool
    npc_id: int | None  # a boss they held as it landed
    up: tuple[Defensive, ...]


@dataclass(frozen=True)
class TankRule:
    mechanic: Mechanic
    limit: int
    hits: int  # before the wipe was decided
    past: int


@dataclass(frozen=True)
class Step:
    kind: StepKind
    t_ms: int
    player_id: int
    ref: str
    npc_id: int | None = None
    stacks: int = 0


@dataclass(frozen=True)
class Moment:
    """A hit past the limit, and the steps from that player's hit before it."""

    hit: TankHit
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class TankFacts:
    bands: tuple[AggroBand, ...]
    taunts: tuple[AggroTaunt, ...]
    rules: tuple[TankRule, ...]
    hits: tuple[TankHit, ...]  # in time order, those after the wipe among them
    moments: tuple[Moment, ...]  # every hit past the limit before the wipe, in time order


def stacks_mechanics(r: PullRecords) -> dict[str, Mechanic]:
    """The encounter file's mechanics judged by how many stacks a player has, by ID."""
    if r.enc is None:
        return {}
    return {m.id: m for m in r.enc.mechanics if m.failure is not None and m.failure.rule == STACKS_RULE}


def defensives_up(r: PullRecords, registry: CooldownRegistry) -> list[Defensive]:
    """Every personal and external defensive cast with a known end, on the player it protected."""
    spans = cast_spans(r.annotated, [registry], r.actors)
    ids = {a.name: a.actor_id for a in r.actors if a.actor_id in set(r.pull.friendly_player_ids)}
    out = []
    for c in r.cooldowns:
        span = spans.get(c.ref)
        if c.category != "defensive" or span is None or span.end_ms is None:
            continue
        on = span.caster_id if span.target == "personal" else ids.get(span.recipient or "")
        if span.target in ("personal", "external") and on is not None:
            out.append(Defensive(c.ref, c.spell_id, c.spell_name, c.caster, on, c.t_ms, span.end_ms))
    return out


def _holds(bands: Sequence[AggroBand], player_id: int, t_ms: int) -> AggroBand | None:
    """The latest band in which the player held a boss at ``t_ms``."""
    held = [b for b in bands if b.player_id == player_id and b.start_ms <= t_ms <= b.end_ms]
    return max(held, key=lambda b: b.start_ms) if held else None


def _steps(
    hit: TankHit,
    before: TankHit,
    bands: Sequence[AggroBand],
    taunts: Sequence[AggroTaunt],
    key: str,
) -> tuple[Step, ...]:
    """From the player's hit before to this one: who took the boss, when it came back, and who took it after."""
    npc = hit.npc_id
    others = [t for t in taunts if t.npc_id == npc and t.player_id != hit.player_id]
    out = [Step("hit", before.t_ms, hit.player_id, before.ref, npc, before.stacks)]
    took = next((t for t in others if before.t_ms <= t.t_ms < hit.t_ms), None)
    if took is not None:
        out.append(Step("taunt", took.t_ms, took.player_id, make_ref(key, "event", took.seq), npc))
    since = before.t_ms if took is None else took.t_ms
    back = [b for b in bands if b.npc_id == npc and b.player_id == hit.player_id and since < b.start_ms <= hit.t_ms]
    if back:
        b = max(back, key=lambda b: b.start_ms)
        kind: StepKind = "retaunt" if b.start == "taunt" else "back"
        out.append(Step(kind, b.start_ms, hit.player_id, make_ref(key, "event", b.seq), npc))
    out.append(Step("again", hit.t_ms, hit.player_id, hit.ref, npc, hit.stacks))
    then = next((t for t in others if t.t_ms > hit.t_ms), None)
    if then is not None:
        out.append(Step("after", then.t_ms, then.player_id, make_ref(key, "event", then.seq), npc))
    return tuple(out)


def tank_facts(
    r: PullRecords,
    bands: Sequence[AggroBand],
    taunts: Sequence[AggroTaunt],
    occurrences: Sequence[MechanicOccurrence],
    defensives: Sequence[Defensive],
    *,
    limits: TankLimits = DEFAULT_TANK_LIMITS,
) -> TankFacts:
    """
    Who held the bosses and what the swap mechanics did.

    A stacks rule is the tanks' when at least ``limits.holder_share`` of the players it was put on held a boss at that
    moment; the others are the raid's to deal with and are left to the Mechanics page.

    Args:
        r: The pull's records.
        bands: ``aggro.boss_bands``.
        taunts: ``aggro.boss_taunts`` on the same bosses.
        occurrences: ``mechanic_occurrences`` of ``stacks_mechanics``.
        defensives: ``defensives_up``.
        limits: What makes a stacks rule the tanks'.
    """
    mechanics = stacks_mechanics(r)
    key = r.pull.pull_key
    cutoff = r.digest.cutoff_ms
    rules, hits = [], []
    for mechanic_id, m in mechanics.items():
        rule = m.failure
        assert rule is not None
        limit = int(rule.value or 0)
        applied = [
            (o, p) for o in occurrences if o.mechanic_id == mechanic_id and o.part == "judged" for p in o.players
        ]
        held = [_holds(bands, p.actor_id, o.t_ms) for o, p in applied]
        if not applied or sum(b is not None for b in held) / len(applied) < limits.holder_share:
            continue
        found = []
        for (o, p), band in zip(applied, held, strict=True):
            stacks = int(p.measured or 1)
            found.append(
                TankHit(
                    ref=make_ref(key, "event", o.seq),
                    mechanic_id=mechanic_id,
                    name=m.name,
                    t_ms=o.t_ms,
                    player_id=p.actor_id,
                    stacks=stacks,
                    past=stacks > limit,
                    after_wipe=cutoff is not None and o.t_ms > cutoff,
                    npc_id=band.npc_id if band else None,
                    up=tuple(d for d in defensives if d.on == p.actor_id and d.t_ms <= o.t_ms <= d.end_ms),
                )
            )
        counted = [h for h in found if not h.after_wipe]
        rules.append(TankRule(m, limit, len(counted), sum(h.past for h in counted)))
        hits += found
    hits.sort(key=lambda h: (h.t_ms, h.mechanic_id, h.player_id))
    moments = []
    for h in hits:
        if not h.past or h.after_wipe:
            continue
        earlier = [x for x in hits if x.mechanic_id == h.mechanic_id and x.player_id == h.player_id and x.t_ms < h.t_ms]
        if earlier:
            moments.append(Moment(h, _steps(h, earlier[-1], bands, taunts, key)))
    return TankFacts(tuple(bands), tuple(taunts), tuple(rules), tuple(hits), tuple(moments))


__all__ = [
    "STACKS_RULE",
    "Defensive",
    "Moment",
    "Step",
    "StepKind",
    "TankFacts",
    "TankHit",
    "TankRule",
    "defensives_up",
    "stacks_mechanics",
    "tank_facts",
]
