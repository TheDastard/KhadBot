"""
encounter/analysis/tank_text.py

Words who held a pull's bosses and what the swap mechanics did (``tank_hits``) and defines the models it is served as.
Like a pull's story, each sentence is parts with the refs it rests on (``story_text``), and its numbers are served
beside it.

Every player here is one who held a boss in the log; nobody is called a tank from their class or spec. A hit past the
limit is told with what the log shows around it, and who should have taunted is never said.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.cause_limits import DEFAULT_TANK_LIMITS, TankLimits
from khadbot.encounter.analysis.story_text import Sentence, StoryPart, count, player, say, seconds_of, time
from khadbot.encounter.analysis.tank_hits import Moment, Step, TankFacts, TankHit, TankRule
from khadbot.encounter.models import Ref, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

_LINES = 2  # further rules, and bosses, told under the opening sentence

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class TankHolder(BaseModel):
    """One player against one boss over the whole pull."""

    player: str
    player_id: int
    swings: int = Field(description="The boss's melee swing attempts at them")
    taunts: int = Field(description="Their taunts that landed on it")


class TankBoss(BaseModel):
    """A boss that swung at a player, and who held it. The counts are the digest's aggro summary."""

    npc_id: int
    npc: str
    swings: int
    holders: list[TankHolder] = Field(description="Most swings first")


class TankRuleAnswer(BaseModel):
    """A stacks rule that falls on whoever holds a boss. The names route has its fix line."""

    mechanic_id: str
    name: str
    limit: int = Field(description="The stacks the encounter file allows")
    hits: int = Field(description="Applications before the wipe was decided")
    past: int = Field(description="Those that took the player past the limit")


class TankDefensiveUp(BaseModel):
    ref: Ref
    spell_id: int
    name: str
    caster: str


class TankHitAnswer(BaseModel):
    """One application of a swap mechanic to one player."""

    ref: Ref
    mechanic_id: str
    name: str
    t_ms: int = Field(description="ms from fight start")
    player: str
    player_id: int
    stacks: int = Field(description="What they had once it landed")
    past: bool
    after_wipe: bool
    npc_id: int | None = Field(description="A boss they held as it landed; null when they held none")
    up: list[TankDefensiveUp] = Field(description="Their personals, and externals on them, running as it landed")


class TankStep(BaseModel):
    t_ms: int
    ref: Ref
    words: Sentence


class TankMoment(BaseModel):
    """A hit past the limit and what the log shows from the player's hit before it."""

    ref: Ref = Field(description="The hit's")
    mechanic_id: str
    t_ms: int
    player_id: int
    answer: Sentence
    steps: list[TankStep] = Field(description="In time order")
    note: Sentence | None = Field(description="That no other player's taunt landed between the two hits")


class PullTanks(BaseModel):
    """Who held the bosses, and what that meant for the hits that swap tanks."""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    has_encounter_file: bool
    threat_read: bool = Field(description="The log shows a boss swinging at or taunted by a player")
    limits: TankLimits = Field(description="The numbers this answer was worked out with")
    answer: Sentence = Field(description="The sentence the page opens with")
    detail: list[Sentence]
    bosses: list[TankBoss] = Field(description="Most swings first")
    rules: list[TankRuleAnswer] = Field(description="Most hits past the limit first")
    hits: list[TankHitAnswer] = Field(description="In time order")
    moments: list[TankMoment] = Field(description="In time order")


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------


def _stacks(n: int) -> list[str | StoryPart]:
    return [count(n, "stack")]


class _Words:
    def __init__(self, r: PullRecords, found: TankFacts) -> None:
        self.r, self.found = r, found
        self.pull = make_ref(r.pull.pull_key, "pull")
        self.names = {a.actor_id: a.name for a in r.actors}
        self.rule = {t.mechanic.id: t for t in found.rules}

    # -- pieces -----------------------------------------------------------------

    def name(self, actor_id: int) -> str:
        return self.names.get(actor_id, f"actor-{actor_id}")

    def who(self, actor_id: int) -> StoryPart:
        return player(actor_id, self.name(actor_id))

    # -- the bosses -------------------------------------------------------------

    def bosses(self) -> list[TankBoss]:
        swings: dict[int, Counter[int]] = {}
        taunts: dict[int, Counter[int]] = {}
        for b in self.found.bands:
            swings.setdefault(b.npc_id, Counter())[b.player_id] += b.swings
        for t in self.found.taunts:
            taunts.setdefault(t.npc_id, Counter())[t.player_id] += 1
        out = []
        for npc, by_player in swings.items():
            landed = taunts.get(npc, Counter())
            holders = [
                TankHolder(player=self.name(p), player_id=p, swings=by_player[p], taunts=landed[p])
                for p in set(by_player) | set(landed)
                if by_player[p] or landed[p]
            ]
            holders.sort(key=lambda h: (-h.swings, -h.taunts, h.player))
            out.append(TankBoss(npc_id=npc, npc=self.name(npc), swings=by_player.total(), holders=holders))
        out.sort(key=lambda b: (-b.swings, b.npc))
        return out

    def held(self, boss: TankBoss) -> Sentence:
        swung = [h for h in boss.holders if h.swings]
        first = swung[0]
        refs = [self.pull]
        if len(swung) == 1:
            who = self.who(first.player_id)
            if boss.swings == 1:
                return say(refs, who, f" took {boss.npc}'s only swing.")
            return say(refs, who, " took all ", count(boss.swings), f" of {boss.npc}'s swings.")
        second = swung[1]
        most = [self.who(first.player_id), " took ", count(first.swings), " of ", f"{boss.npc}'s "]
        return say(
            refs,
            most,
            count(boss.swings, "swing"),
            " and ",
            self.who(second.player_id),
            " took ",
            count(second.swings),
            ".",
        )

    # -- the pull ---------------------------------------------------------------

    def judged(self, t: TankRule) -> Sentence:
        refs = [h.ref for h in self.found.hits if h.mechanic_id == t.mechanic.id and not h.after_wipe] or [self.pull]
        name = t.mechanic.name
        if t.limit == 1:
            if t.past:
                was = [count(t.past), " of ", count(t.hits), f" {name} landed on a player who still had it."]
                return say(refs, was)
            if t.hits == 1:
                return say(refs, f"{name} landed once, on a player who did not already have it.")
            return say(refs, "None of ", count(t.hits), f" {name} landed on a player who still had it.")
        if t.past:
            return say(
                refs, count(t.past), " of ", count(t.hits), f" {name} took a player past ", _stacks(t.limit), "."
            )
        return say(refs, f"{name} took no player past ", _stacks(t.limit), ".")

    def rules(self) -> list[TankRule]:
        return sorted((t for t in self.found.rules if t.hits), key=lambda t: (-t.past, -t.hits, t.mechanic.name))

    def answer(self, bosses: Sequence[TankBoss]) -> Sentence:
        if not bosses:
            return say([self.pull], "The log shows no boss swinging at a player, so who held one isn't known.")
        if rules := self.rules():
            return self.judged(rules[0])
        return self.held(bosses[0])

    def detail(self, bosses: Sequence[TankBoss]) -> list[Sentence]:
        if not bosses:
            return []
        rules = self.rules()
        out = [self.judged(t) for t in rules[1 : 1 + _LINES]]
        if past := [h.ref for h in self.found.hits if h.past and not h.after_wipe]:
            out.append(say(past, "A hit past the limit is a failure charged to no one."))
        out += [self.held(b) for b in bosses[0 if rules else 1 :][:_LINES]]
        if not rules:
            out.append(say([self.pull], "No swap mechanic is known for who held a boss in this pull."))
        return out

    # -- hits -------------------------------------------------------------------

    def hit(self, h: TankHit) -> TankHitAnswer:
        return TankHitAnswer(
            ref=h.ref,
            mechanic_id=h.mechanic_id,
            name=h.name,
            t_ms=h.t_ms,
            player=self.name(h.player_id),
            player_id=h.player_id,
            stacks=h.stacks,
            past=h.past,
            after_wipe=h.after_wipe,
            npc_id=h.npc_id,
            up=[TankDefensiveUp(ref=d.ref, spell_id=d.spell_id, name=d.name, caster=d.caster) for d in h.up],
        )

    def step(self, m: Moment, s: Step) -> TankStep:
        name = m.hit.name
        boss = self.name(s.npc_id) if s.npc_id is not None else "the boss"
        refs = [s.ref]
        match s.kind:
            case "hit":
                words = say(refs, self.who(s.player_id), f" took {name} and had ", _stacks(s.stacks), ".")
            case "taunt":
                words = say(refs, self.who(s.player_id), f" taunted {boss}.")
            case "retaunt":
                words = say(refs, self.who(s.player_id), f" taunted {boss} back.")
            case "back":
                words = say(refs, f"{boss} turned back to ", self.who(s.player_id), ".")
            case "again":
                words = say(refs, f"{name} landed on ", self.who(s.player_id), " again, for ", _stacks(s.stacks), ".")
            case "after":
                gap = seconds_of(s.t_ms - m.hit.t_ms)
                words = say(refs, self.who(s.player_id), f" taunted {boss} ", gap, " after it.")
        return TankStep(t_ms=s.t_ms, ref=s.ref, words=words)

    def moment(self, m: Moment) -> TankMoment:
        h = m.hit
        limit = self.rule[h.mechanic_id].limit
        refs = [h.ref, m.steps[0].ref]
        opening = [time(h.t_ms), " · ", self.who(h.player_id)]
        answer = (
            say(refs, opening, f" still had {h.name} when the next one landed.")
            if limit == 1
            else say(refs, opening, " went to ", _stacks(h.stacks), f" of {h.name}, past ", count(limit), ".")
        )
        note = None
        if h.npc_id is not None and not any(s.kind == "taunt" for s in m.steps):
            note = say(refs, f"No other player's taunt landed on {self.name(h.npc_id)} between the two.")
        return TankMoment(
            ref=h.ref,
            mechanic_id=h.mechanic_id,
            t_ms=h.t_ms,
            player_id=h.player_id,
            answer=answer,
            steps=[self.step(m, s) for s in m.steps],
            note=note,
        )


def pull_tanks(r: PullRecords, found: TankFacts, *, limits: TankLimits = DEFAULT_TANK_LIMITS) -> PullTanks:
    """
    ``found`` in words.

    Args:
        r: The pull's records.
        found: ``tank_hits.tank_facts``.
        limits: The limits ``found`` was read with, served beside the answer.
    """
    words = _Words(r, found)
    bosses = words.bosses()
    return PullTanks(
        pull_key=r.pull.pull_key,
        outcome="kill" if r.pull.kill else "wipe",
        has_encounter_file=r.enc is not None,
        threat_read=bool(bosses),
        limits=limits,
        answer=words.answer(bosses),
        detail=words.detail(bosses),
        bosses=bosses,
        rules=[
            TankRuleAnswer(mechanic_id=t.mechanic.id, name=t.mechanic.name, limit=t.limit, hits=t.hits, past=t.past)
            for t in words.rules()
        ],
        hits=[words.hit(h) for h in found.hits],
        moments=[words.moment(m) for m in found.moments],
    )


__all__ = [
    "PullTanks",
    "TankBoss",
    "TankDefensiveUp",
    "TankHitAnswer",
    "TankHolder",
    "TankMoment",
    "TankRuleAnswer",
    "TankStep",
    "pull_tanks",
]
