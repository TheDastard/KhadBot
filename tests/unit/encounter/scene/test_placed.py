"""
tests/unit/encounter/scene/test_placed.py

``encounter.scene.placed`` on made-up players who walk through rings of a known place: what is found, how sure it says
it is, and who it reached.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import polars as pl
import pytest
from pydantic import ValidationError

from khadbot.encounter.config_files import (
    PlacedSpellEntry,
    ReplayUtility,
    SpellReaches,
    load_cooldowns,
    load_replay_auras,
    load_replay_utility,
    parse_replay_utility,
)
from khadbot.encounter.models import Actor, PlayerBuild, Pull
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.placed import PlacedSpell, PlacedSpot, build_placed
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA, REPLAY_AURA_SCHEMA
from khadbot.errors import ConfigurationError

PULL_MS = 30_000
MAP, OTHER_MAP = 7, 8
PLAYERS = list(range(1, 13))
SHAMAN, SECOND_SHAMAN = 1, 2
TOTEM, SECOND_TOTEM, BOSS, ENVIRONMENT = 21, 22, 30, -1

LINK, LINK_BUFF, MOVE = 900_801, 900_802, 900_803
ZONE, ZONE_BUFF = 900_811, 900_812
DARK, TIDE, RALLY, RALLY_BUFF, ROAR, VORTEX = 900_821, 900_831, 900_841, 900_842, 900_851, 900_861


def entry(spell_id: int, find: str, **more) -> PlacedSpellEntry:
    return PlacedSpellEntry.model_validate(
        {"spell_id": spell_id, "name": "Made up", "class": "Shaman", "find": find, "source": "made up", **more}
    )


SPELLS = [
    entry(LINK, "fit", aura_ids=[LINK_BUFF], radii_yd=[10], stands_s=[6], moved_by=[MOVE]),
    entry(ZONE, "fit", aura_ids=[ZONE_BUFF], radii_yd=[8], stands_s=[8]),
    entry(DARK, "caster", radii_yd=[8], stands_s=[8]),
    entry(TIDE, "caster", stands_s=[10], moved_by=[MOVE]),
    entry(RALLY, "caster", aura_ids=[RALLY_BUFF]),
    entry(ROAR, "caster", radii_yd=[15]),
    entry(VORTEX, "cast_from", stands_s=[10]),
]


def _actor(actor_id: int, kind: str, owner: int | None = None) -> Actor:
    return Actor(
        actor_id=actor_id,
        name=f"{kind} {actor_id}",
        kind=kind,  # type: ignore[arg-type]
        wcl_type=None,
        sub_type=None,
        owner_id=owner,
        game_id=None,
    )


ACTORS = [
    *(_actor(p, "player") for p in PLAYERS),
    _actor(TOTEM, "pet", owner=SHAMAN),
    _actor(SECOND_TOTEM, "pet", owner=SECOND_SHAMAN),
    _actor(BOSS, "boss"),
    _actor(ENVIRONMENT, "npc"),
]
PULL = Pull(
    report_code="MADEUP01",
    fight_id=1,
    encounter_id=1,
    encounter_name="Made up",
    difficulty=4,
    kill=False,
    start_ms=0,
    end_ms=PULL_MS,
    duration_ms=PULL_MS,
    last_phase=None,
    boss_pct=None,
    friendly_player_ids=PLAYERS,
)

# ---------------------------------------------------------------------------
# Made-up players
# ---------------------------------------------------------------------------

Place = tuple[float, float]  # yards, on WCL's axes
Walk = Callable[[int], Place]


def pacing(player: int, around: Place = (0, 0), reach: float = 18) -> Walk:
    """Back and forth through ``around`` on a line of its own, crossing a ring there now and then."""
    angle = math.pi * player / len(PLAYERS)

    def at(t: int) -> Place:
        along = reach * math.sin(2 * math.pi * (t / 16_000 + player / 7))
        return around[0] + along * math.cos(angle), around[1] + along * math.sin(angle)

    return at


def standing(x: float, y: float) -> Walk:
    return lambda t: (x, y)


def everyone(walk: Callable[[int], Walk]) -> dict[int, Walk]:
    return {p: walk(p) for p in PLAYERS}


def cast(t: int, ability: int, by: int = SHAMAN) -> dict:
    return {
        "t_ms": t,
        "data_type": "Casts",
        "type": "cast",
        "source_id": by,
        "target_id": ENVIRONMENT,
        "ability_id": ability,
    }


def buff(start: int, end: int | None, player: int, ability: int, source: int) -> list[dict]:
    row = {"data_type": "Buffs", "source_id": source, "target_id": player, "ability_id": ability}
    on = {**row, "t_ms": start, "type": "applybuff"}
    return [on] if end is None else [on, {**row, "t_ms": end, "type": "removebuff"}]


def buffs(
    walks: dict[int, Walk],
    centre: Place,
    radius: float,
    start: int,
    end: int,
    ability: int,
    source: int,
    lag: int = 50,
) -> list[dict]:
    """The buffs a ring gives the players walking through it, logged ``lag`` after each step in or out."""
    out = []
    for player, walk in walks.items():
        since = None
        for t in range(start, end + 1, 10):
            inside = t < end and math.dist(walk(t), centre) <= radius
            if inside and since is None:
                since = t
            elif not inside and since is not None:
                out += buff(since + lag, t + lag, player, ability, source)
                since = None
    return out


def build(
    rows: list[dict],
    walks: dict[int, Walk],
    maps: dict[int, int] | None = None,
    truncated: list[str] | None = None,
    spells: list[PlacedSpellEntry] = SPELLS,
    movement: list[tuple] | None = None,
    reach: SpellReaches | None = None,
    builds: list[PlayerBuild] | None = None,
) -> tuple[list[PlacedSpell], list[SceneGap]]:
    blank = dict.fromkeys(EVENT_SCHEMA)
    ordered = sorted(rows, key=lambda r: r["t_ms"])
    events = pl.DataFrame([{**blank, "seq": i, **r} for i, r in enumerate(ordered)], schema=EVENT_SCHEMA)
    samples = [
        (t, p, None, round(walk(t)[0] * 100), round(walk(t)[1] * 100), (maps or {}).get(p, MAP))
        for p, walk in walks.items()
        for t in range(0, PULL_MS + 1, 200)
    ]
    positions = pl.DataFrame(samples, schema=POSITION_SCHEMA, orient="row")
    lists = ReplayUtility(placed=spells)
    auras = None if movement is None else pl.DataFrame(movement, schema=REPLAY_AURA_SCHEMA, orient="row")
    return build_placed(
        SceneSource.of(
            PULL,
            events,
            positions,
            ACTORS,
            {},
            None,
            truncated or [],
            [],
            lists,
            movement_auras=auras,
            reach=reach,
            builds=builds,
        )
    )


def placed(rows: list[dict], walks: dict[int, Walk], **more) -> list[PlacedSpell]:
    return build(rows, walks, **more)[0]


def off_by(spot: PlacedSpot, centre: Place) -> float:
    """Yards between a served spot and a place on WCL's axes."""
    return math.dist((-spot.at.y, spot.at.x), centre)


# ---------------------------------------------------------------------------
# Fitted spots
# ---------------------------------------------------------------------------


def test_a_totem_is_found_from_who_had_its_buff():
    walks = {**everyone(pacing), 12: standing(40, 40)}
    [spell] = placed([cast(5_000, LINK), *buffs(walks, (3, -2), 10, 5_000, 11_000, LINK_BUFF, TOTEM)], walks)
    [spot] = spell.spots
    assert off_by(spot, (3, -2)) < 1.5
    assert spot.at.uimap_id == MAP
    assert (spot.from_ms, spot.to_ms, spot.found, spot.fit) == (5_000, 11_000, "fitted", "good")
    assert (spell.place, spell.sizes_yd, spell.talents_known) == ("known", [10], False)
    assert spot.misfit_pct is not None and spot.misfit_pct < 2
    assert spot.spread_yd is not None and spot.spread_yd <= 5
    assert (spell.t_ms, spell.end_ms, spell.length_ms, spell.radius_yd) == (5_000, 11_000, 6_000, 10)
    assert (spell.by, spell.ability_id) == (SHAMAN, LINK)
    assert spell.event_ref == "ev:MADEUP01:1:event:0"
    assert spell.reached == [p for p in PLAYERS if p != 12]


def test_a_spot_that_could_be_elsewhere_is_not_served():
    walks = everyone(lambda p: pacing(p, reach=3))  # nobody ever leaves the ring, so it could be yards off
    [spell] = placed([cast(5_000, LINK), *buffs(walks, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM)], walks)
    assert (spell.spots, spell.place, spell.radius_yd) == ([], "unknown", None)
    assert (spell.t_ms, spell.end_ms, spell.reached) == (5_000, 11_000, PLAYERS)


# Players stand 9.5 and 13.5 yd out, and nobody between: rings of 10 and 11 yd tell them apart equally well.
RING = [(d * math.cos(p * 0.9), d * math.sin(p * 0.9)) for p in range(6) for d in (9.5, 13.5)]
AROUND = {p: standing(*RING[p - 1]) for p in PLAYERS}
IN_RING = [cast(5_000, LINK), *buffs(AROUND, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM)]


def test_a_spot_whose_size_alone_is_open_has_no_ring_to_draw():
    two_sizes = [entry(LINK, "fit", aura_ids=[LINK_BUFF], radii_yd=[10, 11], stands_s=[6])]
    [spell] = placed(IN_RING, AROUND, spells=two_sizes)
    assert (spell.radius_yd, spell.sizes_yd, spell.spots[0].fit) == (None, [11, 10], "loose")
    assert off_by(spell.spots[0], (0, 0)) <= 5
    one_size = [entry(LINK, "fit", aura_ids=[LINK_BUFF], radii_yd=[10], stands_s=[6])]
    assert placed(IN_RING, AROUND, spells=one_size)[0].spots[0].fit == "good"


def test_buffs_that_linger_do_not_move_the_spot():
    walks = everyone(pacing)
    rows = [cast(5_000, LINK), *buffs(walks, (3, -2), 10, 5_000, 11_000, LINK_BUFF, TOTEM, lag=300)]
    [spell] = placed(rows, walks)
    assert off_by(spell.spots[0], (3, -2)) < 1.5
    assert spell.spots[0].fit == "good"


def test_a_player_who_dies_inside_is_not_outside():
    walks = everyone(pacing) | {4: standing(0, 0), 5: standing(1, 1), 6: standing(-1, 0)}
    dying = {4, 5, 6}
    rows = buffs({p: w for p, w in walks.items() if p not in dying}, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM)
    for player in dying:
        rows += buff(5_050, 6_500, player, LINK_BUFF, TOTEM)
        rows.append({"t_ms": 6_500, "data_type": "Threat", "type": "death", "target_id": player})
    [spell] = placed([cast(5_000, LINK), *rows], walks)
    assert spell.spots[0].misfit_pct == 0
    assert off_by(spell.spots[0], (0, 0)) < 1.5


def test_players_on_another_map_are_not_beside_the_ring():
    walks = everyone(pacing) | {p: standing(0, 0) for p in (9, 10, 11, 12)}
    here = {p: w for p, w in walks.items() if p < 9}
    rows = [cast(5_000, LINK), *buffs(here, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM)]
    [spell] = placed(rows, walks, maps=dict.fromkeys((9, 10, 11, 12), OTHER_MAP))
    assert spell.spots[0].misfit_pct == 0
    assert spell.spots[0].at.uimap_id == MAP
    assert spell.reached == sorted(here)


def test_buffs_no_ring_explains_give_no_place():
    walks = {p: standing(p * 6, 0) for p in PLAYERS}
    rows = [row for p in PLAYERS[::2] for row in buff(5_050, 11_000, p, LINK_BUFF, TOTEM)]
    [spell] = placed([cast(5_000, LINK), *rows], walks)
    assert (spell.spots, spell.place, spell.radius_yd) == ([], "unknown", None)
    assert spell.reached == PLAYERS[::2]


def test_a_totem_nobody_stood_in_reached_nobody():
    walks = everyone(pacing)
    rows = [cast(5_000, LINK), cast(15_000, LINK), *buffs(walks, (0, 0), 10, 15_000, 21_000, LINK_BUFF, TOTEM)]
    missed, stood_in = placed(rows, walks)
    assert (missed.spots, missed.radius_yd, missed.reached) == ([], None, [])
    assert stood_in.reached


def test_a_pull_without_the_buff_does_not_say_nobody_was_reached():
    # A pull loaded before the buff was fetched has no row of it, as one where nobody stood in the totem.
    [spell] = placed([cast(5_000, LINK)], everyone(pacing))
    assert (spell.spots, spell.place, spell.reached) == ([], "unknown", None)


# ---------------------------------------------------------------------------
# Two at once, and one that moves
# ---------------------------------------------------------------------------


def test_two_shamans_totems_at_once_keep_their_own_buffs():
    walks = everyone(lambda p: pacing(p, around=(0, 0) if p % 2 else (60, 0)))
    rows = [
        cast(5_000, LINK),
        cast(6_000, LINK, by=SECOND_SHAMAN),
        *buffs(walks, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM),
        *buffs(walks, (60, 0), 10, 6_000, 12_000, LINK_BUFF, SECOND_TOTEM),
    ]
    first, second = placed(rows, walks)
    assert off_by(first.spots[0], (0, 0)) < 2 and off_by(second.spots[0], (60, 0)) < 2
    assert first.reached == PLAYERS[::2]
    assert second.reached == PLAYERS[1::2]


def test_two_zones_at_once_are_fitted_on_the_time_each_stands_alone():
    # The log doesn't say which zone a buff is from. 11 stands in both, 12 comes to the first while both stand.
    walks = everyone(lambda p: pacing(p, around=(0, 0) if p % 2 else (12, 0), reach=14))
    walks[11] = lambda t: (6, 0) if 10_000 <= t <= 12_000 else (50, 0)
    walks[12] = lambda t: (-3, 0) if 10_000 <= t <= 12_000 else (50, 0)
    both: list[dict] = []
    for player, walk in walks.items():
        since = None
        for t in range(5_000, 17_001, 10):
            inside = (t < 13_000 and math.dist(walk(t), (0, 0)) <= 8) or (
                9_500 <= t < 17_000 and math.dist(walk(t), (12, 0)) <= 8
            )
            if inside and since is None:
                since = t
            elif not inside and since is not None:
                both += buff(since + 50, t + 50, player, ZONE_BUFF, ENVIRONMENT)
                since = None
    first, second = placed([cast(5_000, ZONE), cast(9_500, ZONE, by=SECOND_SHAMAN), *both], walks)
    assert off_by(first.spots[0], (0, 0)) < 3 and off_by(second.spots[0], (12, 0)) < 3
    assert first.reached is not None and second.reached is not None
    assert 12 in first.reached and 12 not in second.reached
    assert 11 not in first.reached and 11 not in second.reached


def test_zones_cast_together_reach_nobody_the_log_can_name():
    walks = everyone(pacing)
    rows = [cast(5_000, ZONE), cast(5_000, ZONE, by=SECOND_SHAMAN)]
    spells = placed([*rows, *buffs(walks, (0, 0), 8, 5_000, 13_000, ZONE_BUFF, ENVIRONMENT)], walks)
    assert [(s.spots, s.reached) for s in spells] == [([], None)] * 2


def test_a_moved_totem_has_a_spot_for_each_place():
    walks = everyone(lambda p: pacing(p, around=(5, 0)))
    rows = [
        cast(5_000, LINK),
        cast(8_000, MOVE),
        cast(8_500, MOVE, by=SECOND_SHAMAN),  # not this totem's owner
        *buffs(walks, (0, 0), 10, 5_000, 8_000, LINK_BUFF, TOTEM),
        *buffs(walks, (14, 0), 10, 8_000, 11_000, LINK_BUFF, TOTEM),
    ]
    [spell] = placed(rows, walks)
    before, after = spell.spots
    assert (before.from_ms, before.to_ms, after.from_ms, after.to_ms) == (5_000, 8_000, 8_000, 11_000)
    assert (spell.end_ms, spell.place) == (11_000, "known")
    assert off_by(before, (0, 0)) < 2.5 and off_by(after, (14, 0)) < 2.5


# ---------------------------------------------------------------------------
# When it ends
# ---------------------------------------------------------------------------


def test_buffs_dropped_together_end_it_early():
    walks = everyone(pacing)
    [spell] = placed([cast(5_000, LINK), *buffs(walks, (0, 0), 10, 5_000, 8_000, LINK_BUFF, TOTEM)], walks)
    assert (spell.end_ms, spell.length_ms) == (8_050, 6_000)


def test_the_last_player_leaving_alone_does_not_end_it():
    walks = everyone(lambda p: standing(0, 0))
    rows = [cast(5_000, LINK), *buff(5_050, 9_000, 3, LINK_BUFF, TOTEM), *buff(5_050, 7_000, 4, LINK_BUFF, TOTEM)]
    assert placed(rows, walks)[0].end_ms == 11_000


def test_a_spell_standing_at_the_end_of_the_pull_ends_with_it():
    walks = everyone(pacing)
    rows = [cast(27_000, LINK), *(row for p in (3, 4) for row in buff(27_050, None, p, LINK_BUFF, TOTEM))]
    [spell] = placed(rows, walks)
    assert (spell.end_ms, spell.length_ms, spell.reached) == (PULL_MS, 6_000, [3, 4])


# ---------------------------------------------------------------------------
# Around the caster, and only cast from
# ---------------------------------------------------------------------------


def walking_off() -> dict[int, Walk]:
    return {SHAMAN: lambda t: (t / 1_000, 10)}


def test_a_spell_around_its_caster_stays_where_it_was_cast():
    [spell] = placed([cast(5_000, DARK)], walking_off())
    [spot] = spell.spots
    # World X is WCL's y and world Y is minus its x.
    assert spot.at == Spot(x=10, y=-5, uimap_id=MAP)
    assert (spot.found, spot.fit, spell.radius_yd, spell.end_ms) == ("caster", None, 8, 13_000)
    assert spell.reached is None  # no buff of it is stored


def test_a_room_wide_spell_that_is_over_at_once_only_says_who_it_reached():
    rows = [cast(5_000, RALLY), *(row for p in (3, 9) for row in buff(5_000, 15_000, p, RALLY_BUFF, SHAMAN))]
    [spell] = placed(rows, walking_off())
    assert (spell.spots, spell.place, spell.radius_yd, spell.end_ms, spell.length_ms, spell.reached) == (
        [],
        "wide",
        None,
        None,
        None,
        [3, 9],
    )


def test_a_room_wide_totem_has_a_spot_and_no_ring():
    [spell] = placed([cast(5_000, TIDE), cast(7_000, MOVE)], walking_off())
    # Once its caster moves it, nothing says where it stands.
    assert [(s.from_ms, s.to_ms, s.found) for s in spell.spots] == [(5_000, 7_000, "caster")]
    assert spell.place == "part"
    assert (spell.radius_yd, spell.end_ms) == (None, 15_000)


def test_a_spell_over_at_once_has_a_ring_and_no_end():
    [spell] = placed([cast(5_000, ROAR)], walking_off())
    assert (spell.spots[0].found, spell.spots[0].to_ms, spell.radius_yd, spell.end_ms) == ("caster", None, 15, None)


def test_a_spell_put_elsewhere_says_who_cast_it_and_never_where_from():
    [spell] = placed([cast(5_000, VORTEX)], walking_off())
    assert (spell.by, spell.t_ms, spell.end_ms, spell.length_ms) == (SHAMAN, 5_000, 15_000, 10_000)
    assert (spell.spots, spell.place, spell.radius_yd, spell.reached) == ([], "unknown", None, None)


def test_a_pull_without_positions_still_says_who_was_reached():
    rows = [cast(5_000, LINK), *buff(5_050, 11_000, 3, LINK_BUFF, TOTEM), cast(6_000, DARK)]
    link, dark = placed(rows, {})
    assert (link.spots, link.place, link.reached) == ([], "unknown", [3])
    assert (dark.spots, dark.place) == ([], "unknown")


def test_only_a_spell_centred_on_its_caster_is_ever_where_they_stood():
    walks = {p: standing(p * 6, p * 3) for p in PLAYERS}
    for shipped in load_replay_utility().placed:
        rows = [cast(5_000, shipped.spell_id), *(cast(6_000, move) for move in shipped.moved_by)]
        rows += [r for a in shipped.aura_ids for p in (3, 4) for r in buff(5_050, 9_000, p, a, SHAMAN)]
        [spell] = placed(rows, walks, spells=[shipped])
        spots = [(s.at.x, s.at.y) for s in spell.spots]
        assert spots == ([(3, -6)] if shipped.find == "caster" and spell.place != "wide" else []), shipped.name


# ---------------------------------------------------------------------------
# Sizes and times from talents
# ---------------------------------------------------------------------------

RESTORATION, ENHANCEMENT, ELEMENTAL = 264, 263, 262
FOCUS, OVERSIZED, LASTING, SCRIPTED = 501, 502, 503, 504
CHAIN_HEAL, LAVA_LASH = 900_901, 900_902


def modifier(node: int, kind: str, value: float | None, specs: tuple[int, ...] = (), proc: bool = False) -> dict:
    talent = {"spell_id": 900_000 + node, "name": "Talent", "source": "talent", "node_entry": node, "via": "label"}
    return {**talent, "spec_ids": list(specs), "kind": kind, "value": value, "proc": proc or value is None}


def reaches(*spells: tuple[int, float | None, int | None, list[dict]]) -> SpellReaches:
    rows = [
        {"spell_id": i, "name": "Made up", "class": "Shaman", "range_yd": 40, "duration_ms": ms, "radius_yd": yd}
        | {"area_spell_id": i if yd else None, "modifiers": mods}
        for i, yd, ms, mods in spells
    ]
    told = [([RESTORATION], [CHAIN_HEAL]), ([ELEMENTAL, ENHANCEMENT], [LAVA_LASH])]
    only = [{"class": "Shaman", "spec_ids": specs, "spell_ids": ids} for specs, ids in told]
    return SpellReaches.model_validate({"simc_commit": "c", "wow_build": "b", "spells": rows, "spec_spells": only})


def player_build(*nodes: int, spec: int = RESTORATION) -> list[PlayerBuild]:
    return [PlayerBuild(actor_id=SHAMAN, spec_id=spec, talents=dict.fromkeys(nodes, 1))]


BIGGER = [modifier(FOCUS, "radius_pct", 15), modifier(OVERSIZED, "radius_pct", 15, (ENHANCEMENT, RESTORATION))]
SIZED_LINK = [entry(LINK, "fit", aura_ids=[LINK_BUFF], radii_yd=[13.2, 11.5, 10], stands_s=[6])]
SIZED_ROAR = [entry(ROAR, "caster", radii_yd=[19.5, 15])]
ROARS = reaches((ROAR, 15, None, [modifier(OVERSIZED, "radius_pct", 30, (RESTORATION,))]))
ZONES = [entry(ZONE, "fit", aura_ids=[ZONE_BUFF], radii_yd=[8], stands_s=[8, 6])]
LONGER = reaches((ZONE, 8, 6_000, [modifier(LASTING, "duration_flat_ms", 2_000)]))


@pytest.mark.parametrize(
    ("builds", "sizes"),
    [
        (player_build(), [10]),
        (player_build(FOCUS), [11.5]),
        (player_build(FOCUS, OVERSIZED), [13.2]),
        (player_build(FOCUS, OVERSIZED, spec=ELEMENTAL), [11.5]),  # not a talent of their spec
        (None, [13.2, 11.5, 10]),
    ],
    ids=["none", "one", "both", "another spec's", "no build"],
)
def test_a_build_settles_the_size_the_ring_is_fitted_with(builds, sizes):
    walks = everyone(lambda p: pacing(p, reach=3))  # the buffs alone settle nothing
    rows = [cast(5_000, LINK), *buffs(walks, (0, 0), 10, 5_000, 11_000, LINK_BUFF, TOTEM)]
    [spell] = placed(rows, walks, spells=SIZED_LINK, reach=reaches((LINK, 10, 6_000, BIGGER)), builds=builds)
    assert (spell.sizes_yd, spell.talents_known, spell.range_yd) == (sizes, builds is not None, 40)


def test_a_known_size_is_the_ring_and_good():
    known = {"reach": reaches((LINK, 10, 6_000, BIGGER)), "builds": player_build()}
    [spell] = placed(IN_RING, AROUND, spells=SIZED_LINK, **known)
    assert (spell.radius_yd, spell.sizes_yd, spell.spots[0].fit) == (10, [10], "good")


def test_a_modifier_without_a_value_leaves_the_size_open():
    scripted = reaches((LINK, 10, 6_000, [modifier(SCRIPTED, "radius_other", None)]))
    spells = [entry(LINK, "fit", aura_ids=[LINK_BUFF], radii_yd=[10], stands_s=[6])]
    [held] = placed(IN_RING, AROUND, spells=spells, reach=scripted, builds=player_build(SCRIPTED))
    assert (held.sizes_yd, held.spots[0].fit) == ([], "loose")
    [without] = placed(IN_RING, AROUND, spells=spells, reach=scripted, builds=player_build())
    assert (without.sizes_yd, without.spots[0].fit) == ([10], "good")


@pytest.mark.parametrize(
    ("told_by", "radius", "sizes"),
    [
        ([], None, [19.5, 15]),
        ([LAVA_LASH], 15, [15]),  # a spec that can't have the talent
        ([CHAIN_HEAL], None, [19.5, 15]),  # the spec that can
        ([LAVA_LASH, CHAIN_HEAL], None, [19.5, 15]),  # casts that contradict each other tell nothing
    ],
    ids=["nothing cast", "another spec", "its spec", "contradiction"],
)
def test_the_casters_own_casts_tell_their_spec(told_by, radius, sizes):
    rows = [cast(5_000, ROAR), *(cast(1_000 + i, spell) for i, spell in enumerate(told_by))]
    rows.append(cast(900, LAVA_LASH, by=SECOND_SHAMAN))  # someone else's says nothing of them
    [spell] = placed(rows, walking_off(), spells=SIZED_ROAR, reach=ROARS)
    assert (spell.radius_yd, spell.sizes_yd) == (radius, sizes)
    assert [(s.at.x, s.at.y) for s in spell.spots] == [(10, -5)]  # its place is sure whatever its size


def test_a_builds_spec_goes_before_what_was_cast():
    rows = [cast(1_000, LAVA_LASH), cast(5_000, ROAR)]
    build = player_build(OVERSIZED)
    [spell] = placed(rows, walking_off(), spells=SIZED_ROAR, reach=ROARS, builds=build)
    assert (spell.radius_yd, spell.sizes_yd) == (19.5, [19.5])


def test_a_time_that_is_open_has_no_countdown():
    dark = {"spells": [entry(DARK, "caster", radii_yd=[8], stands_s=[11, 8])]}
    longer = reaches((DARK, None, 8_000, [modifier(LASTING, "duration_flat_ms", 3_000)]))
    [spell] = placed([cast(5_000, DARK)], walking_off(), reach=longer, **dark)
    assert (spell.length_ms, spell.end_ms, spell.spots[0].to_ms, spell.radius_yd) == (None, 13_000, 13_000, 8)
    [talented] = placed([cast(5_000, DARK)], walking_off(), reach=longer, builds=player_build(LASTING), **dark)
    assert (talented.length_ms, talented.end_ms) == (11_000, 16_000)


def test_buffs_that_drop_at_one_of_the_possible_times_settle_nothing():
    rows = [cast(5_000, ZONE), *(r for p in (3, 4) for r in buff(5_050, 13_050, p, ZONE_BUFF, SHAMAN))]
    [spell] = placed(rows, everyone(pacing), spells=ZONES, reach=LONGER)
    assert (spell.length_ms, spell.end_ms, spell.reached) == (None, 11_000, [3, 4])
    [known] = placed(rows, everyone(pacing), spells=ZONES, reach=LONGER, builds=player_build(LASTING))
    assert (known.length_ms, known.end_ms) == (8_000, 13_000)


def test_a_buff_that_outlives_its_spell_says_nothing_of_its_time():
    spells = [entry(ROAR, "caster", aura_ids=[RALLY_BUFF], stands_s=[10])]
    rows = [cast(5_000, ROAR), *(r for p in (3, 4) for r in buff(5_050, 9_000, p, RALLY_BUFF, SHAMAN))]
    assert placed(rows, walking_off(), spells=spells)[0].end_ms == 15_000


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


def test_rows_cut_short_are_a_gap():
    assert build([], {}) == ([], [])
    assert build([], {}, truncated=["Buffs"])[1] == [SceneGap(section="placed", reason="truncated", partial=False)]
    assert build([cast(5_000, DARK)], {}, truncated=["Casts"])[1][0].partial


def test_a_players_buffs_never_leave_as_a_list():
    # WEB-57: a player ID says that the spell covered them at some moment, never when or for how long.
    assert set(PlacedSpell.model_fields) == {
        "event_ref", "t_ms", "ability_id", "by", "end_ms", "length_ms", "radius_yd", "sizes_yd", "range_yd",
        "talents_known", "place", "spots", "reached",
    }  # fmt: skip
    assert set(PlacedSpot.model_fields) == {"from_ms", "to_ms", "at", "found", "fit", "misfit_pct", "spread_yd"}
    assert PlacedSpell.model_fields["reached"].annotation == list[int] | None


@pytest.mark.parametrize(
    ("find", "more"),
    [
        ("fit", {"aura_ids": [1], "stands_s": [6]}),
        ("fit", {"radii_yd": [8], "stands_s": [6]}),
        ("fit", {"aura_ids": [1], "radii_yd": [8]}),
        ("caster", {"stands_s": [0]}),
        ("caster", {"radii_yd": [40]}),
        ("caster", {"radii_yd": [0]}),
        ("caster", {"moved_by": [2]}),
        ("cast_from", {"radii_yd": [8]}),
        ("guess", {}),
    ],
)
def test_an_entry_that_cannot_be_found_that_way_is_refused(find, more):
    with pytest.raises(ValidationError):
        entry(1, find, **more)


# ---------------------------------------------------------------------------
# Movement buffs, from their own table
# ---------------------------------------------------------------------------

RUSH, RUSH_BUFF, SPRINT = 900_871, 900_872, 900_881
MOVERS = [entry(RUSH, "cast_from", aura_ids=[RUSH_BUFF]), entry(SPRINT, "caster", aura_ids=[SPRINT], radii_yd=[15])]
STILL = everyone(lambda p: standing(p, 0))


def moved(start: int, end: int, player: int, ability: int, source: int, instance: int | None = None) -> list[tuple]:
    """A buff in the movement table."""
    row = (ability, source, instance, player, None)
    return [(start, "applybuff", *row), (end, "removebuff", *row)]


def reach(rows: list[dict], movement: list[tuple] | None) -> list[list[int] | None]:
    return [s.reached for s in placed(rows, STILL, spells=MOVERS, movement=movement)]


def test_a_movement_buff_says_who_it_reached():
    table = [
        *moved(5_000, 13_000, 1, SPRINT, 1),
        *moved(5_020, 13_000, 4, SPRINT, 1),
        *moved(5_020, 9_000, BOSS, SPRINT, 1),
    ]
    assert reach([cast(5_000, SPRINT)], table) == [[1, 4]]
    [spell] = placed([cast(5_000, SPRINT)], STILL, spells=MOVERS, movement=table)
    assert (spell.spots[0].found, spell.radius_yd, spell.end_ms) == ("caster", 15, None)


def test_a_pull_without_the_movement_table_does_not_say_nobody_was_reached():
    assert reach([cast(5_000, SPRINT), cast(6_000, RUSH)], None) == [None, None]


def test_a_totem_gives_its_buff_long_after_its_cast_and_names_its_owner():
    rows = [cast(2_000, RUSH), cast(3_000, RUSH, by=SECOND_SHAMAN), cast(22_000, RUSH)]
    table = [
        *moved(2_040, 8_000, 5, RUSH_BUFF, TOTEM, 1),
        *moved(19_000, 25_000, 6, RUSH_BUFF, TOTEM, 1),
        *moved(17_000, 23_000, 7, RUSH_BUFF, SECOND_TOTEM),
        *moved(22_040, 28_000, 8, RUSH_BUFF, TOTEM, 2),
        *moved(1_000, 1_500, 9, RUSH_BUFF, TOTEM, 1),  # from before any cast
    ]
    assert reach(rows, table) == [[5, 6], [7], [8]]
    spells = placed(rows, STILL, spells=MOVERS, movement=table)
    assert [(s.radius_yd, s.end_ms, s.spots) for s in spells] == [(None, None, [])] * 3


def test_a_players_own_buff_long_after_the_cast_is_not_its():
    assert reach([cast(2_000, SPRINT)], [*moved(2_000, 9_000, 1, SPRINT, 1), *moved(6_000, 9_000, 3, SPRINT, 1)]) == [
        [1]
    ]


def test_a_buff_in_both_tables_counts_once():
    walks = {**everyone(pacing), 12: standing(40, 40)}
    rows = [cast(5_000, LINK), *buffs(walks, (3, -2), 10, 5_000, 11_000, LINK_BUFF, TOTEM)]
    keys = ("t_ms", "type", "ability_id", "source_id")
    table = [(*(r[k] for k in keys), None, r["target_id"], None) for r in rows if r["data_type"] == "Buffs"]
    assert placed(rows, walks, movement=table) == placed(rows, walks)


# ---------------------------------------------------------------------------
# The shipped list
# ---------------------------------------------------------------------------


def test_the_shipped_spells_have_a_source_and_buffs_that_ingest_fetches():
    shipped = load_replay_utility().placed
    assert {e.name for e in shipped if e.find == "fit"} == {
        "Spirit Link Totem",
        "Anti-Magic Zone",
        "Power Word: Barrier",
    }
    every_pull = load_cooldowns("defensive").aura_ids().keys()
    assert {aura for e in shipped if e.find == "fit" for aura in e.aura_ids} <= every_pull
    movement = {e.name for e in shipped for aura in e.aura_ids if aura not in every_pull}
    assert movement == {"Stampeding Roar", "Wind Rush Totem"}
    assert {a for e in shipped if e.name in movement for a in e.aura_ids} <= set(load_replay_auras().movement_ids())


@pytest.mark.parametrize("second", [{"spell_id": 1, "aura_ids": [3]}, {"spell_id": 2, "aura_ids": [9]}])
def test_a_spell_or_a_buff_listed_twice_is_refused(second):
    shared = {"name": "Made up", "class": "Shaman", "find": "caster", "source": "made up"}
    with pytest.raises(ConfigurationError, match="replay utility"):
        parse_replay_utility({"placed": [{**shared, "spell_id": 1, "aura_ids": [9]}, {**shared, **second}]})
