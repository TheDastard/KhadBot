"""
encounter/scene/placed.py

The spells the raid puts on the floor or casts around themselves: where each was, how sure that is, and who it reached.
The replay list's ``placed`` (``config/registries/replay_utility.yaml``) says how each is found:

- ``fit``: the log never states the spot, but the spell's buff says who stood in it, so a ring of its known size is
  fitted to the players' positions (``ring_fit``). It counts only when the centre is pinned down.
- ``caster``: it is centred on the caster, so it is where the caster stood at the cast. They may walk off; it stays.
- ``cast_from``: the log shows only where it was cast from, which is not where it landed.

A spell whose place isn't known has no spot, and says so: the caster's place never stands in for it. A totem moved by its
caster has a spot for each place it stood. The caster's talents or spec settle its size and time (``reach``); one that
stays open is never drawn or counted down. The figures behind the windows below are in
``docs/encounter/replay-placed.md``.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.positions import UNITS_PER_YARD, to_world
from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import PlacedSpellEntry
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.reach import Reach, reach_of, specs_of
from khadbot.encounter.scene.ring_fit import MIN_INSIDE, SAMPLE_SCHEMA, RingAsk, RingFit, fit_rings

PLACED_VERSION = 3  # part of the scene's ETag: raise it when the same rows give another answer

STEP_MS = 250
MAX_GAP_MS = 1200  # a player's place is read between two samples at most this far apart
BUFF_LAG_MS = 400  # around a buff's gain and loss, which are logged a little after the step in or out
LANDING_MS = 400  # after the cast or the move, before everyone standing in it has the buff
LANDING_MOVED_MS = 700
ENDING_MS = 300  # before the end, where the buffs start to drop
LINGER_MS = 1000  # how long after the spell's end its buffs can still drop
SPILL_MS = 200  # a buff can be logged just before the cast that gave it
TOGETHER_MS = 300  # buffs dropped this close together dropped because the spell ended

GOOD_MISFIT = 0.02
PINNED_YD = 5.0  # a spot whose centre could be farther off than this isn't served
PINNED_MISFIT = 0.05
WORST_MISFIT = 0.10  # beyond this the ring doesn't describe who had the buff

Found = Literal["fitted", "caster"]
PlaceKnown = Literal["known", "part", "unknown", "wide"]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class PlacedSpot(BaseModel):
    """A known place a spell stood, and how it is known."""

    from_ms: int = Field(description="When it was put there, ms from fight start: the cast, or the cast that moved it")
    to_ms: int | None = Field(
        description="When it was gone or moved on, ms from fight start; null for a spell that is over at once"
    )
    at: Spot
    found: Found = Field(description="`fitted`: worked out from who had its buff; `caster`: centred on the caster")
    fit: Literal["good", "loose"] | None = Field(
        description="For a `fitted` spot: `loose` when the ring misjudges some players (`misfit_pct`) or could have "
        "another size. Its place is sure to within `spread_yd` either way"
    )
    misfit_pct: float | None = Field(description="Share of the samples a `fitted` ring puts on the wrong side")
    spread_yd: float | None = Field(
        description="How far from `at` the centre of a `fitted` ring can be, at any size it can have, and match the "
        "players almost as well: 5 at most"
    )


class PlacedSpell(BaseModel):
    """One cast of a spell the raid put on the floor or cast around themselves."""

    event_ref: Ref = Field(description="Evidence ref of the cast")
    t_ms: int = Field(description="ms from fight start")
    ability_id: int
    by: int = Field(description="Actor ID of the player who cast it")
    end_ms: int | None = Field(
        description="When it was gone, ms from fight start: when its buffs dropped together, else its normal time "
        "after the cast. The shortest it can have been when talents change that time and nothing says which it was "
        "(`length_ms` null). Null for a spell that is over at once"
    )
    length_ms: int | None = Field(
        description="How long it normally stands, for a countdown. Null when not settled, and for a spell over at once"
    )
    radius_yd: float | None = Field(
        description="The ring to draw. Null when there is none: no spot, a size that isn't settled (`sizes_yd`), or a "
        "spell that covers most of a room"
    )
    sizes_yd: list[float] = Field(
        description="Every radius it can have had, largest first: one when settled. Empty when not known, and for a "
        "spell that covers most of a room"
    )
    range_yd: float | None = Field(
        description="How far it can be cast, before another player's buffs. Null on or around the caster, and when not "
        "settled"
    )
    talents_known: bool = Field(
        description="Whether the pull was loaded with the caster's talents. Without them the sizes and times come from "
        "their spec at most, so more is left open"
    )
    place: PlaceKnown = Field(
        description="`known`: `spots` says where it was the whole time; `part`: only some of the time, as when its "
        "caster moved it; `unknown`: who cast it and when is all the log shows, so draw nothing; `wide`: over at once "
        "and covers most of a room, so its place says nothing"
    )
    spots: list[PlacedSpot] = Field(description="The places it is known to have stood, in order")
    reached: list[int] | None = Field(
        description="Actor IDs of the players who had this spell's buff at some moment, ascending. Null when the pull "
        "was stored without the buff, or can't tie anyone to this one of two standing at once. Someone who can't be tied "
        "to one of the two is in neither"
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


class Cover(NamedTuple):
    """One stretch of a player having a spell's buff."""

    player: int
    start: int
    end: int
    by: int | None  # the player whose spell gave it, when the log says
    totem: bool = False  # it came from a totem of theirs, not from the player


@dataclass
class _Stretch:
    """A cast's time in one place."""

    start: int
    stop: int
    lands: int  # when everyone standing in it has the buff


@dataclass
class _Cast:
    seq: int
    t: int
    by: int
    entry: PlacedSpellEntry
    moves: list[int]  # when its caster cast something that moves it, once this was cast
    reach: Reach = field(default_factory=Reach)
    lengths: tuple[int, ...] = ()  # ms, shortest first: how long it can have stood; none for a spell over at once
    end: int = 0
    stretches: list[_Stretch] = field(default_factory=list)
    covers: list[Cover] = field(default_factory=list)
    beside: list[_Cast] = field(default_factory=list)  # casts of the spell its buffs can't be told from

    @property
    def stands(self) -> int:
        """The longest it can have stood, 0 for a spell that is over at once."""
        return self.lengths[-1] if self.lengths else 0

    def gone(self) -> int:
        """When no buff of it can be left."""
        return self.t + self.stands + LINGER_MS

    def alone(self, t: int) -> bool:
        return not any(o.t - SPILL_MS <= t <= o.gone() for o in self.beside)


def _casts(src: SceneSource, entries: Mapping[int, PlacedSpellEntry]) -> list[_Cast]:
    movers = {spell for e in entries.values() for spell in e.moved_by}
    rows = (
        src.events.filter(pl.col("ability_id").is_in([*entries, *movers]))  # first and alone: it leaves few rows
        .filter(
            type_is("cast") & (pl.col("data_type") == "Casts") & pl.col("source_id").is_in(src.pull.friendly_player_ids)
        )
        .sort("seq")
        .select("seq", "t_ms", "source_id", "ability_id")
        .rows()
    )
    out = []
    for seq, t, by, ability in rows:
        entry = entries.get(ability)
        if entry is None:
            continue
        out.append(
            _Cast(seq, t, by, entry, [m for _, m, who, a in rows if who == by and a in entry.moved_by and m > t])
        )
    specs = specs_of(src, {c.by for c in out})
    known: dict[tuple[int, int], Reach] = {}
    for cast in out:
        key = (cast.by, cast.entry.spell_id)
        if key not in known:
            known[key] = reach_of(src, cast.entry, src.builds.get(cast.by), specs.get(cast.by))
        cast.reach = known[key]
        cast.lengths = cast.reach.lengths_ms
    return out


def _covers(src: SceneSource, entries: Iterable[PlacedSpellEntry]) -> dict[int, list[Cover]]:
    """
    Who had each spell's buff and when, by the spell's ID: from the stored Buffs rows, and from the movement buffs the
    replay fetches for itself. A buff in both counts once.
    """
    spell_of = {aura: e.spell_id for e in entries for aura in e.aura_ids}
    columns = ("type", "t_ms", "target_id", "ability_id", "source_id", "source_instance")
    rows = (
        src.events.filter(pl.col("ability_id").is_in(list(spell_of)))
        .filter(
            type_is("applybuff", "removebuff")
            & (pl.col("data_type") == "Buffs")
            & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        )
        .sort("seq")
        .with_columns(pl.col("type").cast(pl.Utf8))
        .select(columns)
    )
    if src.movement_auras is not None:
        moved = src.movement_auras.filter(
            pl.col("ability_id").is_in(list(spell_of))
            & pl.col("type").is_in(["applybuff", "removebuff"])
            & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        ).select(columns)
        rows = pl.concat([rows, moved]).unique(maintain_order=True).sort("t_ms", maintain_order=True)
    since: dict[tuple[int, int, int | None, int | None], int] = {}
    out: dict[int, list[Cover]] = defaultdict(list)

    def cover(player: int, start: int, end: int, source: int | None) -> Cover:
        by = src.player_behind(source)
        return Cover(player, start, end, by, totem=by is not None and by != source)

    for kind, t, *key in rows.iter_rows():
        player, aura, source, instance = key
        held = (player, aura, source, instance)
        if kind == "applybuff":
            since.setdefault(held, t)
        elif held in since:
            out[spell_of[aura]].append(cover(player, since.pop(held), t, source))
    for (player, aura, source, _), start in since.items():
        out[spell_of[aura]].append(cover(player, start, src.pull.duration_ms, source))
    return out


# ---------------------------------------------------------------------------
# Which cast a buff came from
# ---------------------------------------------------------------------------


def _tie(casts: Sequence[_Cast], covers: Sequence[Cover]) -> None:
    """
    Give each cast of one spell its buffs. A buff that names its giver belongs to their latest cast. One that doesn't
    belongs to every cast it can be from; casts standing at once are then ``beside`` each other.

    A buff starts within the time the spell normally stands. A totem whose time isn't known gives its buff for longer
    than that allows, so for one the latest cast is all that counts.
    """
    named = [c for c in covers if c.by is not None]
    unnamed = [c for c in covers if c.by is None]
    for i, cast in enumerate(casts):
        window = (cast.t - SPILL_MS, cast.gone())
        later = min((o.t - SPILL_MS for o in casts[i + 1 :] if o.by == cast.by), default=math.inf)
        cast.covers = [
            c
            for c in named
            if c.by == cast.by
            and window[0] <= c.start < later
            and (c.start <= window[1] or (c.totem and not cast.stands))
        ]
        if unnamed:
            cast.beside = [o for o in casts if o is not cast and o.t - SPILL_MS <= cast.gone() and cast.t <= o.gone()]
            cast.covers += [
                c
                for c in unnamed
                if c.start <= window[1] and (c.end > cast.t + BUFF_LAG_MS if cast.beside else c.start >= window[0])
            ]


def _set_times(cast: _Cast, pull_ms: int) -> None:
    """
    When a cast ended, and its stretches: the shortest time it can have stood, or earlier when the buffs of those
    standing in it dropped together before that.
    """
    cast.end = min(cast.t + (cast.lengths[0] if cast.lengths else 0), pull_ms)
    if cast.entry.find == "fit" and cast.covers and not cast.beside:
        last = max(c.end for c in cast.covers)
        if cast.t < last < cast.end and sum(last - c.end <= TOGETHER_MS for c in cast.covers) > 1:
            cast.end = last
    moves = [m for m in cast.moves if m < cast.end]
    cast.stretches = [
        _Stretch(start, stop, start + (LANDING_MOVED_MS if i else LANDING_MS))
        for i, (start, stop) in enumerate(zip([cast.t, *moves], [*moves, cast.end], strict=True))
    ]


# ---------------------------------------------------------------------------
# Where the players were
# ---------------------------------------------------------------------------


def _places(positions: pl.DataFrame, wanted: pl.DataFrame) -> pl.DataFrame:
    """``wanted`` (``player``, ``t`` and more) with where each player was, in WCL's units and between two samples.
    Rows the log can't place are gone."""
    # Lazy, so the joins and what surrounds them run as one query.
    track = positions.lazy().select(player=pl.col("actor_id"), at="t_ms", x="x", y="y", map="map_id").sort("at")
    player_type = positions.schema["actor_id"]
    ends = [
        track.rename({c: f"{c}_{side}" for c in ("at", "x", "y", "map")}).with_columns(t=pl.col(f"at_{side}"))
        for side in ("a", "b")
    ]
    out = wanted.lazy().with_columns(pl.col("player").cast(player_type), pl.col("t").cast(pl.Int32)).sort("t")
    for ends_side, strategy in zip(ends, ("backward", "forward"), strict=True):
        out = out.join_asof(ends_side, on="t", by="player", strategy=strategy, check_sortedness=False)  # type: ignore[arg-type]
    span = pl.col("at_b") - pl.col("at_a")
    part = pl.when(span > 0).then((pl.col("t") - pl.col("at_a")) / span).otherwise(0.0)
    return (
        out.filter((span <= MAX_GAP_MS) & (pl.col("map_a") == pl.col("map_b")))
        .select(
            *wanted.columns,
            x=pl.col("x_a") + (pl.col("x_b") - pl.col("x_a")) * part,
            y=pl.col("y_a") + (pl.col("y_b") - pl.col("y_a")) * part,
            map="map_a",
        )
        .collect()
    )


def _deaths(src: SceneSource) -> dict[int, list[int]]:
    rows = src.events.filter(type_is("death") & pl.col("target_id").is_in(src.pull.friendly_player_ids))
    out: dict[int, list[int]] = defaultdict(list)
    for t, player in rows.select("t_ms", "target_id").iter_rows():
        out[player].append(t)
    return out


def _moments(cast: _Cast, players: Sequence[int], deaths: Mapping[int, list[int]]) -> list[tuple[int, int, int, bool]]:
    """
    (stretch, player, time, had the buff) at every step a player's side of the ring is sure: not while a buff may be
    lagging, not for the dead. Someone with the buff is alive, whatever the log said before.
    """
    held: dict[int, list[Cover]] = defaultdict(list)
    for c in cast.covers:
        held[c.player].append(c)
    out = []
    for i, stretch in enumerate(cast.stretches):
        times = range(stretch.lands, stretch.stop - ENDING_MS + 1, STEP_MS)
        for player in players:
            buffs = held.get(player, ())
            died = min((d - ENDING_MS for d in deaths.get(player, ())), default=stretch.stop)
            if not buffs:
                out += [(i, player, t, False) for t in times if t < died]
                continue
            spans = [(c.start, c.end) for c in buffs]
            for t in times:
                inside = False
                for on, off in spans:
                    if -BUFF_LAG_MS < t - on < BUFF_LAG_MS or -BUFF_LAG_MS < t - off < BUFF_LAG_MS:
                        break
                    inside = inside or on <= t <= off
                else:
                    if inside or t < died:
                        out.append((i, player, t, inside))
    return out


# ---------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Ring:
    fit: RingFit  # in yards on WCL's axes
    uimap_id: int

    def pinned(self) -> bool:
        """Whether the ring says where the spell was: no centre that fits as well is far from it, at any size."""
        return self.fit.spread <= PINNED_YD and self.fit.misfit <= PINNED_MISFIT

    def holds(self, x: float, y: float, uimap_id: int) -> bool:
        apart = (x / UNITS_PER_YARD - self.fit.x) ** 2 + (y / UNITS_PER_YARD - self.fit.y) ** 2
        return uimap_id == self.uimap_id and apart <= self.fit.radius**2


_Rings = dict[tuple[int, int], _Ring]  # by the cast's place in the list and its stretch

_MOMENTS = {"cast": pl.Int64(), "stretch": pl.Int64(), "player": pl.Int32(), "t": pl.Int32(), "inside": pl.Boolean()}


def _all_moments(src: SceneSource, casts: Sequence[_Cast]) -> pl.DataFrame:
    """The ``_moments`` of each cast that needs them, with whether the spell stood ``alone`` then."""
    deaths = _deaths(src)
    rows = []
    for i, cast in enumerate(casts):
        if cast.covers and (cast.entry.find == "fit" or cast.beside):
            found = _moments(cast, src.pull.friendly_player_ids, deaths)
            shared = {t for t in {m[2] for m in found} if not cast.alone(t)} if cast.beside else ()
            rows += [(i, k, player, t, inside, t not in shared) for k, player, t, inside in found]
    return pl.DataFrame(rows, schema={**_MOMENTS, "alone": pl.Boolean()}, orient="row")


def _rings(casts: Sequence[_Cast], placed: pl.DataFrame) -> _Rings:
    """
    The ring of each stretch that has one. Only moments the spell stood alone count, and only those on the map most of
    the players inside were on: coordinates on two maps share no frame.
    """
    alone = placed.filter("alone")
    maps = (
        alone.filter("inside")
        .group_by("cast", "stretch", "map")
        .len()
        .filter(pl.col("len") >= MIN_INSIDE)
        .sort("cast", "stretch", "len", "map", descending=[False, False, True, False])
        .unique(["cast", "stretch"], keep="first", maintain_order=True)
    )
    maps = maps.filter(pl.Series([casts[i].entry.find == "fit" for i in maps["cast"]], dtype=pl.Boolean))
    if maps.is_empty():
        return {}
    maps = maps.select(pl.row_index("spot").cast(SAMPLE_SCHEMA["spot"]), "cast", "stretch", "map")
    samples = alone.join(maps, on=["cast", "stretch", "map"]).select(
        "spot", pl.col("x") / UNITS_PER_YARD, pl.col("y") / UNITS_PER_YARD, "inside"
    )
    sizes: dict[tuple[int, int], int] = {}
    asks: list[RingAsk] = []
    for spot, i in maps.select("spot", "cast").iter_rows():
        cast = casts[i]
        # One player's talents, and so the spell's size, don't change during a pull.
        size_group = sizes.setdefault((cast.by, cast.entry.spell_id), len(sizes))
        asks.append(RingAsk(spot, size_group, cast.reach.radii_yd))
    fits = fit_rings(samples, asks)
    return {
        (i, stretch): _Ring(fits[spot], uimap_id)
        for spot, i, stretch, uimap_id in maps.iter_rows()
        if fits[spot].misfit <= WORST_MISFIT
    }


# ---------------------------------------------------------------------------
# Who it reached
# ---------------------------------------------------------------------------


def _reached(casts: Sequence[_Cast], moments: pl.DataFrame, placed: pl.DataFrame, rings: _Rings) -> list[set[int]]:
    """
    The players with each cast's buff. While two spells stand whose buffs can't be told apart, a player counts for the
    one whose ring they stand in, if they stand in no other and every other has a ring to rule out.
    """
    out = [set() if cast.beside else {c.player for c in cast.covers} for cast in casts]
    if not any(cast.beside for cast in casts):
        return out
    index = {id(cast): i for i, cast in enumerate(casts)}

    def ring(i: int, t: int) -> _Ring | None:
        stretch = max((k for k, s in enumerate(casts[i].stretches) if s.start <= t), default=0)
        return rings.get((i, stretch))

    for i, player in moments.filter(pl.col("inside") & pl.col("alone")).select("cast", "player").unique().iter_rows():
        out[i].add(player)
    shared = placed.filter(pl.col("inside") & ~pl.col("alone")).select("cast", "player", "t", "x", "y", "map")
    for i, player, t, *place in shared.iter_rows():
        own = ring(i, t)
        others = [ring(index[id(o)], t) for o in casts[i].beside if o.t - SPILL_MS <= t <= o.gone()]
        if own is not None and own.holds(*place) and all(o is not None and not o.holds(*place) for o in others):
            out[i].add(player)
    return out


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def _spot(x: float, y: float, uimap_id: int) -> Spot:
    wx, wy = to_world(x, y)
    return Spot(x=round(wx, 1) + 0.0, y=round(wy, 1) + 0.0, uimap_id=uimap_id)


def _placed_spot(cast: _Cast, stretch: int, ring: _Ring | None, stood: Spot | None) -> PlacedSpot | None:
    """Where the cast was in one of its stretches; None when not known. ``stood`` is where the caster was at its start."""
    span = cast.stretches[stretch]
    to_ms = span.stop if cast.lengths else None
    if cast.entry.find == "caster":
        if stretch or stood is None:  # a totem its caster moved is no longer around them
            return None
        return PlacedSpot(
            from_ms=span.start, to_ms=to_ms, at=stood, found="caster", fit=None, misfit_pct=None, spread_yd=None
        )
    if cast.entry.find != "fit" or ring is None or not ring.pinned():
        return None
    fit = ring.fit
    good = fit.misfit < GOOD_MISFIT and len(fit.radii) == 1 and cast.reach.radii_complete
    return PlacedSpot(
        from_ms=span.start,
        to_ms=to_ms,
        at=_spot(fit.x * UNITS_PER_YARD, fit.y * UNITS_PER_YARD, ring.uimap_id),
        found="fitted",
        fit="good" if good else "loose",
        misfit_pct=round(fit.misfit * 100, 1),
        spread_yd=round(fit.spread, 1),
    )


def _sizes(cast: _Cast, rings: Sequence[_Ring]) -> list[float]:
    """The sizes the cast can have had: the ones its rings fit, or the ones its caster's talents allow."""
    if not cast.reach.radii_complete:
        return []
    return list(rings[0].fit.radii if rings else cast.reach.radii_yd)


def _placed_spell(
    src: SceneSource, cast: _Cast, rings: Mapping[int, _Ring], stood: Mapping[int, Spot], reached: list[int] | None
) -> PlacedSpell:
    """``rings`` and ``stood`` are by the cast's stretch."""
    entry = cast.entry
    places = [_placed_spot(cast, k, rings.get(k), stood.get(k)) for k in range(len(cast.stretches))]
    spots = [p for p in places if p is not None]
    place: PlaceKnown = "known" if len(spots) == len(places) else "part" if spots else "unknown"
    if entry.find == "caster" and not cast.lengths and not entry.radii_yd:
        spots, place = [], "wide"
    sizes = _sizes(cast, list(rings.values()))
    return PlacedSpell(
        event_ref=make_ref(src.pull.pull_key, "event", cast.seq),
        t_ms=cast.t,
        ability_id=entry.spell_id,
        by=cast.by,
        end_ms=cast.end if cast.lengths else None,
        length_ms=cast.lengths[0] if len(cast.lengths) == 1 and cast.reach.lengths_complete else None,
        radius_yd=sizes[0] if spots and len(sizes) == 1 else None,
        sizes_yd=sizes,
        range_yd=cast.reach.range_yd,
        talents_known=cast.by in src.builds,
        place=place,
        spots=spots,
        reached=reached,
    )


def build_placed(src: SceneSource) -> tuple[list[PlacedSpell], list[SceneGap]]:
    """The pull's casts of the ``placed`` spells in log order, and the gap when their or their buffs' rows were cut."""
    entries = {e.spell_id: e for e in src.replay_utility.placed}
    casts = _casts(src, entries)
    covers = _covers(src, entries.values())
    for spell_id in entries:
        _tie([c for c in casts if c.entry.spell_id == spell_id], covers.get(spell_id, []))
    for cast in casts:
        _set_times(cast, src.pull.duration_ms)

    moments = _all_moments(src, casts)
    starts = pl.DataFrame(
        [(i, k, cast.by, s.start) for i, cast in enumerate(casts) for k, s in enumerate(cast.stretches)],
        schema={name: _MOMENTS[name] for name in ("cast", "stretch", "player", "t")},
        orient="row",
    )
    track = src.positions.filter(pl.col("actor_id").is_in(src.pull.friendly_player_ids))
    places = _places(track, pl.concat([moments, starts], how="diagonal"))
    placed = places.filter(pl.col("inside").is_not_null())
    casters = places.filter(pl.col("inside").is_null()).select("cast", "stretch", "x", "y", "map")
    stood = {(i, k): _spot(x, y, uimap_id) for i, k, x, y, uimap_id in casters.iter_rows()}
    rings = _rings(casts, placed)
    reached = _reached(casts, moments, placed, rings)

    out = []
    for i, cast in enumerate(casts):
        # Nobody is an answer only when the pull has the buff at all and no other spell stood beside this one.
        told = reached[i] or (covers.get(cast.entry.spell_id) and not cast.beside)
        of_cast = {k: ring for (n, k), ring in rings.items() if n == i}
        where = {k: spot for (n, k), spot in stood.items() if n == i}
        out.append(_placed_spell(src, cast, of_cast, where, sorted(reached[i]) if told else None))
    cut = bool(src.truncated & {"Casts", "Buffs"})
    return out, [SceneGap(section="placed", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["PLACED_VERSION", "Cover", "Found", "PlaceKnown", "PlacedSpell", "PlacedSpot", "build_placed"]
