"""
encounter/analysis/pull_facts.py

What the wipe rule (``pull_cause``) reads about a pull, gathered from its records and annotated events in one pass:
who died and what took their last health, the raid's health per second, the damage each source does all fight long,
every failure and damage window, and the bosses' enrages. Nothing here judges a pull, and nothing is stored.

A **source** is what damage is attributed to: a mechanic, a damage window or, for damage the encounter file doesn't
name, an ability. Abilities with one name are one source, and an ability named like a mechanic or a window belongs to
it, since one attack often deals its damage under several spell IDs.

Damage is in percent of the hit player's full health. The log gives no maximum health, so it is worked out from how
far the player's health fell on each hit (``_full_health``).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import TYPE_CHECKING

import polars as pl

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS, CauseLimits
from khadbot.encounter.analysis.health import SECOND_MS, RaidSecond, health_readings, raid_seconds, second_lows
from khadbot.encounter.analysis.positions import UNITS_PER_YARD
from khadbot.encounter.annotate import Annotated, aggro_events, is_hit, type_is
from khadbot.encounter.annotate.placement import PLAYER_POSITION_MAX_AGE_MS, PositionTracks
from khadbot.encounter.config_files import EncounterFile, FriendlyDamageRegistry, Mechanic, slugify
from khadbot.encounter.models import Actor, DeathRecord, PlayerBuild, WindowCoverage, make_ref
from khadbot.encounter.spec_roles import SpecRoles

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

# The game's own damage for landing after a fall (WCL ability 3, "Falling"): no attack, so never a source.
FALLING_ID = 3
MELEE = "ability:melee"

_FULL_HEALTH_UNKNOWN = 1_000_000.0  # when no hit in the pull shows anyone's


# ---------------------------------------------------------------------------
# The facts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """What damage is attributed to; ``key`` is ``<mechanic ID>``, ``window:<window ID>`` or ``ability:<name>``."""

    key: str
    name: str
    mechanic_id: str | None = None
    window_id: str | None = None
    ability_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class Death:
    """One player's death."""

    ref: str
    t_ms: int
    player_id: int
    name: str
    killer: str | None  # the source of the killing blow
    fatal: Mapping[str, float]  # health lost to each source in the last ten seconds of this life, in percent
    last: Mapping[str, float]  # the same for the last three seconds
    unexplained: bool = False  # no recorded hit accounts for it: a fall, or a release
    off: bool = False  # the player went off the platform (``_went_off``); False too when the log has no positions
    # The fastest the living moved as one shortly before a death off the platform, in yards a second (``_raid_moved``).
    raid_moved: float | None = None
    back_ms: int | None = None  # when the player was next seen alive


@dataclass(frozen=True)
class Failure:
    """One failure of a mechanic: an occurrence whose hits failed it, or one failed cast, aura or stack."""

    source: str
    t_ms: int
    refs: tuple[str, ...]
    blamed: frozenset[int]  # the players charged
    raid: bool  # at least one of its failure rows is charged to no one
    hit: frozenset[int] = frozenset()  # the players an occurrence hit
    mean_pct: float = 0.0  # what it took from each of them


@dataclass(frozen=True)
class Window:
    """One occurrence of a damage window."""

    source: str
    ref: str
    window_id: str
    occurrence: int
    t_ms: int
    active: int  # raid cooldowns up when it hit
    needs: int  # and how many the encounter file says it takes

    @property
    def covered(self) -> bool:
        return self.active >= self.needs


@dataclass(frozen=True)
class BossGain:
    """A boss gaining an aura."""

    t_ms: int
    ref: str
    boss: str


@dataclass(frozen=True)
class PullFacts:
    """One pull, as the wipe rule reads it."""

    duration_ms: int
    players: tuple[int, ...]
    tanks: frozenset[int]
    deaths: tuple[Death, ...]
    seconds: tuple[RaidSecond, ...]
    # What each source took from the average living player in each stretch of ``CauseLimits.usual_span_ms``, in percent.
    stretches: tuple[Mapping[str, float], ...]
    failures: tuple[Failure, ...] = ()
    windows: tuple[Window, ...] = ()
    # The auras bosses gained, by mechanic, where the mechanic's rule counts the gain as a failure.
    boss_gains: Mapping[str, tuple[BossGain, ...]] = field(default_factory=dict)
    mechanics: Mapping[str, Mechanic] = field(default_factory=dict)
    sources: Mapping[str, Source] = field(default_factory=dict)

    def dead_at(self, t_ms: int) -> int:
        """How many players were dead at ``t_ms``, one who was brought back before it not counted."""
        return len(
            {d.player_id for d in self.deaths if d.t_ms <= t_ms and not (d.back_ms is not None and d.back_ms <= t_ms)}
        )

    def alive_at(self, t_ms: int) -> int:
        return len(self.players) - self.dead_at(t_ms)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class _Sources:
    """Attributes hits to sources, and remembers each source's name and abilities."""

    def __init__(self, enc: EncounterFile | None, abilities: Mapping[int, str], ignored: Iterable[int]) -> None:
        self._abilities = abilities
        self._ignored = set(ignored)
        self._by_slug: dict[str, str] = {}
        self._keys: dict[tuple[str | None, int | None], str | None] = {}
        self._ids: dict[str, set[int]] = defaultdict(set)
        self.known: dict[str, Source] = {}
        for m in enc.mechanics if enc else ():
            self._by_slug[m.id] = m.id
            self._by_slug.setdefault(slugify(m.name), m.id)
            self.known[m.id] = Source(m.id, m.name, mechanic_id=m.id)
        for w in enc.damage_windows if enc else ():
            # A window named like a mechanic is that mechanic's.
            key = self._by_slug.setdefault(w.id, f"window:{w.id}")
            self.known.setdefault(key, Source(key, w.name, window_id=w.id))
            for i in w.ability_ids:
                if i in abilities:
                    self._by_slug.setdefault(slugify(abilities[i]), key)

    def key(self, mechanic_id: str | None, ability_id: int | None) -> str | None:
        """The source of a hit; None for damage that is the players' own, or none the log names."""
        pair = (mechanic_id, ability_id)
        if pair not in self._keys:
            self._keys[pair] = self._find(mechanic_id, ability_id)
            if (key := self._keys[pair]) is not None and ability_id is not None:
                self._ids[key].add(ability_id)
        return self._keys[pair]

    def window(self, window_id: str) -> str:
        return self._by_slug[window_id]

    def _find(self, mechanic_id: str | None, ability_id: int | None) -> str | None:
        if mechanic_id is not None:
            return mechanic_id
        if ability_id is None or ability_id in self._ignored:
            return None
        name = self._abilities.get(ability_id, f"Ability {ability_id}")
        slug = slugify(name) or str(ability_id)
        if (key := self._by_slug.get(slug)) is not None:
            return key
        self.known.setdefault(f"ability:{slug}", Source(f"ability:{slug}", name))
        return f"ability:{slug}"

    def all(self) -> dict[str, Source]:
        return {
            k: Source(s.key, s.name, s.mechanic_id, s.window_id, tuple(sorted(self._ids.get(k, ()))))
            for k, s in self.known.items()
        }


# ---------------------------------------------------------------------------
# Tanks
# ---------------------------------------------------------------------------


def tanks_of(
    a: Annotated,
    actors: Sequence[Actor],
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    *,
    limits: CauseLimits = DEFAULT_LIMITS,
) -> frozenset[int]:
    """The pull's tanks: by their builds when it has any with a known role, else by who the bosses swung at."""
    known = {b.actor_id: roles.role(b.spec_id) for b in builds} if roles is not None else {}
    if any(known.values()):
        return frozenset(p for p, role in known.items() if role == "tank")
    bosses = [x.actor_id for x in actors if x.kind == "boss"]
    swings = aggro_events(a.frame).filter(
        (pl.col("kind") == "melee")
        & pl.col("npc_id").is_in(bosses)
        & pl.col("player_id").is_in(list(a.pull.friendly_player_ids))
    )
    counts = swings.group_by("player_id").len().rows()
    return frozenset(p for p, n in counts if n >= limits.tank_swing_share * swings.height)


# ---------------------------------------------------------------------------
# Gathering
# ---------------------------------------------------------------------------


def _full_health(a: Annotated, players: Sequence[int], limits: CauseLimits) -> dict[int, float]:
    """
    Each player's full health, from how far each hit moved the health the log shows: the median over their hits that
    took enough of it (``health_drop_pct``), or the raid's for a player with few of them. Empty when no hit shows it.
    """
    drop = pl.col("before") - pl.col("hp_pct")
    samples = (
        a.frame.filter(
            type_is("damage", "heal") & pl.col("target_id").is_in(list(players)) & pl.col("hp_pct").is_not_null()
        )
        .sort("seq")
        .with_columns(before=pl.col("hp_pct").shift(1).over("target_id"))
        .filter(type_is("damage") & (drop >= limits.health_drop_pct) & (pl.col("amount") > 0))
        .select("target_id", full=pl.col("amount") / drop * 100)
    )
    overall = samples["full"].median() if samples.height else None
    if not isinstance(overall, (int, float)):
        return {}
    own = (
        samples.group_by("target_id")
        .agg(pl.col("full").median(), n=pl.len())
        .filter(pl.col("n") >= limits.health_samples)
    )
    return {p: float(overall) for p in players} | {p: float(full) for p, full, _ in own.rows()}


def _hits(a: Annotated, players: Sequence[int], sources: _Sources, full: Mapping[int, float]) -> pl.DataFrame:
    """Every hit on a player with its source and, in percent of their ``full`` health, its ``amount`` and ``total``
    (absorbed damage included)."""
    hits = a.frame.filter(is_hit() & pl.col("target_id").is_in(list(players))).select(
        "seq", "t_ms", "target_id", "mechanic_id", "ability_id", "cluster_id", "is_failure", "blamed_id",
        pl.col("amount").fill_null(0), pl.col("absorbed").fill_null(0),
    )  # fmt: skip
    pairs = hits.select("mechanic_id", "ability_id").unique()
    keys = pairs.with_columns(
        source=pl.Series([sources.key(m, i) for m, i in pairs.rows()], dtype=pl.Utf8),
    )
    known = {p: full.get(p, _FULL_HEALTH_UNKNOWN) for p in players}
    health = pl.DataFrame({"target_id": list(known), "full": list(known.values())}).cast(
        {"target_id": hits.schema["target_id"]}
    )
    return (
        hits.join(keys, on=["mechanic_id", "ability_id"], how="left", nulls_equal=True)
        .join(health, on="target_id", how="left")
        .with_columns(
            pct=pl.col("amount") / pl.col("full") * 100,
            total=(pl.col("amount") + pl.col("absorbed")) / pl.col("full") * 100,
        )
        .sort("seq")
    )


# ---------------------------------------------------------------------------
# Positions
# ---------------------------------------------------------------------------


def _just_before(positions: pl.DataFrame, times: Sequence[int], ms: int) -> pl.DataFrame:
    """The samples of the ``ms`` before each of ``times``: tracks over a whole pull cost more than all else here."""
    return positions.filter(pl.any_horizontal(pl.col("t_ms").is_between(t - ms, t) for t in times))


def _went_off(
    a: Annotated,
    deaths: Sequence[DeathRecord],
    back: Sequence[int | None],
    positions: pl.DataFrame,
    limits: CauseLimits,
) -> set[int]:
    """
    Which of ``deaths`` happened off the platform, by index. A killing blow with overkill is a hit, not a fall.

    The platform is where the living stood: every position sampled in the pull, less each player's own from
    ``fall_ms`` before a death of theirs until they were back. A player went off when fewer than ``floor_samples`` of
    those lie within ``floor_yd`` of where they were last seen. No arena or boss is known here, so a pull too short
    for the raid to have covered the floor can count a player at its edge as off.
    """
    asked = [i for i, d in enumerate(deaths) if not d.overkill]
    if not asked:
        return set()
    near = _just_before(positions, [deaths[i].t_ms for i in asked], limits.fall_ms)
    tracks = PositionTracks(near, [deaths[i].actor_id for i in asked])
    last = {i: tracks.at((deaths[i].actor_id, None), deaths[i].t_ms, limits.fall_ms) for i in asked}
    seen = {i: s for i, s in last.items() if s is not None}
    if not seen:
        return set()
    falling = pl.any_horizontal(
        (pl.col("actor_id") == d.actor_id)
        & (pl.col("t_ms") > d.t_ms - limits.fall_ms)
        & (pl.col("t_ms") < (b if b is not None else a.pull.duration_ms + 1))
        for d, b in zip(deaths, back, strict=True)
    )
    floor = positions.filter(pl.col("actor_id").is_in(list(a.pull.friendly_player_ids)) & ~falling).select(
        pl.col("x", "y").cast(pl.Int64), "map_id"
    )
    reach = limits.floor_yd * UNITS_PER_YARD
    close = floor.select(
        (pl.col("map_id").eq_missing(s.map_id) & ((pl.col("x") - s.x) ** 2 + (pl.col("y") - s.y) ** 2 <= reach * reach))
        .sum()
        .alias(str(i))
        for i, s in seen.items()
    ).row(0, named=True)
    return {int(i) for i, n in close.items() if n < limits.floor_samples}


class _RaidMoved:
    """How fast the living moved together: the length of their mean movement over ``push_span_ms``, by second."""

    def __init__(self, a: Annotated, lives: Lives, positions: pl.DataFrame, limits: CauseLimits) -> None:
        self._players, self._lives, self._limits = a.pull.friendly_player_ids, lives, limits
        self._tracks = PositionTracks(positions, a.pull.friendly_player_ids)
        self._at: dict[int, float | None] = {}

    def before(self, t_ms: int) -> float | None:
        """The fastest in the ``push_before_ms`` up to ``t_ms``; None when too few were placed throughout."""
        first = max(0, t_ms - self._limits.push_before_ms) // SECOND_MS
        speeds = [v for s in range(first, t_ms // SECOND_MS + 1) if (v := self._in(s)) is not None]
        return max(speeds, default=None)

    def _in(self, second: int) -> float | None:
        if second not in self._at:
            self._at[second] = self._measure(second * SECOND_MS)
        return self._at[second]

    def _measure(self, t: int) -> float | None:
        moves = []
        for p in self._players:
            if not self._lives.alive_at(p, t):
                continue
            was = self._tracks.player_at(p, t - self._limits.push_span_ms)
            now = self._tracks.player_at(p, t)
            if was is not None and now is not None and was.map_id == now.map_id:
                moves.append((now.x - was.x, now.y - was.y))
        if len(moves) < self._limits.push_players:
            return None
        x, y = (sum(m[i] for m in moves) / len(moves) for i in (0, 1))
        return round(math.hypot(x, y) / UNITS_PER_YARD / (self._limits.push_span_ms / SECOND_MS), 1)


# ---------------------------------------------------------------------------
# Deaths and failures
# ---------------------------------------------------------------------------


def _deaths(
    r: PullRecords,
    hits: pl.DataFrame,
    readings: pl.DataFrame,
    lives: Lives,
    src: _Sources,
    positions: pl.DataFrame | None,
    limits: CauseLimits,
) -> list[Death]:
    if not r.deaths:
        return []
    owners = {i: m.id for m in (r.enc.mechanics if r.enc else ()) for i in m.ability_ids}
    back = [lives.back_at(d.actor_id, d.t_ms) for d in r.deaths]
    off: set[int] = set()
    moved: _RaidMoved | None = None
    if positions is not None:
        off = _went_off(r.annotated, r.deaths, back, positions, limits)
        if off:
            reach = limits.push_before_ms + SECOND_MS + limits.push_span_ms + PLAYER_POSITION_MAX_AGE_MS
            near = _just_before(positions, [r.deaths[i].t_ms for i in off], reach)
            moved = _RaidMoved(r.annotated, lives, near, limits)

    last_hits = pl.any_horizontal(
        (pl.col("target_id") == d.actor_id) & pl.col("t_ms").is_between(d.t_ms - limits.fatal_ms, d.t_ms)
        for d in r.deaths
    )
    by_player: dict[int, list[tuple[int, str | None, float]]] = defaultdict(list)
    for player, t, source, pct in hits.filter(last_hits).select("target_id", "t_ms", "source", "pct").rows():
        by_player[player].append((t, source, pct))
    before = _readings_before(r, readings, limits.reading_age_ms)

    out = []
    born: dict[int, int] = {}
    for i, d in enumerate(r.deaths):
        life = born.get(d.actor_id, -1)
        born[d.actor_id] = d.t_ms
        mine = [h for h in by_player[d.actor_id] if life < h[0] <= d.t_ms]
        read_ms, health = before[i]
        since = sum(pct for t, _, pct in mine if t >= d.t_ms - limits.explaining_ms)
        known = health is not None and read_ms is not None and read_ms > life
        out.append(
            Death(
                ref=d.ref,
                t_ms=d.t_ms,
                player_id=d.actor_id,
                name=d.name,
                killer=src.key(owners.get(d.killing_ability_id or 0), d.killing_ability_id),
                fatal=_by_source(mine, d.t_ms - limits.fatal_ms),
                last=_by_source(mine, d.t_ms - limits.last_ms),
                unexplained=known and (health or 0) - since > limits.unexplained_pct and not d.overkill,
                off=i in off,
                raid_moved=moved.before(d.t_ms) if moved is not None and i in off else None,
                back_ms=back[i],
            )
        )
    return out


def _readings_before(r: PullRecords, readings: pl.DataFrame, age_ms: int) -> list[tuple[int | None, float | None]]:
    """The time and health of each death's last reading at least ``age_ms`` before it."""
    asked = pl.DataFrame(
        {"actor_id": [d.actor_id for d in r.deaths], "t_ms": [d.t_ms - age_ms for d in r.deaths]},
        schema={"actor_id": readings.schema["actor_id"], "t_ms": readings.schema["t_ms"]},
    ).with_row_index("n")
    found = asked.sort("t_ms").join_asof(
        readings.select("actor_id", "t_ms", "pct", read_ms="t_ms"), on="t_ms", by="actor_id", check_sortedness=False
    )
    return found.sort("n").select("read_ms", "pct").rows()


def _by_source(hits: Iterable[tuple[int, str | None, float]], since_ms: int) -> dict[str, float]:
    """The health each source took since ``since_ms``, in whole percent: full health is an estimate, so less is noise."""
    out: dict[str, float] = defaultdict(float)
    for t, source, pct in hits:
        if source is not None and t >= since_ms:
            out[source] += pct
    return {s: float(round(v)) for s, v in out.items() if v >= 0.5}


def _failures(a: Annotated, hits: pl.DataFrame) -> list[Failure]:
    """Every failure: failed occurrences from their hits, and the failure rows that are not hits."""
    key = a.pull.pull_key
    failed = pl.col("is_failure").fill_null(False)
    occurrences = (
        hits.filter(pl.col("mechanic_id").is_not_null() & pl.col("cluster_id").is_not_null())
        .group_by("mechanic_id", "cluster_id")
        .agg(
            pl.col("t_ms").first(),
            pl.col("target_id").unique().alias("hit"),
            pl.col("total").sum(),
            pl.col("seq").filter(failed).alias("rows"),
            pl.col("blamed_id").filter(failed).alias("blamed"),
        )
        .filter(pl.col("rows").list.len() > 0)
    )
    out = [
        Failure(
            source=mechanic,
            t_ms=t,
            refs=tuple(make_ref(key, "event", s) for s in rows),
            blamed=frozenset(b for b in blamed if b is not None),
            raid=any(b is None for b in blamed),
            hit=frozenset(hit),
            mean_pct=total / len(hit),
        )
        for mechanic, _, t, hit, total, rows, blamed in occurrences.rows()
    ]
    rows = a.frame.filter(failed & ~is_hit().fill_null(False) & pl.col("mechanic_id").is_not_null())
    for seq, t, mechanic, blamed in rows.select("seq", "t_ms", "mechanic_id", "blamed_id").rows():
        charged = frozenset() if blamed is None else frozenset({blamed})
        out.append(Failure(mechanic, t, (make_ref(key, "event", seq),), charged, raid=not charged))
    return sorted(out, key=lambda f: (f.t_ms, f.source))


def _boss_gains(a: Annotated, enc: EncounterFile | None, actors: Sequence[Actor]) -> dict[str, tuple[BossGain, ...]]:
    gained = [m.id for m in (enc.mechanics if enc else ()) if m.failure and m.failure.rule == "enemy_aura_applied"]
    if not gained:
        return {}
    bosses = {x.actor_id: x.name for x in actors if x.kind == "boss"}
    rows = a.frame.filter(
        pl.col("mechanic_id").is_in(gained)
        & pl.col("is_failure").fill_null(False)  # not one its rule leaves out: over too soon, or in another phase
        & type_is("applybuff")
        & pl.col("target_id").is_in(list(bosses))
        & ~pl.col("source_friendly").fill_null(False)
    ).sort("seq")
    out: dict[str, list[BossGain]] = defaultdict(list)
    for mechanic, t, seq, boss in rows.select("mechanic_id", "t_ms", "seq", "target_id").rows():
        out[mechanic].append(BossGain(t, make_ref(a.pull.pull_key, "event", seq), bosses[boss]))
    return {m: tuple(v) for m, v in out.items()}


def window_of(source: str, w: WindowCoverage) -> Window:
    """A damage window's occurrence, from its record."""
    active = len(w.defensive_cooldowns_active)
    return Window(source, w.ref, w.window_id, w.occurrence, w.t_ms, active, w.expected_defensive_cooldowns)


def _stretches(hits: pl.DataFrame, seconds: Sequence[RaidSecond], span_ms: int) -> tuple[dict[str, float], ...]:
    out: list[dict[str, float]] = [{} for _ in range(len(seconds) * SECOND_MS // span_ms)]
    rows = hits.filter(pl.col("source").is_not_null()).group_by(pl.col("t_ms") // span_ms, "source")
    for i, source, total in rows.agg(pl.col("total").sum()).rows():
        if 0 <= i < len(out):
            out[i][source] = total / max(1, seconds[i * span_ms // SECOND_MS].alive)
    return tuple(out)


def usual_damage(facts: PullFacts, until_ms: int, span_ms: int) -> dict[str, float]:
    """
    What each source takes from a living player in one ordinary stretch: the median over the whole stretches up to
    ``until_ms``, those without it counting as 0.
    """
    before = facts.stretches[: until_ms // span_ms]
    return {s: median(x.get(s, 0.0) for x in before) for s in {s for x in before for s in x}}


@dataclass(frozen=True)
class Gathered:
    """A pull's hits, health readings and lives, for what reads them row by row beside ``pull_facts``."""

    sources: _Sources
    lives: Lives
    readings: pl.DataFrame  # ``health.health_readings``
    hits: pl.DataFrame  # every hit on a player: ``_hits``' columns, in log order
    full_health: Mapping[int, float]  # each player's, worked out from the log; empty when no hit shows it


def gather(r: PullRecords, friendly: FriendlyDamageRegistry, limits: CauseLimits = DEFAULT_LIMITS) -> Gathered:
    a = r.annotated
    sources = _Sources(r.enc, r.abilities, [*friendly.ability_ids(), FALLING_ID])
    full = _full_health(a, a.pull.friendly_player_ids, limits)
    hits = _hits(a, a.pull.friendly_player_ids, sources, full)
    return Gathered(sources, Lives.of(a), health_readings(a), hits, full)


def pull_facts(
    r: PullRecords,
    friendly: FriendlyDamageRegistry,
    *,
    gathered: Gathered | None = None,
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    positions: pl.DataFrame | None = None,
    limits: CauseLimits = DEFAULT_LIMITS,
) -> PullFacts:
    """
    The facts of a pull, from its records and annotated events.

    Args:
        r: The pull's records.
        friendly: The friendly-damage registry; its abilities are the players' own and no source.
        gathered: ``gather``'s answer for the pull, when the caller needs it too.
        builds: The players' stored builds, for their roles.
        roles: The specialization registry the builds' roles come from.
        positions: The pull's position table; without it nobody is said to have gone off the platform.
        limits: What counts as killing a player, and as a tank.
    """
    a = r.annotated
    players = tuple(a.pull.friendly_player_ids)
    g = gathered or gather(r, friendly, limits)
    sources, lives, readings, hits = g.sources, g.lives, g.readings, g.hits
    seconds = tuple(raid_seconds(second_lows(readings, players, a.pull.duration_ms), lives))
    return PullFacts(
        duration_ms=a.pull.duration_ms,
        players=players,
        tanks=tanks_of(a, r.actors, builds, roles, limits=limits),
        deaths=tuple(_deaths(r, hits, readings, lives, sources, positions, limits)),
        seconds=seconds,
        stretches=_stretches(hits, seconds, limits.usual_span_ms),
        failures=tuple(_failures(a, hits)),
        windows=tuple(window_of(sources.window(w.window_id), w) for w in r.windows),
        boss_gains=_boss_gains(a, r.enc, r.actors),
        mechanics={m.id: m for m in r.enc.mechanics} if r.enc else {},
        sources=sources.all(),
    )


__all__ = [
    "BossGain",
    "Death",
    "Failure",
    "Gathered",
    "PullFacts",
    "Source",
    "Window",
    "gather",
    "pull_facts",
    "tanks_of",
    "usual_damage",
    "window_of",
]
