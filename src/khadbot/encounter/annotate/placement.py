"""
encounter/annotate/placement.py

Where players stood, for failure rules: the ``range`` of a hit rule (how far the player hit stood from an NPC or
from another aura carrier) and ``per_cluster`` blame ``by: nearest_carrier`` (the carrier who stood nearest the
occurrence's victim).

Both read the pull's position table (``store.POSITION_SCHEMA``) with the rules in ``analysis/positions.py``: a
unit is sampled only where it is a row's resource actor, so every lookup takes the latest sample at or before the
moment within an age limit, and two samples are compared only when they are on the same map. A hit row carries
the hit player's own position, so a hit player's sample is usually 0 ms old. NPCs are sampled only on their own
swings and casts.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

import polars as pl

from khadbot.encounter.analysis.positions import Sample, distance_yd
from khadbot.encounter.annotate.frame import is_hit
from khadbot.encounter.config_files import HitRange, Mechanic

# Oldest player sample a placement accepts: the player hit, a carrier, an occurrence's victim. 99% of living
# players had a sample at most 0.8 s old at 501 Heroic Ula'tek mechanic moments (docs/wcl/positions.md), and a
# hit row carries the hit player's own position.
PLAYER_POSITION_MAX_AGE_MS = 1_000

# A player counts as a carrier from the aura's apply to this long after its remove: carriers of mechanics that
# erupt as the aura ends (Stygian Infection) lose it in the same instant as their last burst lands.
CARRIER_GRACE_MS = 1_500

RangeState = Literal["within", "beyond", "unplaced"]


@dataclass(frozen=True)
class Placement:
    """
    A hit's ``range_state``, the distance it was judged by and the hit player's sample it was measured from (both
    None when unplaced).
    """

    state: RangeState
    dist_yd: float | None = None
    sample: Sample | None = None


# ---------------------------------------------------------------------------
# Position tracks
# ---------------------------------------------------------------------------


class PositionTracks:
    """
    Per-unit (actor and instance) sample lists over part of a position table, for repeated as-of lookups. The
    pull timeline places its markers with it too, so a marker and a rule pick the same sample.
    """

    def __init__(self, positions: pl.DataFrame, actor_ids: Iterable[int]) -> None:
        table = positions.filter(pl.col("actor_id").is_in(list(set(actor_ids))))
        self._by_unit: dict[tuple[int, int | None], tuple[list[int], list[tuple[int, int, int | None]]]] = {}
        # The table is ordered by actor, instance, time, x, y; sort again so a hand-built table works too.
        ordered = table.sort(["actor_id", "instance", "t_ms"], maintain_order=True)
        for actor, inst, t, x, y, map_id in ordered.select("actor_id", "instance", "t_ms", "x", "y", "map_id").rows():
            times, rest = self._by_unit.setdefault((actor, inst), ([], []))
            times.append(t)
            rest.append((x, y, map_id))

    def units(self, actor_ids: set[int]) -> list[tuple[int, int | None]]:
        return [u for u in self._by_unit if u[0] in actor_ids]

    def at(self, unit: tuple[int, int | None], t_ms: int, max_age_ms: int | None) -> Sample | None:
        """The unit's latest sample at or before ``t_ms`` (the last of equal times), None if older than allowed."""
        track = self._by_unit.get(unit)
        if track is None:
            return None
        times, rest = track
        i = bisect_right(times, t_ms) - 1
        if i < 0 or (max_age_ms is not None and t_ms - times[i] > max_age_ms):
            return None
        x, y, map_id = rest[i]
        return Sample(
            t_ms=times[i], actor_id=unit[0], instance=unit[1], x=x, y=y, map_id=map_id, age_ms=t_ms - times[i]
        )

    def player_at(self, player: int, t_ms: int) -> Sample | None:
        return self.at((player, None), t_ms, PLAYER_POSITION_MAX_AGE_MS)


def _nearest(me: Sample, others: Iterable[Sample | None]) -> tuple[float, Sample] | None:
    """The nearest of ``others`` on ``me``'s map, with its distance in yards."""
    best: tuple[float, Sample] | None = None
    for s in others:
        d = distance_yd(me, s) if s is not None else None
        if d is not None and (best is None or d < best[0]):
            best = (d, s)  # type: ignore[assignment]  # s is a Sample when d is set
    return best


class Carriers:
    """
    Who carried a set of auras when, from their spans (``failures.carried_spans``: player -> ``(start, end)``): from
    ``min_age_ms`` after a span opens to ``grace_ms`` after it closes.
    """

    def __init__(
        self, spans: dict[int, list[tuple[int, int]]], *, grace_ms: int = CARRIER_GRACE_MS, min_age_ms: int = 0
    ) -> None:
        self._spans = spans
        self._grace_ms = grace_ms
        self._min_age_ms = min_age_ms

    @property
    def players(self) -> set[int]:
        """Every player who carried one of the auras at some point."""
        return set(self._spans)

    def carrying(self, player: int, t_ms: int) -> bool:
        """One of the auras on for at least ``min_age_ms`` at ``t_ms``, or removed at most ``grace_ms`` before it."""
        return any(
            start + self._min_age_ms <= t_ms <= end + self._grace_ms for start, end in self._spans.get(player, ())
        )


# ---------------------------------------------------------------------------
# Hit range
# ---------------------------------------------------------------------------


def hit_ranges(
    frame: pl.DataFrame,
    mech: Mechanic,
    game_ids: dict[int, int | None],
    positions: pl.DataFrame,
    carriers: Carriers | None,
) -> dict[int, Placement]:
    """
    For a mechanic whose rule has a ``range``, each hit's placement (row ``seq`` -> ``Placement``); empty otherwise.

    The player hit is placed by their latest sample at most ``PLAYER_POSITION_MAX_AGE_MS`` old. With
    ``npc_game_id`` the distance is from the hit's own source unit when it is that NPC, else from the nearest of
    its units, each by its latest sample (at most ``npc_max_age_ms`` old) and only when that sample is on the
    player's map. With ``aura_ids`` it is from the nearest other player of ``carriers`` carrying one at the hit. ``within``
    is at most ``limit_yd``, ``beyond`` farther, ``unplaced`` when the player or every reference has no usable
    sample.
    """
    if mech.failure is None or mech.failure.range is None:
        return {}
    spec: HitRange = mech.failure.range
    hits = frame.filter((pl.col("mechanic_id") == mech.id) & is_hit()).sort("seq")
    if hits.is_empty():
        return {}
    rows = hits.select("seq", "t_ms", "target_id", "source_id", "source_instance").rows()
    if spec.npc_game_id is not None:
        npc_ids = {a for a, g in game_ids.items() if g == spec.npc_game_id}
        refs: set[int] = npc_ids
    else:
        assert carriers is not None  # passed with aura_ids
        npc_ids = set()
        refs = carriers.players
    tracks = PositionTracks(positions, {r[2] for r in rows} | refs)
    units = tracks.units(npc_ids)
    out: dict[int, Placement] = {}
    for seq, t, target, source, source_inst in rows:
        me = tracks.player_at(target, t)
        if me is None:
            out[seq] = Placement("unplaced")
            continue
        if spec.npc_game_id is not None:
            own = (source, source_inst)
            chosen = [own] if own in units else units
            others = (tracks.at(u, t, spec.npc_max_age_ms) for u in chosen)
        else:
            others = (tracks.player_at(p, t) for p in refs if p != target and carriers.carrying(p, t))  # type: ignore[union-attr]
        best = _nearest(me, others)
        if best is None:
            out[seq] = Placement("unplaced")
            continue
        dist = best[0]
        out[seq] = Placement("within" if dist <= spec.limit_yd else "beyond", round(dist, 1), me)
    return out


def counted(spec: HitRange, placements: dict[int, Placement]) -> set[int]:
    """The hits a ``range`` lets its rule judge: placed, and on the side it names."""
    side = "within" if spec.within_yd is not None else "beyond"
    return {seq for seq, p in placements.items() if p.state == side}


# ---------------------------------------------------------------------------
# Nearest carrier
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CarrierBlame:
    """The carrier charged with one occurrence (None if nobody qualified) and why."""

    player: int | None
    state: Literal["alive", "no_position", "no_holder"]
    dist_yd: float | None = None  # from the reference victim, rounded to 0.1
    pos_age_ms: int | None = None  # age of the carrier's sample
    sample: Sample | None = None  # the carrier's sample the distance was measured from


def nearest_carriers(
    frame: pl.DataFrame,
    mech: Mechanic,
    positions: pl.DataFrame,
    carriers: Carriers,
    max_yd: float,
    dead_at: Callable[[int, int], bool],
) -> dict[int, CarrierBlame]:
    """
    Occurrence's first hit ``seq`` -> the carrier charged with it.

    The reference victim is the occurrence's first player hit who isn't carrying at their hit, else its first
    player hit; the moment is that hit. Candidates are the ``carriers`` carrying then (the victim too, at 0 yd) and
    not dead, placed by their latest sample at most ``PLAYER_POSITION_MAX_AGE_MS`` old on the victim's map. The
    nearest within ``max_yd`` is charged (``alive``). ``no_position`` when nobody qualifies and the victim or a
    candidate couldn't be placed; ``no_holder`` when nobody qualifies otherwise.
    """
    hits = frame.filter((pl.col("mechanic_id") == mech.id) & is_hit()).sort("seq")
    if hits.is_empty():
        return {}
    clusters: dict[int, list[tuple[int, int, int]]] = {}
    for seq, t, target, cluster in hits.select("seq", "t_ms", "target_id", "cluster_id").rows():
        clusters.setdefault(cluster, []).append((seq, t, target))
    tracks = PositionTracks(positions, set(hits["target_id"].to_list()) | carriers.players)
    out: dict[int, CarrierBlame] = {}
    for occurrence in clusters.values():
        first_seq = occurrence[0][0]
        _, t, victim = next(((s, t, v) for s, t, v in occurrence if not carriers.carrying(v, t)), occurrence[0])
        me = tracks.player_at(victim, t)
        now = [p for p in carriers.players if carriers.carrying(p, t) and not dead_at(p, t)]
        if me is None:
            out[first_seq] = CarrierBlame(None, "no_position" if now else "no_holder")
            continue
        placed: list[tuple[float, Sample]] = []
        unplaced = False
        for p in now:
            s = me if p == victim else tracks.player_at(p, t)
            d = distance_yd(me, s) if s is not None else None
            if d is None:
                unplaced = True
            else:
                placed.append((d, s))  # type: ignore[arg-type]  # s is a Sample when d is set
        near = sorted((x for x in placed if x[0] <= max_yd), key=lambda x: (x[0], x[1].actor_id))
        if near:
            d, s = near[0]
            out[first_seq] = CarrierBlame(s.actor_id, "alive", round(d, 1), s.age_ms, s)
        else:
            out[first_seq] = CarrierBlame(None, "no_position" if unplaced else "no_holder")
    return out


__all__ = [
    "CARRIER_GRACE_MS",
    "PLAYER_POSITION_MAX_AGE_MS",
    "PositionTracks",
    "CarrierBlame",
    "Placement",
    "RangeState",
    "Carriers",
    "counted",
    "hit_ranges",
    "nearest_carriers",
]
