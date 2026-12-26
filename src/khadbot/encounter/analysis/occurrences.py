"""
encounter/analysis/occurrences.py

The occurrences of each mechanic that has a failure rule, over one pull: every time the log shows the rule being put to
the raid, clean or failed, with what each player did in it (``docs/encounter/analysis-rules.md``, "Mechanic
occurrences"). The night view counts over them.

What one occurrence is depends on the rule:

- A rule judged on hits: one cluster of hits, the same cluster the timeline draws.
- A cast rule: the casts that began within the mechanic's ``cluster_window_ms`` of each other.
- An aura rule: the applications within ``cluster_window_ms`` of each other; a failure on a later row (a removal, a
  stack) belongs to the application it closes.

The hits of a cast or aura mechanic are in one ``damage`` row per pull, so that damage totals stay whole without a row
for every tick. Every failure row, hit and point of damage in the pull's mechanic records is in exactly one row here.

Figures are split at the pull's wipe cutoff by each row's own time: the ``*_after`` fields hold the part after the pull
was decided, inside the total.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Container, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import polars as pl

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.annotate import is_hit, type_is
from khadbot.encounter.annotate.failures import carried_spans
from khadbot.encounter.config_files import FailureRule, Mechanic

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

Outcome = Literal["clean", "failed", "unresolved", "not_judged"]
Part = Literal["judged", "damage"]
Basis = Literal["all", "failures_only"]

# Slack on the longest completed cast when asking whether an unfinished cast still had time to finish.
CAST_SLACK_MS = 500

_HIT_RULES = frozenset(
    {
        "any_hit",
        "hits_per_cluster_gt",
        "hit_amount_gt",
        "hit_while_aura",
        "hit_without_aura",
        "hits_on_non_tank",
        "hits_on_non_target",
        "soak_count_lt",
        "per_cluster",
    }
)
_CAST_RULES = frozenset({"not_interrupted", "cast_completed"})
# Rules under which every occurrence the log records is a failed one.
_FAILURE_ONLY_RULES = frozenset({"any_hit", "aura_applied", "per_cluster", "enemy_aura_applied"})
# Rules that charge no player.
_NO_ONE_RULES = frozenset(
    {"soak_count_lt", "debuff_stacks_gt", "enemy_aura_applied", "not_interrupted", "cast_completed"}
)
# Rules where the log shows who could have failed an occurrence that nobody did.
_CHANCE_RULES = frozenset(
    {
        "hits_per_cluster_gt",
        "hit_amount_gt",
        "hit_while_aura",
        "hit_without_aura",
        "hits_on_non_tank",
        "hits_on_non_target",
        "debuff_duration_gt",
        "debuff_duration_lt",
        "aura_removed_by",
        "aura_applied_within",
    }
)


# ---------------------------------------------------------------------------
# What a rule can say
# ---------------------------------------------------------------------------


def basis(rule: FailureRule) -> Basis:
    """``all`` when the log also records the clean occurrences, so "N of M" is true; else ``failures_only``."""
    if rule.rule in _FAILURE_ONLY_RULES or (rule.rule == "hits_per_cluster_gt" and not rule.value):
        return "failures_only"
    return "all"


def charges(rule: FailureRule) -> bool:
    """Whether the rule charges its failures to a player."""
    if rule.rule == "per_cluster":
        return rule.blame is not None and rule.blame.by != "nobody"
    return rule.rule not in _NO_ONE_RULES


def has_chances(rule: FailureRule) -> bool:
    """Whether "failures over chances" can be said of a player under the rule."""
    return rule.rule in _CHANCE_RULES and basis(rule) == "all"


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlayerTally:
    """One player in one occurrence: hit, charged or able to fail it."""

    actor_id: int
    hits: int
    damage: int
    damage_after: int
    failures: int  # failure rows charged to them
    failures_after: int
    failed_damage: int  # damage of the hits that are their failures
    failed_damage_after: int
    could: bool  # this occurrence was a chance to fail for them
    measured: float | None  # the number the rule judged them by (hit size, stacks, ms), when it has one
    dist_yd: float | None  # the distance the rule used, in yards, when it used one


@dataclass(frozen=True)
class FailureRow:
    """One failure row of the log."""

    seq: int  # its ``event`` ref
    t_ms: int
    blamed_id: int | None  # the player charged; None when it is charged to no one
    after: bool  # it came after the pull was decided


@dataclass(frozen=True)
class MechanicOccurrence:
    """One occurrence of a mechanic, or (``part`` ``damage``) the hits of a mechanic not judged on hits."""

    mechanic_id: str
    part: Part
    n: int  # 1-based in time order among the mechanic's judged rows; 0 for the damage row
    rule: str
    seq: int  # its first row, for the ``event`` ref
    t_ms: int
    end_ms: int  # its last row; for casts, when the last of them was settled
    phase_id: str | None
    outcome: Outcome
    after_wipe: bool  # the failure, or for a clean one its settling, came after the pull was decided
    failures: int  # failure rows, charged or not
    damage: int
    started: int | None  # casts begun (cast rules)
    measured: float | None  # soakers, casts completed, or ms an enemy kept the aura
    players: tuple[PlayerTally, ...]
    failure_rows: tuple[FailureRow, ...] = ()  # in log order; not stored, since the figures above count them


class _Tally:
    def __init__(self) -> None:
        self.hits = self.damage = self.damage_after = 0
        self.failures = self.failures_after = 0
        self.failed_damage = self.failed_damage_after = 0
        self.could = False
        self.measured: float | None = None
        self.dist_yd: float | None = None

    def freeze(self, actor_id: int) -> PlayerTally:
        return PlayerTally(
            actor_id,
            self.hits,
            self.damage,
            self.damage_after,
            self.failures,
            self.failures_after,
            self.failed_damage,
            self.failed_damage_after,
            self.could,
            self.measured,
            self.dist_yd,
        )


class _Building:
    """One occurrence being gathered."""

    def __init__(self, seq: int, t_ms: int, phase_id: str | None) -> None:
        self.seq, self.t_ms, self.end_ms, self.phase_id = seq, t_ms, t_ms, phase_id
        self.judged = False
        self.unresolved = False
        self.failed_at: int | None = None  # its first failure row's time
        self.failures = 0
        self.failure_rows: list[FailureRow] = []
        self.started: int | None = None
        self.measured: float | None = None
        self.players: defaultdict[int, _Tally] = defaultdict(_Tally)

    def fail(self, seq: int, t_ms: int, blamed: int | None, late: bool) -> None:
        self.failures += 1
        self.failure_rows.append(FailureRow(seq, t_ms, blamed, late))
        self.failed_at = t_ms if self.failed_at is None else min(self.failed_at, t_ms)
        if blamed is not None:
            tally = self.players[blamed]
            tally.failures += 1
            tally.failures_after += late


class _Pull:
    """What every mechanic of one pull is read against."""

    def __init__(self, r: PullRecords) -> None:
        a = r.annotated
        self.frame = a.frame
        self.cutoff_ms = a.cutoff_ms
        self.duration_ms = a.pull.duration_ms
        self.players = list(a.pull.friendly_player_ids)
        self.lives = Lives.of(a)

    def late(self, t_ms: int) -> bool:
        return self.cutoff_ms is not None and t_ms > self.cutoff_ms

    def finish(self, m: Mechanic, part: Part, n: int, o: _Building) -> MechanicOccurrence:
        assert m.failure is not None
        if part == "damage":
            outcome: Outcome = "not_judged"
        elif o.failures:
            outcome = "failed"
        elif not o.judged:
            outcome = "not_judged"
        else:
            outcome = "unresolved" if o.unresolved else "clean"
        players = tuple(tally.freeze(actor) for actor, tally in sorted(o.players.items()))
        return MechanicOccurrence(
            mechanic_id=m.id,
            part=part,
            n=n,
            rule=m.failure.rule,
            seq=o.seq,
            t_ms=o.t_ms,
            end_ms=o.end_ms,
            phase_id=o.phase_id,
            outcome=outcome,
            after_wipe=part == "judged" and self.late(o.end_ms if o.failed_at is None else o.failed_at),
            failures=o.failures,
            damage=sum(p.damage for p in players),
            started=o.started,
            measured=o.measured,
            players=players,
            failure_rows=tuple(sorted(o.failure_rows, key=lambda x: x.seq)),
        )


def _in_phase(rule: FailureRule, phase_id: str | None) -> bool:
    return rule.phases is None or phase_id in rule.phases


def _grouped[T: tuple[int, ...]](rows: Iterable[T], gap_ms: int) -> list[list[T]]:
    """``rows`` (time first) in time order, split where the next is more than ``gap_ms`` after the last."""
    out: list[list[T]] = []
    for row in sorted(rows, key=lambda x: x[:2]):
        if out and row[0] - out[-1][-1][0] <= gap_ms:
            out[-1].append(row)
        else:
            out.append([row])
    return out


# ---------------------------------------------------------------------------
# Hits
# ---------------------------------------------------------------------------

_HIT_COLUMNS = (
    "seq",
    "t_ms",
    "target_id",
    "amount",
    "absorbed",
    "unmitigated",
    "is_failure",
    "blamed_id",
    "phase_id",
    "cluster_id",
    "range_state",
    "range_dist_yd",
    "blame_dist_yd",
)


def _add_hit(pull: _Pull, o: _Building, rule: FailureRule, h: dict[str, Any]) -> None:
    amount = h["amount"] or 0
    late = pull.late(h["t_ms"])
    tally = o.players[h["target_id"]]
    tally.hits += 1
    tally.damage += amount
    tally.damage_after += amount if late else 0
    o.end_ms = max(o.end_ms, h["t_ms"])
    if rule.rule == "hit_amount_gt":
        size = h["unmitigated"] if h["unmitigated"] is not None else amount + (h["absorbed"] or 0)
        tally.measured = max(tally.measured or 0, size)
    if h["range_dist_yd"] is not None:
        dist = round(h["range_dist_yd"], 1)
        tally.dist_yd = dist if tally.dist_yd is None else min(tally.dist_yd, dist)


def _cast_at(pull: _Pull, m: Mechanic, t_ms: int) -> bool:
    """Whether an enemy cast one of the mechanic's abilities at a player in the rule's ``ms`` up to ``t_ms``."""
    assert m.failure is not None
    return not pull.frame.filter(
        type_is("cast")
        & ~pl.col("source_friendly")
        & pl.col("target_friendly")
        & pl.col("ability_id").is_in(m.ability_ids)
        & pl.col("t_ms").is_between(t_ms - (m.failure.ms or 0), t_ms)
    ).is_empty()


def _chances(
    pull: _Pull, o: _Building, rule: FailureRule, hits: list[dict[str, Any]], spans: dict[int, list[tuple[int, int]]]
) -> None:
    """Mark who could have failed one cluster of hits: alive, and where the rule could have charged them."""
    first_hit: dict[int, dict[str, Any]] = {}
    for h in hits:
        first_hit.setdefault(h["target_id"], h)
    age, grace = rule.min_age_ms or 0, rule.grace_ms or 0
    for player in pull.players:
        own = first_hit.get(player)
        at = own["t_ms"] if own else o.t_ms
        if not pull.lives.alive_at(player, at) or not _in_phase(rule, own["phase_id"] if own else o.phase_id):
            continue
        if rule.rule in ("hit_while_aura", "hit_without_aura"):
            has = any(start + age <= at <= end + grace for start, end in spans.get(player, ()))
            could = has == (rule.rule == "hit_while_aura")
        elif rule.rule in ("hits_on_non_tank", "hits_on_non_target"):
            could = own is None  # hit and not charged is who the hit was meant for, so they couldn't have failed
        elif rule.range is not None and own is not None:
            could = any(h["range_state"] != "unplaced" for h in hits if h["target_id"] == player)
        else:
            could = True
        if could:
            o.players[player].could = True


def _hit_occurrences(pull: _Pull, m: Mechanic, hits: pl.DataFrame) -> list[_Building]:
    rule = m.failure
    assert rule is not None
    spans = carried_spans(pull.frame, rule.aura_ids, pull.duration_ms) if rule.aura_ids else {}
    clusters: dict[int, list[dict[str, Any]]] = {}
    for h in hits.select(_HIT_COLUMNS).iter_rows(named=True):
        clusters.setdefault(h["cluster_id"], []).append(h)
    out = []
    for cluster in clusters.values():
        first = cluster[0]
        o = _Building(first["seq"], min(h["t_ms"] for h in cluster), first["phase_id"])
        o.judged = _in_phase(rule, first["phase_id"])
        if rule.range is not None:
            o.judged = o.judged and any(h["range_state"] != "unplaced" for h in cluster)
        if rule.rule == "hits_on_non_target":
            o.judged = o.judged and _cast_at(pull, m, o.t_ms)
        for h in cluster:
            _add_hit(pull, o, rule, h)
        for h in cluster:
            if not h["is_failure"]:
                continue
            blamed = h["blamed_id"]
            o.fail(h["seq"], h["t_ms"], blamed, pull.late(h["t_ms"]))
            if blamed is None:
                continue
            tally = o.players[blamed]
            if blamed == h["target_id"]:
                tally.failed_damage += h["amount"] or 0
                tally.failed_damage_after += (h["amount"] or 0) if pull.late(h["t_ms"]) else 0
            if h["blame_dist_yd"] is not None:
                tally.dist_yd = round(h["blame_dist_yd"], 1)
        if rule.rule == "soak_count_lt":
            o.measured = len({h["target_id"] for h in cluster})
        if has_chances(rule) and (o.judged or o.failures):
            _chances(pull, o, rule, cluster, spans)
            for tally in o.players.values():
                tally.could = tally.could or tally.failures > 0
        out.append(o)
    return out


# ---------------------------------------------------------------------------
# Casts
# ---------------------------------------------------------------------------


@dataclass
class _Casting:
    """One cast of one unit: where it began, and the row that completed it (None when nothing did)."""

    caster: tuple[int, int]
    begin: dict[str, Any]
    done: dict[str, Any] | None = None


def _unit(actor_id: int, instance: int | None) -> tuple[int, int]:
    """One NPC: WCL numbers instances only when several share an actor, so none and 1 are the same unit."""
    return actor_id, instance or 1


def _unit_times(pull: _Pull, *types: str, ability_ids: list[int] | None = None) -> dict[tuple[int, int], list[int]]:
    """Each non-player unit's times of rows of ``types`` that target it."""
    wanted = type_is(*types) & ~pl.col("target_friendly")
    if ability_ids is not None:
        wanted &= pl.col("extra_ability_id").is_in(ability_ids)
    out: dict[tuple[int, int], list[int]] = {}
    for actor, instance, t in pull.frame.filter(wanted).select("target_id", "target_instance", "t_ms").rows():
        out.setdefault(_unit(actor, instance), []).append(t)
    return out


def _castings(rows: pl.DataFrame) -> list[_Casting]:
    """The enemy casts among ``rows``, each begin paired with the completion that follows it from the same unit."""
    casts = rows.filter(type_is("begincast", "cast") & ~pl.col("source_friendly"))
    out: list[_Casting] = []
    open_: dict[tuple[int, int], _Casting] = {}
    for row in casts.select(
        "seq", "t_ms", pl.col("type").cast(pl.Utf8), "source_id", "source_instance", "is_failure", "phase_id"
    ).iter_rows(named=True):
        unit = _unit(row["source_id"], row["source_instance"])
        if row["type"] == "begincast":
            open_[unit] = _Casting(unit, row)
            out.append(open_[unit])
        elif (casting := open_.pop(unit, None)) is not None:
            casting.done = row
        else:  # an instant cast, or one whose start the log left out
            out.append(_Casting(unit, row, row))
    return out


def _settled(c: _Casting, stopped_ms: int | None) -> int:
    """When a cast was settled: it completed, or was seen to stop; else when it began."""
    if c.done is not None:
        return c.done["t_ms"]
    return c.begin["t_ms"] if stopped_ms is None else stopped_ms


def _without_repeats(castings: list[_Casting], window_ms: int) -> list[_Casting]:
    """
    Castings without the ones a unit starts again within ``window_ms`` of its own completed cast and never finishes.
    A unit that went off may begin once more as it goes, which would otherwise read as a new, clean occurrence.
    """
    completed: dict[tuple[int, int], int] = {}
    out = []
    for c in castings:
        if c.done is None:
            last = completed.get(c.caster)
            if last is not None and 0 <= c.begin["t_ms"] - last <= window_ms:
                continue
        else:
            completed[c.caster] = c.done["t_ms"]
        out.append(c)
    return out


def _cast_occurrences(pull: _Pull, m: Mechanic, rows: pl.DataFrame) -> list[_Building]:
    rule = m.failure
    assert rule is not None
    castings = _castings(rows)
    if rule.rule == "cast_completed":
        castings = _without_repeats(castings, m.cluster_window_ms)
    deaths = _unit_times(pull, "death", "destroy")
    kicks = _unit_times(pull, "interrupt", ability_ids=m.ability_ids)
    took = [c.done["t_ms"] - c.begin["t_ms"] for c in castings if c.done is not None and c.done is not c.begin]
    longest = max(took, default=None)
    last_begin = {c.caster: c.begin["t_ms"] for c in castings}

    def stopped(c: _Casting) -> int | None:
        """When an unfinished cast was seen to stop: its caster dying, or being interrupted."""
        ends = [*deaths.get(c.caster, ()), *kicks.get(c.caster, ())]
        return min((t for t in ends if t >= c.begin["t_ms"]), default=None)

    def still_casting(c: _Casting) -> bool:
        """Unfinished, and nothing says it stopped: the pull ended while it may still have been going."""
        if c.done is not None or stopped(c) is not None or last_begin[c.caster] > c.begin["t_ms"]:
            return False
        return longest is None or pull.duration_ms - c.begin["t_ms"] <= longest + CAST_SLACK_MS

    out = []
    keyed = [(c.begin["t_ms"], c.begin["seq"], i) for i, c in enumerate(castings)]
    for group in _grouped(keyed, m.cluster_window_ms):
        members = [castings[i] for _, _, i in group]
        first = members[0].begin
        o = _Building(first["seq"], first["t_ms"], first["phase_id"])
        done = [c.done for c in members if c.done is not None]
        o.judged = _in_phase(rule, first["phase_id"])
        o.started, o.measured = len(members), len(done)
        o.unresolved = any(still_casting(c) for c in members)
        o.end_ms = max(_settled(c, stopped(c)) for c in members)
        for row in done:
            if row["is_failure"]:
                o.fail(row["seq"], row["t_ms"], None, pull.late(row["t_ms"]))
        out.append(o)
    return out


# ---------------------------------------------------------------------------
# Auras
# ---------------------------------------------------------------------------


def _applications(rule: FailureRule, rows: pl.DataFrame) -> pl.DataFrame:
    """The rows that put the mechanic's aura on someone the rule judges."""
    if rule.rule == "enemy_aura_applied":
        return rows.filter(type_is("applybuff") & ~pl.col("target_friendly"))
    types = {
        "debuff_duration_gt": ("applydebuff",),
        "debuff_duration_lt": ("applydebuff",),
        "debuff_stacks_gt": ("applydebuff", "applydebuffstack"),
        "aura_applied_within": ("applydebuff", "applybuff", "applydebuffstack", "applybuffstack"),
    }.get(rule.rule, ("applydebuff", "applybuff"))
    return rows.filter(type_is(*types) & pl.col("target_friendly"))


def _aura_occurrences(pull: _Pull, m: Mechanic, rows: pl.DataFrame) -> list[_Building]:
    rule = m.failure
    assert rule is not None
    removes: dict[tuple[int, int | None, int], list[int]] = {}
    for target, instance, ability, t in (
        rows.filter(type_is("removedebuff", "removebuff"))
        .select("target_id", "target_instance", "ability_id", "t_ms")
        .rows()
    ):
        removes.setdefault((target, instance, ability), []).append(t)
    applied = _applications(rule, rows).select(
        "t_ms", "seq", "target_id", "target_instance", "ability_id", "stack", "phase_id"
    )
    out: list[_Building] = []
    of_row: dict[int, _Building] = {}
    latest: dict[int, int] = {}  # player -> their latest application (``aura_applied_within``)
    for group in _grouped(applied.rows(), m.cluster_window_ms):
        t0, seq0, *_, phase0 = group[0]
        o = _Building(seq0, t0, phase0)
        o.judged = _in_phase(rule, phase0)
        for t, seq, target, instance, ability, stack, _phase in group:
            of_row[seq] = o
            o.end_ms = max(o.end_ms, t)
            end = next((u for u in removes.get((target, instance, ability), ()) if u >= t), None)
            duration = (pull.duration_ms if end is None else end) - t
            if rule.rule == "enemy_aura_applied":
                o.measured = max(o.measured or 0, duration)
                continue
            tally = o.players[target]
            chance = o.judged and has_chances(rule)
            if rule.rule == "debuff_duration_gt":
                tally.measured = max(tally.measured or 0, duration)
            elif rule.rule == "debuff_duration_lt":
                chance = chance and end is not None  # one still on at the pull's end is not judged
                if end is not None:
                    tally.measured = duration if tally.measured is None else min(tally.measured, duration)
            elif rule.rule == "debuff_stacks_gt":
                tally.measured = max(tally.measured or 0, stack or 1)
            elif rule.rule == "aura_applied_within":
                gap = min((t - u for other, u in latest.items() if other != target), default=None)
                chance = chance and gap is not None
                if gap is not None:
                    tally.measured = gap if tally.measured is None else min(tally.measured, gap)
                latest[target] = t
            tally.could = tally.could or chance
        out.append(o)

    for row in rows.filter(pl.col("is_failure")).select("seq", "t_ms", "target_id", "blamed_id", "phase_id").rows():
        seq, t, target, blamed, phase = row
        wave = of_row.get(seq)
        if wave is None:  # a failure on a later row: the latest application before it, on that unit
            wave = next((x for x in reversed(out) if x.t_ms <= t and (not x.players or target in x.players)), None)
        if wave is None:  # its application isn't in the log
            wave = _Building(seq, t, phase)
            out.append(wave)
        wave.judged = True
        wave.fail(seq, t, blamed, pull.late(t))
        if blamed is not None and has_chances(rule):
            wave.players[blamed].could = True
    return sorted(out, key=lambda o: (o.t_ms, o.seq))


# ---------------------------------------------------------------------------
# A pull
# ---------------------------------------------------------------------------


def mechanic_occurrences(r: PullRecords, only: Container[str] | None = None) -> list[MechanicOccurrence]:
    """
    Every occurrence in the pull, by encounter-file mechanic and then time. Mechanics without a failure rule have none,
    and a pull without an encounter file has none at all. Reads the annotated frame. ``only`` keeps the mechanics
    with those IDs.
    """
    if r.enc is None:
        return []
    pull = _Pull(r)
    out: list[MechanicOccurrence] = []
    for m in r.enc.mechanics:
        rule = m.failure
        if rule is None or (only is not None and m.id not in only):
            continue
        rows = pull.frame.filter(pl.col("mechanic_id") == m.id).sort("seq")
        if rows.is_empty():
            continue
        hits = rows.filter(is_hit())
        if rule.rule in _HIT_RULES:
            built = _hit_occurrences(pull, m, hits)
        else:
            if not hits.is_empty():
                damage = hits.select(_HIT_COLUMNS).to_dicts()
                whole = _Building(damage[0]["seq"], damage[0]["t_ms"], None)
                for h in damage:
                    _add_hit(pull, whole, rule, h)
                out.append(pull.finish(m, "damage", 0, whole))
            built = (_cast_occurrences if rule.rule in _CAST_RULES else _aura_occurrences)(pull, m, rows)
        out += [pull.finish(m, "judged", n, o) for n, o in enumerate(built, start=1)]
    return out
