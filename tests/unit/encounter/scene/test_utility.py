"""
tests/unit/encounter/scene/test_utility.py

``encounter.scene``'s grips, dispels, utility, crowd control and one player's casts, on made-up rows. Recorded pulls
are in ``tests/unit/api/test_scene_route.py``. The spell IDs are made up: the tests give the scene their own lists.
"""

from __future__ import annotations

import polars as pl
import pytest

from khadbot.encounter.config_files import (
    EncounterFile,
    load_cooldowns,
    load_replay_utility,
    parse_cooldowns,
    parse_replay_utility,
)
from khadbot.encounter.models import Actor, Pull
from khadbot.encounter.scene import PullScene, SceneSource, build_player_casts, build_scene
from khadbot.encounter.scene.grips import FLIGHT_START_MS, FRESH_MS, SceneGrip
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA
from khadbot.errors import ConfigurationError

PULL_MS = 60_000
PRIEST, MAGE, DK, PET, BOSS, ADD = 1, 2, 3, 4, 10, 11
LEAP, RESCUE, GRIP, GRASP, LIMB = 900_001, 900_002, 900_003, 900_004, 900_005
BARRIER, PAIN, WALL, STUN, ROAR, RES, STOMP, PURIFY, BOLT, HEX, BREATH = range(900_101, 900_112)
STUN_AURA, HEX_AURA, CURSE = 900_201, 900_202, 900_203

REPLAY = parse_replay_utility(
    {
        "grips": [
            {"spell_id": LEAP, "name": "Leap", "moves": "ally"},
            {"spell_id": RESCUE, "name": "Rescue", "moves": "ally"},
            {"spell_id": GRIP, "name": "Grip", "moves": "unit"},
            {"spell_id": GRASP, "name": "Grasp", "moves": "around_target"},
            {"spell_id": LIMB, "name": "Limb", "moves": "around_caster"},
        ],
        "announce": [
            {"spell_id": ROAR, "name": "Roar", "target": "raid"},
            {"spell_id": RES, "name": "Res", "target": "ally"},
        ],
        "control": [{"spell_id": STOMP, "name": "Stomp", "effect": "stun"}],
    }
)


def _entry(spell_id: int, name: str, target: str, **more) -> dict:
    return {"spell_id": spell_id, "name": name, "class": "Made up", "target": target, **more}


COOLDOWNS = [
    parse_cooldowns(
        {
            "category": "defensive",
            "cooldowns": [
                _entry(BARRIER, "Barrier", "raid"),
                _entry(PAIN, "Pain", "external"),
                _entry(WALL, "Wall", "personal"),
            ],
        },
        "defensive",
    ),
    parse_cooldowns(
        {
            "category": "utility",
            "cooldowns": [
                _entry(STUN, "Stun", "enemies", role="stun", aura_spell_ids=[STUN_AURA]),
                _entry(LEAP, "Leap", "external", role="reposition"),
            ],
        },
        "utility",
    ),
]

ENCOUNTER = EncounterFile.model_validate(
    {
        "file_version": 1,
        "encounter_id": 1,
        "name": "Made up",
        "zone": {"id": 1, "name": "Zone"},
        "phases": [{"id": "p1", "name": "One", "difficulties": ["heroic"], "start": {"trigger": "pull"}}],
        "mechanics": [
            {
                "id": "curse",
                "name": "Curse",
                "difficulties": ["heroic"],
                "ability_ids": [CURSE],
                "kind": "dispel",
                "severity": "low",
            }
        ],
    }
)


def _actor(actor_id: int, name: str, kind: str, owner: int | None = None) -> Actor:
    return Actor(
        actor_id=actor_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        wcl_type=None,
        sub_type=None,
        owner_id=owner,
        game_id=actor_id * 100 if kind in ("npc", "boss") else None,
    )


ACTORS = [
    _actor(PRIEST, "Priest", "player"),
    _actor(MAGE, "Mage", "player"),
    _actor(DK, "Knight", "player"),
    _actor(PET, "Rex", "pet", owner=MAGE),
    _actor(BOSS, "Boss", "boss"),
    _actor(ADD, "Add", "npc"),
]
PLAYERS = [PRIEST, MAGE, DK]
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
# Rows
# ---------------------------------------------------------------------------


def _row(
    t: int, data_type: str, kind: str, source: int | None, target: int | None, ability: int | None, **more
) -> dict:
    friendly = {*PLAYERS, PET}
    return {
        "t_ms": t,
        "data_type": data_type,
        "type": kind,
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "source_friendly": source in friendly,
        "target_friendly": target in friendly,
        **more,
    }


def cast(t: int, ability: int, source: int = PRIEST, target: int | None = None, kind: str = "cast", **more) -> dict:
    return _row(t, "Casts", kind, source, target, ability, **more)


def dispel(t: int, target: int, source: int = PRIEST, ability: int = PURIFY, aura: int = CURSE) -> dict:
    return _row(t, "Dispels", "dispel", source, target, ability, extra_ability_id=aura)


def debuff(t: int, kind: str, target: int, ability: int = STUN_AURA, source: int = DK) -> dict:
    return _row(t, "Debuffs", kind, source, target, ability)


def track(actor: int, *samples: tuple[int, float], instance: int | None = None, map_id: int = 7) -> list[tuple]:
    """Samples ``(t_ms, yards)`` of a unit moving along one axis."""
    return [(t, actor, instance, round(yd * 100), 0, map_id) for t, yd in samples]


def source(
    *rows: dict, positions: list[tuple] | None = None, truncated: list[str] | None = None, **lists
) -> SceneSource:
    blank = dict.fromkeys(EVENT_SCHEMA)
    events = pl.DataFrame(
        [{**blank, "seq": i, **r} for i, r in enumerate(sorted(rows, key=lambda r: r["t_ms"]))], schema=EVENT_SCHEMA
    )
    table = pl.DataFrame([dict(zip(POSITION_SCHEMA, p, strict=True)) for p in positions or []], schema=POSITION_SCHEMA)
    lists = {"cooldowns": COOLDOWNS, "replay_utility": REPLAY, **lists}
    return SceneSource.of(PULL, events, table, ACTORS, {}, ENCOUNTER, truncated or [], **lists)


def scene(*rows: dict, **kwargs) -> PullScene:
    return build_scene(source(*rows, **kwargs))


def grips(*rows: dict, positions: list[tuple] | None = None) -> list[SceneGrip]:
    return scene(*rows, positions=positions).grips


# A player at 30 yd flown to 2 yd between 10.1 s and 10.7 s: 40 yd/s.
FLIGHT = ((9_900, 30), (10_100, 30), (10_300, 22), (10_500, 14), (10_700, 6), (10_800, 2), (11_100, 2), (11_400, 3))


# ===========================================================================
# Grips
# ===========================================================================


@pytest.mark.parametrize("spell", [LEAP, RESCUE])
def test_a_moved_player_has_where_they_stood_and_landed(spell):
    [g] = grips(cast(10_000, spell, PRIEST, MAGE), positions=track(MAGE, *FLIGHT))
    assert (g.by, g.target.actor_id if g.target else None, g.t_ms, g.ability_id) == (PRIEST, MAGE, 10_000, spell)
    assert g.from_spot is not None and g.to_spot is not None
    # World yards: the map's x axis is the world's -y, so 30 yd along it is y = -30.
    assert (g.from_spot.x, g.from_spot.y, g.from_spot.uimap_id) == (0.0, -30.0, 7)
    assert (g.to_spot.y, g.distance_yd) == (-2.0, 28.0)
    assert g.landed_ms == 10_800  # the sample the flight ends at, not the one after it that confirms it


def test_a_landing_has_the_time_of_the_sample_it_is_read_from():
    # Samples 20 ms apart: one is kept per 100 ms, and the landing is timed by the one kept.
    samples = ((9_900, 30), (10_180, 30), (10_280, 24), (10_380, 18), (10_400, 17), (10_480, 12), (10_780, 12))
    [g] = grips(cast(10_000, LEAP, PRIEST, MAGE), positions=track(MAGE, *samples))
    assert (g.landed_ms, g.distance_yd) == (10_480, 18.0)


@pytest.mark.parametrize(
    ("samples", "why"),
    [
        (((9_900, 30), (10_400, 28), (10_900, 25), (11_400, 22)), "walking speed"),
        (((9_900, 30), (10_100, 30), (10_300, 22), (10_500, 14)), "the samples end in flight"),
        (((9_900, 30), (10_100, 22), (10_200, 18), (12_500, 2), (12_600, 2)), "no sample soon after the landing"),
        (((10_000 - FRESH_MS - 1, 30), *FLIGHT[1:]), "no fresh sample at the cast"),
        (
            ((9_900, 30), (10_050 + FLIGHT_START_MS, 30), (11_050, 22), (11_200, 16), (11_300, 16), (11_500, 16)),
            "moved too late",
        ),
    ],
)
def test_a_landing_the_samples_dont_show_leaves_both_spots_null(samples, why):
    [g] = grips(cast(10_000, LEAP, PRIEST, MAGE), positions=track(MAGE, *samples))
    assert (g.from_spot, g.to_spot, g.distance_yd, g.landed_ms) == (None, None, None, None), why
    assert g.target is not None, why


def test_a_flight_to_another_map_leaves_both_spots_null():
    positions = track(MAGE, *FLIGHT[:4]) + track(MAGE, *FLIGHT[4:], map_id=8)
    [g] = grips(cast(10_000, LEAP, PRIEST, MAGE), positions=positions)
    assert (g.from_spot, g.to_spot) == (None, None)


def test_death_grip_on_an_add_has_its_place_and_no_landing():
    positions = track(ADD, (9_800, 12), instance=1) + track(ADD, (10_200, 1), instance=1)
    [g] = grips(cast(10_000, GRIP, DK, ADD), positions=positions)
    assert g.target is not None and (g.target.actor_id, g.target.instance) == (ADD, 1)
    assert g.from_spot is not None and (g.from_spot.y, g.to_spot, g.distance_yd) == (-12.0, None, None)
    assert g.landed_ms is None


def test_death_grip_on_an_add_the_log_never_placed():
    body = scene(cast(10_000, GRIP, DK, ADD, target_instance=3))
    [g] = body.grips
    assert g.target is not None and (g.from_spot, g.to_spot) == (None, None)
    assert [(u.actor_id, u.instance) for u in body.unplaced_units] == [(ADD, 3)]


def test_death_grip_on_a_turned_player_is_measured():
    [g] = grips(cast(10_000, GRIP, DK, MAGE), positions=track(MAGE, *FLIGHT))
    assert g.distance_yd == 28.0


@pytest.mark.parametrize(
    ("spell", "target"),
    [(GRIP, BOSS), (GRIP, None), (LEAP, PET), (LEAP, PRIEST), (LEAP, None), (RESCUE, ADD)],
)
def test_casts_that_move_nothing_shown(spell, target):
    assert grips(cast(10_000, spell, PRIEST, target)) == []


def test_grips_that_pull_others_give_where_to():
    positions = track(DK, (9_900, 5)) + track(MAGE, (9_900, 9))
    rows = (cast(10_000, GRASP, DK, DK), cast(10_100, GRASP, DK, MAGE), cast(10_200, LIMB, DK))
    own, on_ally, limb = grips(*rows, positions=positions)
    assert [g.from_spot for g in (own, on_ally, limb)] == [None, None, None]
    assert [g.landed_ms for g in (own, on_ally, limb)] == [None, None, None]  # a place to pull to, and no one's track
    assert own.target is None and own.to_spot is not None and own.to_spot.y == -5.0
    assert on_ally.target is not None and on_ally.target.actor_id == MAGE
    assert on_ally.to_spot is not None and on_ally.to_spot.y == -9.0  # pulled to the unit it names
    assert limb.to_spot == own.to_spot
    [on_pet] = grips(cast(10_000, GRASP, DK, PET), positions=positions)
    assert (on_pet.target, on_pet.to_spot) == (None, None)  # pulled to the pet, whose place isn't read
    # A cast that names nobody doesn't say who they were pulled to, and the caster's place is no answer.
    for nobody in (None, -1):
        [unnamed] = grips(cast(10_000, GRASP, DK, nobody), positions=positions)
        assert (unnamed.target, unnamed.to_spot) == (None, None)


def test_a_pets_grip_is_its_owners():
    [g] = grips(cast(10_000, LEAP, PET, DK))
    assert g.by == MAGE


# ===========================================================================
# Dispels
# ===========================================================================


def test_a_cast_that_removes_three_is_one_event_and_fewer_are_one_each():
    rows = [
        dispel(1_000, MAGE),
        dispel(1_000, DK),
        dispel(2_000, PRIEST),
        dispel(2_000, MAGE),
        dispel(2_070, DK),
        dispel(5_000, DK, source=PET, ability=BOLT),
    ]
    body = scene(*rows)
    assert [(d.t_ms, d.by, [r.player_id for r in d.removed]) for d in body.dispels] == [
        (1_000, PRIEST, [MAGE]),
        (1_000, PRIEST, [DK]),
        (2_000, PRIEST, [PRIEST, MAGE, DK]),
        (5_000, MAGE, [DK]),
    ]
    joined = body.dispels[2]
    assert joined.event_ref == joined.removed[0].event_ref
    assert [(r.aura_id, r.mechanic_id) for r in joined.removed] == [(CURSE, "curse")] * 3


def test_two_dispellers_at_once_stay_apart():
    rows = [dispel(2_000, PRIEST), dispel(2_000, MAGE), dispel(2_000, DK, source=DK)]
    assert [len(d.removed) for d in scene(*rows).dispels] == [1, 1, 1]


def test_each_aura_taken_off_has_how_long_it_had_been_on():
    rows = [
        debuff(1_000, "applydebuff", MAGE, CURSE, BOSS),
        debuff(5_700, "removedebuff", MAGE, CURSE, BOSS),
        dispel(5_710, MAGE),
        debuff(9_000, "removedebuff", DK, CURSE, BOSS),  # up since before the pull
        dispel(9_000, DK),
        dispel(12_000, PRIEST),  # a buff purged off them, whose rows aren't debuffs
    ]
    assert [r.on_ms for d in scene(*rows).dispels for r in d.removed] == [4_710, None, None]


def test_a_joined_casts_auras_are_timed_to_the_events_own_moment():
    rows = [
        r for p in PLAYERS for r in (debuff(1_000, "applydebuff", p, CURSE), debuff(2_000, "removedebuff", p, CURSE))
    ]
    [joined] = scene(*rows, dispel(2_000, PRIEST), dispel(2_000, MAGE), dispel(2_032, DK)).dispels
    assert (joined.t_ms, [r.on_ms for r in joined.removed]) == (2_000, [1_000, 1_000, 1_000])


def test_two_copies_of_an_aura_taken_off_one_player_count_once():
    # Four rows, but two auras: no joined event, and its pet's own copy counts for nobody.
    rows = [dispel(2_000, MAGE), dispel(2_000, MAGE), dispel(2_000, DK), dispel(2_000, DK), dispel(2_000, PET)]
    body = scene(*rows)
    assert [[r.player_id for r in d.removed] for d in body.dispels] == [[MAGE], [DK]]
    assert len({d.event_ref for d in body.dispels}) == 2


def test_an_aura_taken_off_a_non_player_is_left_out():
    assert scene(dispel(1_000, PET), dispel(1_000, ADD)).dispels == []


# ===========================================================================
# Utility
# ===========================================================================


def test_utility_holds_raid_spells_and_ally_spells_on_another_player():
    rows = [
        cast(1_000, BARRIER),
        cast(2_000, PAIN, PRIEST, MAGE),
        cast(3_000, PAIN, PRIEST, PRIEST),  # on themself
        cast(4_000, WALL),  # personal
        cast(5_000, STUN, DK, ADD),  # enemy side
        cast(6_000, LEAP, PRIEST, MAGE),  # a grip
        cast(7_000, ROAR, PET),
        cast(8_000, RES, DK, PRIEST),
        cast(9_000, RES, DK, PET),
        cast(9_500, BARRIER, kind="begincast"),
    ]
    assert [(u.ability_id, u.by, u.target.actor_id if u.target else None) for u in scene(*rows).utility] == [
        (BARRIER, PRIEST, None),
        (PAIN, PRIEST, MAGE),
        (ROAR, MAGE, None),
        (RES, DK, PRIEST),
    ]


# ===========================================================================
# Crowd control
# ===========================================================================


def test_crowd_control_one_player_puts_on_another():
    rows = [
        debuff(1_000, "applydebuff", MAGE),
        debuff(4_000, "removedebuff", MAGE),
        debuff(5_000, "applydebuff", PRIEST, ability=STOMP, source=PET),
        debuff(5_500, "applydebuff", PRIEST, ability=STOMP, source=DK),  # applied again while it holds
        debuff(8_000, "applydebuff", MAGE, ability=CURSE),  # not crowd control
        debuff(9_000, "applydebuff", DK),  # on themself
        debuff(9_100, "applydebuff", MAGE, source=BOSS),
        debuff(9_200, "applydebuff", BOSS),
        debuff(9_300, "applydebuff", DK, source=MAGE),
        debuff(9_300, "removedebuff", DK, source=MAGE),  # held nobody
    ]
    assert [(c.player_id, c.by, c.effect, c.start_ms, c.end_ms) for c in scene(*rows).control] == [
        (MAGE, DK, "stun", 1_000, 4_000),
        (PRIEST, MAGE, "stun", 5_000, PULL_MS),
    ]


# ===========================================================================
# Missing data
# ===========================================================================


def test_cut_short_rows_are_gaps():
    body = scene(dispel(1_000, MAGE), truncated=["Casts", "Dispels", "Debuffs"])
    own = {"grips", "utility", "dispels", "control"}
    assert {(g.section, g.partial) for g in body.gaps if g.section in own} == {
        ("grips", False),
        ("utility", False),
        ("dispels", True),
        ("control", False),
    }


def test_a_pull_without_positions_or_an_encounter_file():
    events = source(cast(10_000, LEAP, PRIEST, MAGE), dispel(11_000, MAGE)).events
    empty = pl.DataFrame(schema=POSITION_SCHEMA)
    body = build_scene(SceneSource.of(PULL, events, empty, ACTORS, {}, None, [], COOLDOWNS, REPLAY))
    assert [(g.from_spot, g.to_spot) for g in body.grips] == [(None, None)]
    assert body.dispels[0].removed[0].mechanic_id is None


# ===========================================================================
# One player's casts
# ===========================================================================


def test_one_players_casts():
    rows = [
        cast(1_000, BOLT, MAGE, BOSS, kind="begincast"),
        cast(1_500, WALL, MAGE, MAGE),  # an instant during the cast
        cast(3_000, BOLT, MAGE, BOSS),
        cast(4_000, BOLT, MAGE, kind="begincast"),  # given up
        cast(5_000, HEX, MAGE, ADD, target_instance=2),
        cast(5_000, HEX, MAGE, MAGE),  # the same cast, logged twice
        cast(6_000, BREATH, MAGE, kind="empowerstart"),
        cast(6_000, BREATH, MAGE),
        cast(6_800, BREATH, MAGE, kind="empowerend"),
        cast(7_000, BOLT, MAGE, kind="begincast"),
        _row(7_400, "Threat", "death", None, MAGE, None),
        cast(8_000, BOLT, DK, BOSS),  # another player
        cast(9_000, BOLT, PET, BOSS),  # a pet's cast is not the player's
        _row(9_500, "Buffs", "applybuff", MAGE, MAGE, WALL),
        debuff(9_600, "applydebuff", MAGE),
    ]
    body = build_player_casts(source(*rows), MAGE)
    casts = [(c.t_ms, c.ability_id, c.ended, c.end_ms, c.target.actor_id if c.target else None) for c in body.casts]
    assert casts == [
        (1_000, BOLT, "finished", 3_000, BOSS),
        (1_500, WALL, "instant", None, None),
        (4_000, BOLT, "not_finished", 6_000, None),  # until the next cast with a start
        (5_000, HEX, "instant", None, ADD),
        (6_000, BREATH, "finished", 6_800, None),
        (7_000, BOLT, "not_finished", 7_400, None),
    ]
    assert (body.player_id, body.truncated) == (MAGE, False)
    assert [(u.actor_id, u.instance) for u in body.unplaced_units] == [(BOSS, None), (ADD, 2)]
    assert build_player_casts(source(*rows, truncated=["Casts"]), MAGE).truncated


# ===========================================================================
# The replay's spell list
# ===========================================================================


def test_the_shipped_list_loads_and_names_each_spell_once():
    shipped = load_replay_utility()
    assert {g.name for g in shipped.grips} == {
        "Leap of Faith",
        "Rescue",
        "Death Grip",
        "Gorefiend's Grasp",
        "Abomination Limb",
    }
    listed = {c.spell_id for cat in ("defensive", "offensive") for c in load_cooldowns(cat).cooldowns}
    listed |= {c.spell_id for c in load_cooldowns("utility").cooldowns}
    assert not {e.spell_id for e in shipped.announce} & listed  # ``announce`` adds only what no cooldown file has


@pytest.mark.parametrize(
    "bad",
    [
        {"grips": [{"spell_id": 1, "name": "a", "moves": "ally"}] * 2},
        {"grips": [{"spell_id": 1, "name": "a", "moves": "sideways"}]},
        {"announce": [{"spell_id": 1, "name": "a", "target": "enemy"}]},
        {"control": [{"spell_id": 1, "name": "a"}]},
        {"gripz": []},
    ],
)
def test_a_bad_list_fails_at_load(bad):
    with pytest.raises(ConfigurationError, match="replay utility"):
        parse_replay_utility(bad)
