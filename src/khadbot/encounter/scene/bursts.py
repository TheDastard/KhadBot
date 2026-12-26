"""
encounter/scene/bursts.py

Raid bursts: one spell hitting most of the living raid at nearly the same moment, and where it came from.

- Hits of one spell from one source within ``WINDOW_MS`` are a volley. A volley on ``RAID_SHARE`` of the living players,
  and at least ``MIN_PLAYERS``, is raid-wide.
- Damage over time gives one burst. A player's own debuff of the same spell ID makes later hits ticks, which are left
  out. What pulses the raid with no debuff shows as a steady beat: the volleys on it are the first one's ``pulses``.
- Where it came from is, in this order: the caster of a cast of the spell that finished as it hit; whatever set it off,
  a debuff that ended on a player or an NPC that died, when the pull shows that link (``_link``); the source the log
  names. The log often names the boss for damage a player set off, so a spell known to be set off by something never
  falls back to the logged source. No spell is known here by its ID: the link is found in each pull.
- Two debuffs that ended at once are both named when the hits say both went off, and neither otherwise.

The figures behind the limits below are in ``docs/encounter/replay-scene.md``.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from operator import itemgetter
from typing import Any, Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.annotate import type_is
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot, Unit

BURSTS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

WINDOW_MS = 100  # hits of one volley land this close to its first
RAID_SHARE = 2 / 3  # of the living players
MIN_PLAYERS = 5  # late in a wipe two thirds of the living is no raid
APPLY_SLACK_MS = 100  # a hit this close to its debuff's application is the application's, not a tick

BEAT_MAX_MS = 5_200  # the longest beat of a pulse; repeated casts are further apart
BEAT_SLACK_MS = 50
BEAT_SHARE = 0.6  # of a spell's volleys with another one beat later, for it to have a beat

END_BEFORE_MS = 100  # what set a volley off ended at most this long before its first hit
END_AFTER_MS = 50  # or, by the order of the log's rows, this long after its last
LINK_SHARE = 0.8  # how often a spell and what sets it off must go together in the pull
LINK_VOLLEYS = 3  # raid-wide volleys before a link rests on timing alone
_SETS_OFF = frozenset({"explode", "scream", "wave"})  # authored outcomes that can hit the raid

SPOT_MAX_AGE_MS = 1_000

BurstSource = Literal["boss", "add", "player", "unknown"]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class SceneBurst(BaseModel):
    """One hit on most of the raid."""

    event_ref: Ref = Field(description="Evidence ref of its first hit")
    t_ms: int = Field(description="ms from fight start")
    ability_id: int = Field(description="The damage's ability, often not the cast's")
    mechanic_id: str | None = Field(description="The encounter file's mechanic that lists the ability")
    hit: list[int] = Field(description="Actor IDs of the players hit, ascending")
    damage: int = Field(description="Damage of this hit on all of them, with what shields absorbed; no later ticks")
    pulses: int = Field(
        description="How many raid-wide hits on a steady beat it stands for, itself included; 1 for a single hit. "
        "Ticks of a debuff on the players aren't counted"
    )
    until_ms: int = Field(description="The last of those pulses, ms from fight start; `t_ms` for a single hit")
    source: BurstSource = Field(
        description="Where it came from. `player`: a debuff ended on them as it hit, which set it off or marked them "
        "for it; `add`: an NPC that isn't a boss, also one whose death set it off; `unknown`: the log doesn't settle it"
    )
    sources: list[Unit] = Field(
        description="Who that is. Several when several debuffs or deaths set it off in the same moment; empty for "
        "`unknown`"
    )
    at: Spot | None = Field(
        description="Where the one source stood as it hit; null for several, for `unknown` and without a recent position"
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


_Aura = tuple[int, int, int | None, int]  # the player carrying it, its ability, its source and the source's instance


@dataclass
class _Volley:
    """The hits of one spell from one source within ``WINDOW_MS``."""

    ability: int
    source: int | None
    instance: int
    t: int
    last: int
    seq: int
    damage: int
    hits: Counter[int]  # how often it hit each player; empty for fewer than ``MIN_PLAYERS`` hits
    raid: bool = False
    pulses: int = 1
    until: int = 0

    @property
    def goes(self) -> int:
        """How many times it went off: one hits a player once."""
        return max(self.hits.values())


_READ = (  # everything but the hits
    *("applydebuff", "applydebuffstack", "refreshdebuff", "removedebuff"),
    *("death", "cast", "begincast", "resurrect"),
)
_COLUMNS = (
    *("seq", "t_ms", "data_type", "type", "ability_id", "source_id", "source_instance", "target_id"),
    *("target_instance", "source_friendly", "target_friendly", "amount", "absorbed"),
)


def _split(src: SceneSource) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Enemy hits on the pull's players, and the other rows read here. The full table is read once: it is wide."""
    kind = pl.col("type")
    rows = src.events.lazy().select(_COLUMNS)
    hits = rows.filter(
        (kind == "damage")
        & pl.col("target_friendly")
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & pl.col("ability_id").is_not_null()
        & ~pl.col("source_friendly").fill_null(False)
    )
    enemy_hits, others = pl.collect_all([hits, rows.filter(kind.is_in(_READ))])  # both at once
    return enemy_hits, others


def _hits(hits: pl.DataFrame) -> pl.DataFrame:
    """``hits`` by ability and source, in time order. Spells that can't be raid-wide are out."""
    # A volley touches at most two of these spans, so one of them holds half of it.
    span = pl.col("t_ms") // WINDOW_MS
    spans = hits.group_by("ability_id", span).agg(pl.col("target_id").n_unique().alias("players"))
    wide = spans.filter(pl.col("players") >= (MIN_PLAYERS + 1) // 2)["ability_id"].unique().to_list()
    return (
        hits.filter(pl.col("ability_id").is_in(wide))
        .select(
            "ability_id",
            "source_id",
            pl.col("source_instance").fill_null(1),  # a missing one reads as 1
            "t_ms",
            "seq",
            "target_id",
            (pl.col("amount").fill_null(0) + pl.col("absorbed").fill_null(0)).alias("damage"),
        )
        .sort("ability_id", "source_id", "source_instance", "t_ms", "seq")
    )


def _without_ticks(src: SceneSource, hits: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """
    ``hits`` without the ticks of debuffs. WCL logs a tick under its debuff's own ID, so a hit is one when the player has
    carried that debuff since before it, was already hit since, and took no new stack of it just now. Two adds can each
    leave their own on a player, so a debuff is its source's.
    """
    rows = events.filter(
        type_is("applydebuff", "applydebuffstack", "refreshdebuff", "removedebuff")
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & pl.col("ability_id").is_in(hits["ability_id"].unique().to_list())
    ).select(
        "seq",
        "target_id",
        "ability_id",
        "source_id",
        pl.col("source_instance").fill_null(1),
        "t_ms",
        pl.col("type").cast(pl.Utf8),
    )
    held: dict[_Aura, list[tuple[int, int | None]]] = defaultdict(list)  # from and until
    stacked: dict[_Aura, list[int]] = defaultdict(list)
    for _, player, ability, source, instance, t, kind in sorted(rows.rows(), key=itemgetter(0)):
        carrier: _Aura = (player, ability, source, instance)
        spans = held[carrier]
        if kind == "removedebuff":
            if spans and spans[-1][1] is None:
                spans[-1] = (spans[-1][0], t)
            elif not spans:
                spans.append((0, t))  # on the player as the pull began
            continue
        stacked[carrier].append(t)
        if not spans or spans[-1][1] is not None:
            spans.append((t, None))
    ticking = {ability for _, ability, _, _ in held}
    maybe = hits.filter(pl.col("ability_id").is_in(list(ticking)))
    ticks: list[int] = []
    last: dict[_Aura, int] = {}
    for player, ability, source, instance, t, seq in maybe.select(
        "target_id", "ability_id", "source_id", "source_instance", "t_ms", "seq"
    ).iter_rows():
        key = (player, ability, source, instance)
        before = last.get(key)
        last[key] = t
        carried = held.get(key)
        if carried is None or before is None:
            continue
        since = next((a for a, b in reversed(carried) if a <= t and (b is None or t <= b + APPLY_SLACK_MS)), None)
        times = stacked[key]
        i = bisect_left(times, t - APPLY_SLACK_MS)
        fresh = i < len(times) and times[i] <= t + APPLY_SLACK_MS
        if since is not None and before >= since - APPLY_SLACK_MS and not fresh:
            ticks.append(seq)
    return hits.filter(~pl.col("seq").is_in(ticks)) if ticks else hits


# ---------------------------------------------------------------------------
# Volleys and beats
# ---------------------------------------------------------------------------


def _volleys(hits: pl.DataFrame, src: SceneSource, events: pl.DataFrame) -> list[_Volley]:
    if hits.is_empty():
        return []
    # Plain lists: grouping in polars wakes its whole thread pool for a few thousand rows.
    keys = hits.select("ability_id", "source_id", "source_instance").rows()
    times, seqs = hits["t_ms"].to_list(), hits["seq"].to_list()
    damage, targets = hits["damage"].to_list(), hits["target_id"].to_list()
    starts: list[int] = []
    for i, t in enumerate(times):
        if not starts or t - times[starts[-1]] > WINDOW_MS or keys[i] != keys[starts[-1]]:
            starts.append(i)
    out: list[_Volley] = []
    for i, end in zip(starts, [*starts[1:], len(times)], strict=True):
        hit = Counter(targets[i:end] if end - i >= MIN_PLAYERS else ())
        ability, source, instance = keys[i]
        t, total = times[i], sum(damage[i:end])
        out.append(_Volley(ability, source, instance, t, times[end - 1], seqs[i], total, hit, until=t))
    everyone = set(src.pull.friendly_player_ids)
    died = everyone & set(events.filter(type_is("death"))["target_id"].to_list())
    lives: Lives | None = None  # read only when who had died decides
    for v in out:
        if len(v.hits) < MIN_PLAYERS:
            continue
        v.raid = len(v.hits) >= RAID_SHARE * len(everyone)
        if not v.raid and died:
            lives = lives or Lives.from_rows(events, list(died))
            living = len(everyone) - sum(p not in v.hits and not lives.alive_at(p, v.t) for p in died)
            v.raid = len(v.hits) >= RAID_SHARE * living
    return out


def _beat(times: Sequence[int]) -> int | None:
    """
    The time between the pulses of a spell that hits on a steady beat, None without one. Several things can pulse at once,
    each on its own offset, so this asks how many volleys have another one a beat later, whatever lies between.
    """
    if len(times) < 3:
        return None
    width = BEAT_SLACK_MS // 2
    gaps: Counter[int] = Counter()
    for i, t in enumerate(times):
        near: set[int] = set()
        for later in times[i + 1 :]:
            if later - t > BEAT_MAX_MS:
                break
            apart = (later - t) // width
            near.update((apart - 1, apart, apart + 1))
        gaps.update(near)
    if not gaps:
        return None
    best = max(gaps.values())
    if best < BEAT_SHARE * len(times):
        return None
    # A beat of 1 s also has a volley after 2 s and 3 s: take the shortest that does nearly as well, then its middle.
    short = min(g for g, n in gaps.items() if n >= max(BEAT_SHARE * len(times), 0.9 * best))
    peak = max(range(short, short + 4), key=lambda g: gaps[g])
    return peak * width + width // 2


def _first_pulses(volleys: Sequence[_Volley]) -> list[_Volley]:
    """The raid-wide volleys of one spell and source, each beat of them as its first raid-wide one."""
    beat = _beat([v.t for v in volleys])
    out: list[_Volley] = []
    lead: list[_Volley | None] = []  # per volley, the raid-wide one that stands for its beat
    j = 0
    for i, v in enumerate(volleys):
        first = None
        if beat is not None:
            while volleys[j].t < v.t - beat - BEAT_SLACK_MS:
                j += 1
            for k in range(j, i):
                if volleys[k].t > v.t - beat + BEAT_SLACK_MS:
                    break
                first = lead[k] or first
        if first is not None and v.raid:
            first.pulses += 1
            first.until = v.t
        elif v.raid:
            first = v
            out.append(v)
        lead.append(first)
    return out


# ---------------------------------------------------------------------------
# What sets a spell off
# ---------------------------------------------------------------------------


class _End(NamedTuple):
    t: int
    unit: Unit
    by_death: bool  # a debuff that ended because its carrier died


@dataclass
class _Trigger:
    """Something that ends and may set a spell off: one debuff on players, or the deaths of one kind of NPC."""

    aura: int | None  # None for deaths
    ends: list[_End] = field(default_factory=list)  # in time order

    def at(self, v: _Volley) -> list[_End]:
        i = bisect_left(self.ends, v.t - END_BEFORE_MS, key=lambda e: e.t)
        out = []
        while i < len(self.ends) and self.ends[i].t <= v.last + END_AFTER_MS:
            out.append(self.ends[i])
            i += 1
        return out


def _in_order(rows: pl.DataFrame) -> list[tuple[Any, ...]]:
    """The rows by their first two columns, the time and ``seq``."""
    return sorted(rows.rows(), key=itemgetter(0, 1))


def _triggers(src: SceneSource, events: pl.DataFrame) -> list[_Trigger]:
    """The pull's encounter debuffs that ended on a player, and its NPCs that died, by game ID."""
    deaths: dict[int, list[int]] = defaultdict(list)
    npcs: dict[int, _Trigger] = {}
    rows = events.filter(type_is("death") & pl.col("target_id").is_not_null())
    for t, _, actor, instance in _in_order(rows.select("t_ms", "seq", "target_id", "target_instance")):
        if src.is_npc(actor):
            game_id = src.actors[actor].game_id or -actor
            npcs.setdefault(game_id, _Trigger(None)).ends.append(_End(t, src.unit(actor, instance), False))
        else:
            deaths[actor].append(t)
    auras: dict[int, _Trigger] = {}
    rows = events.filter(
        type_is("removedebuff")
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & pl.col("ability_id").is_not_null()
        & ~pl.col("source_friendly").fill_null(False)
    )
    for t, _, player, aura in _in_order(rows.select("t_ms", "seq", "target_id", "ability_id")):
        died = any(abs(t - d) <= END_BEFORE_MS for d in deaths.get(player, ()))
        auras.setdefault(aura, _Trigger(aura)).ends.append(_End(t, Unit(actor_id=player, instance=None), died))
    return [*auras.values(), *npcs.values()]


@dataclass(frozen=True)
class _Link:
    """What sets a spell off in this pull. ``triggers`` is empty when something seems to and the log can't settle it."""

    triggers: list[_Trigger]


def _answered(t: int, volleys: Sequence[_Volley]) -> bool:
    """Whether one of the volleys, in time order, hit as something ended at ``t``."""
    i = bisect_left(volleys, t - WINDOW_MS - END_AFTER_MS, key=lambda v: v.t)
    while i < len(volleys) and volleys[i].t - END_BEFORE_MS <= t:
        if t <= volleys[i].last + END_AFTER_MS:
            return True
        i += 1
    return False


def _link(src: SceneSource, ability: int, volleys: Sequence[_Volley], triggers: Sequence[_Trigger]) -> _Link | None:
    """
    What sets the spell off, None when nothing in the pull does. Nearly all of its raid-wide volleys must land as the
    trigger ends, and nearly all of the trigger's ends must have a volley. That is enough for a debuff of the same spell
    and for one the encounter file says goes off. Any other debuff or death rests on timing alone, so it also needs
    ``LINK_VOLLEYS``, and a debuff as many ends in each as it went off: damage that strips a debuff ends several at once.
    """
    raid = [v for v in volleys if v.raid]
    ordered = sorted(volleys, key=lambda v: v.t)
    named: list[_Trigger] = []
    timed: list[_Trigger] = []
    doubtful = False
    for trigger in triggers:
        if trigger.aura == ability:
            continue  # what the damage left on them, not what set it off
        debuff = src.replay.debuffs.get(trigger.aura) if trigger.aura is not None else None
        outcome = debuff.then if debuff is not None else None
        told = trigger.aura is not None and (
            src.same_spell(trigger.aura, ability) or (outcome is not None and outcome.effect in _SETS_OFF)
        )
        misses, allowed = 0, len(raid) - 1 if told else int((1 - LINK_SHARE) * len(raid) + 1e-9)
        for v in raid:
            misses += not trigger.at(v)
            if misses > allowed:
                break
        if misses > allowed:
            continue
        lived = [e for e in trigger.ends if not e.by_death]
        ends = lived or trigger.ends
        answered = sum(_answered(e.t, ordered) for e in ends)
        if answered < LINK_SHARE * len(ends):
            continue
        if told:
            # Without an end that no death caused, the death may be what set the spell off.
            if lived and len(raid) - misses >= LINK_SHARE * len(raid):
                named.append(trigger)
            else:
                doubtful = True
            continue
        paired = sum(trigger.aura is None or len({e.unit for e in trigger.at(v)}) == v.goes for v in raid)
        if len(raid) >= LINK_VOLLEYS and paired >= LINK_SHARE * len(raid):
            timed.append(trigger)
        elif paired >= len(raid) / 2:
            doubtful = True
    if named or timed:
        return _Link(named or timed)
    return _Link([]) if doubtful else None


def _cast_times(events: pl.DataFrame) -> dict[int, list[tuple[int, int]]]:
    """Each NPC's ``cast`` rows, as time and ability."""
    rows = events.filter(
        type_is("cast")
        & (pl.col("data_type") == "Casts")
        & ~pl.col("source_friendly")
        & pl.col("ability_id").is_not_null()
    )
    out: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for source, t, ability in rows.select("source_id", "t_ms", "ability_id").iter_rows():
        out[source].append((t, ability))
    return out


def _is_cast(src: SceneSource, volleys: Sequence[_Volley], casts: Mapping[int, list[tuple[int, int]]]) -> bool:
    """Whether the logged source finished a cast of the spell as one of its raid-wide volleys hit."""
    source, ability = volleys[0].source, volleys[0].ability
    times = sorted(t for t, a in casts.get(source, ()) if src.same_spell(a, ability)) if source is not None else []
    if not times:
        return False
    return any(
        v.raid and bisect_left(times, v.t - END_BEFORE_MS) < bisect_right(times, v.last + END_AFTER_MS) for v in volleys
    )


def _logged(src: SceneSource, v: _Volley) -> tuple[BurstSource, list[Unit]]:
    """The source the log names; unknown for the Environment and anything else that is no NPC."""
    if v.source is None or not src.is_npc(v.source):
        return "unknown", []
    return "boss" if src.actors[v.source].kind == "boss" else "add", [src.unit(v.source, v.instance)]


def _source(src: SceneSource, v: _Volley, link: _Link | None) -> tuple[BurstSource, list[Unit]]:
    if link is None:
        return _logged(src, v)
    units = {e.unit for t in link.triggers for e in t.at(v)}
    # Each time it went off is one hit on a player, so as many of them as ended debuffs means that all of them did.
    players = {src.is_player(u.actor_id) for u in units}
    if len(units) != v.goes or len(players) != 1:
        return "unknown", []
    return "player" if players.pop() else "add", sorted(units, key=lambda u: (u.actor_id, u.instance or 0))


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def _spots(src: SceneSource, asked: Iterable[tuple[Unit, int]]) -> dict[tuple[Unit, int], Spot]:
    """Each unit's latest position at or before the time, of those at most ``SPOT_MAX_AGE_MS`` old."""
    asked = sorted(set(asked), key=lambda a: a[1])
    if not asked:
        return {}
    wanted = pl.DataFrame(
        [(i, u.actor_id, u.instance or 0, t) for i, (u, t) in enumerate(asked)],
        schema={"i": pl.Int64, "actor_id": pl.Int32, "unit": pl.Int32, "t_ms": pl.Int32},
        orient="row",
    ).sort("t_ms")
    samples = (
        src.positions.filter(pl.col("actor_id").is_in(wanted["actor_id"].unique().to_list()))
        .sort("t_ms", maintain_order=True)
        .select("actor_id", pl.col("instance").fill_null(0).alias("unit"), "t_ms", "x", "y", "map_id")
    )
    found = wanted.join_asof(
        samples, on="t_ms", by=["actor_id", "unit"], tolerance=SPOT_MAX_AGE_MS, check_sortedness=False
    )
    out: dict[tuple[Unit, int], Spot] = {}
    for i, x, y, uimap_id in found.drop_nulls("x").select("i", "x", "y", "map_id").iter_rows():
        wx, wy = to_world(x, y)
        out[asked[i]] = Spot(x=round(wx, 1) + 0.0, y=round(wy, 1) + 0.0, uimap_id=uimap_id)
    return out


def build_bursts(src: SceneSource) -> tuple[list[SceneBurst], list[SceneGap]]:
    """The pull's raid bursts in log order, and the gap when rows they are read from were cut short."""
    by_spell: dict[int, list[_Volley]] = defaultdict(list)
    hits, events = _split(src)
    for v in _volleys(_without_ticks(src, _hits(hits), events), src, events):
        by_spell[v.ability].append(v)
    by_spell = {a: vs for a, vs in by_spell.items() if any(v.raid for v in vs)}
    triggers, casts = _triggers(src, events), _cast_times(events)
    auras = [t for t in triggers if t.aura is not None]
    found: list[tuple[_Volley, BurstSource, list[Unit]]] = []
    for ability, volleys in by_spell.items():
        series: dict[tuple[int | None, int], list[_Volley]] = defaultdict(list)
        for v in volleys:
            series[(v.source, v.instance)].append(v)
        cast = any(_is_cast(src, vs, casts) for vs in series.values())
        # An add the log names is the source, dying or not: its death says nothing more.
        by_add = any(v.raid and _logged(src, v)[0] == "add" for v in volleys)
        link = None if cast else _link(src, ability, volleys, auras if by_add else triggers)
        for vs in series.values():
            if link is not None and link.triggers:  # each is its own, however evenly they come
                found += [(v, *_source(src, v, link)) for v in vs if v.raid]
                continue
            first = _first_pulses([v for v in vs if len(v.hits) >= MIN_PLAYERS])
            steady = any(v.pulses > 1 for v in first)  # nothing that ends once sets off a pulse
            found += [(v, *_source(src, v, None if steady else link)) for v in first]
    found.sort(key=lambda f: f[0].seq)
    spots = _spots(src, [(units[0], v.t) for v, _, units in found if len(units) == 1])
    out = [
        SceneBurst(
            event_ref=make_ref(src.pull.pull_key, "event", v.seq),
            t_ms=v.t,
            ability_id=v.ability,
            mechanic_id=src.mechanic_of.get(v.ability),
            hit=sorted(v.hits),
            damage=v.damage,
            pulses=v.pulses,
            until_ms=v.until,
            source=source,
            sources=units,
            at=spots.get((units[0], v.t)) if len(units) == 1 else None,
        )
        for v, source, units in found
    ]
    return out, src.cut_short("bursts", ("DamageTaken", "Debuffs", "Deaths", "Threat", "Casts-Enemies"), out)


__all__ = ["BURSTS_VERSION", "BurstSource", "SceneBurst", "build_bursts"]
