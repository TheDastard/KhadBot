"""
tests/unit/encounter/scene/test_replay_tables.py

The scene's sections that read the tables beside the events (``store.replay_auras``): crowd control on enemies on
made-up rows, and both tables on the one recorded pull whose requests were measured
(``tests/fixtures/encounter/replay_auras/``). Movement buffs on made-up rows are in ``test_placed.py``.
"""

from __future__ import annotations

import json

import pytest
from helpers.encounter.scene_rows import (
    ADD,
    ALICE,
    BOB,
    BOSS,
    PET,
    aura_table,
    death,
    debuff,
    scene,
)
from helpers.encounter.synth import FIXTURES

from khadbot.encounter.config_files import load_cooldowns, load_replay_auras
from khadbot.encounter.ingest.replay_auras import replay_aura_table
from khadbot.encounter.scene import build_scene
from khadbot.encounter.scene.control import SceneEnemyControl
from khadbot.encounter.scene.models import SceneGap, SceneSource
from khadbot.encounter.store import ParquetEventStore

STORM_BOLT, STORM_BOLT_AURA, HOWL = 107570, 132169, 12323
ON, OFF = "applydebuff", "removedebuff"


def held(*rows: tuple, others: tuple[dict, ...] = ()) -> list[SceneEnemyControl]:
    return scene(*others, control_auras=aura_table(*rows)).enemy_control


def test_crowd_control_on_enemies():
    spans = held(
        (1_000, ON, STORM_BOLT, ALICE, None, ADD, 1),
        (1_000, ON, STORM_BOLT, ALICE, None, ADD, 2),
        (2_000, ON, HOWL, PET, None, BOSS, None),
        (4_000, OFF, STORM_BOLT, ALICE, None, ADD, 2),
        (5_000, OFF, STORM_BOLT, ALICE, None, ADD, 1),
    )
    assert [(s.unit.actor_id, s.unit.instance, s.by, s.effect, s.start_ms, s.end_ms) for s in spans] == [
        (ADD, 1, ALICE, "stun", 1_000, 5_000),
        (ADD, 2, ALICE, "stun", 1_000, 4_000),
        (BOSS, None, BOB, "slow", 2_000, None),  # a pet's is its owner's; still on when the pull ended
    ]


@pytest.mark.parametrize(
    ("rows", "spans"),
    [
        ([(1, ON, ALICE), (3, ON, ALICE), (6, OFF, ALICE)], [(ALICE, 1, 6)]),
        ([(1, ON, ALICE), (2, "refreshdebuff", ALICE), (6, OFF, ALICE)], [(ALICE, 1, 6)]),
        ([(1, ON, ALICE), (3, ON, BOB), (4, OFF, ALICE), (7, OFF, BOB)], [(ALICE, 1, 7)]),
        ([(1, ON, ALICE), (3, OFF, ALICE), (3, ON, BOB), (7, OFF, BOB)], [(ALICE, 1, 3), (BOB, 3, 7)]),
        ([(1, ON, ALICE), (1, OFF, ALICE)], []),
        ([(3, OFF, ALICE)], []),
        ([(1, ON, 99), (3, OFF, 99)], [(None, 1, 3)]),
    ],
    ids=["applied again", "refreshed", "two at once", "one after another", "held nobody", "no start", "unknown caster"],
)
def test_an_aura_up_without_a_break_is_one_span(rows, spans):
    table = [(t, kind, HOWL, by, None, ADD, 1) for t, kind, by in rows]
    assert [(s.by, s.start_ms, s.end_ms) for s in held(*table)] == spans


def test_one_players_catches_with_a_spell_are_one_cast_in_both_sections(monkeypatch):
    import helpers.encounter.scene_rows as rows

    # A cast, its aura and its twin have one name and IDs of their own.
    monkeypatch.setattr(rows, "ABILITIES", {STORM_BOLT: "Storm Bolt", STORM_BOLT_AURA: "Storm Bolt", HOWL: "Howl"})
    table = [
        (1_000, ON, STORM_BOLT, ALICE, None, ADD, 1),
        (1_100, ON, HOWL, ALICE, None, ADD, 2),  # another spell
        (1_200, ON, STORM_BOLT, BOB, None, ADD, 3),  # another player
        (1_700, ON, STORM_BOLT_AURA, ALICE, None, ADD, 4),  # 700 ms after the first
        (1_701, ON, STORM_BOLT, ALICE, None, ADD, 5),  # more than that: a cast of its own
        (1_800, ON, STORM_BOLT, 99, None, ADD, 6),  # nobody known
    ]
    body = scene(debuff(1_500, BOB, STORM_BOLT, by=ALICE), control_auras=aura_table(*table))
    assert [c.cast for c in body.enemy_control] == [0, 1, 2, 0, 3, None]
    assert [c.cast for c in body.control] == [0]  # the turned player the same cast caught


def test_the_enemys_death_ends_it():
    rows = [(1_000, ON, HOWL, ALICE, None, ADD, 1), (1_000, ON, HOWL, ALICE, None, ADD, 2)]
    dead = (death(3_000, ADD, 1), death(500, ADD, 2))
    assert [(s.unit.instance, s.end_ms) for s in held(*rows, others=dead)] == [(1, 3_000), (2, None)]
    gone = held(*rows, (3_500, OFF, HOWL, ALICE, None, ADD, 1), others=dead)
    assert [(s.unit.instance, s.end_ms) for s in gone] == [(1, 3_000), (2, None)]


def test_players_are_left_to_the_other_section_and_an_unknown_aura_has_no_effect():
    assert held((1_000, ON, HOWL, ALICE, None, BOB, None)) == []
    [span] = held((1_000, ON, 900_999, ALICE, None, ADD, 1))
    assert span.effect is None


def test_not_recorded_is_not_none():
    gap = SceneGap(section="enemy_control", reason="not_recorded", partial=False)
    assert gap in scene().gaps
    assert "enemy_control" not in {g.section for g in scene(control_auras=aura_table()).gaps}


def test_every_fetched_aura_has_an_effect_by_its_id_or_name(monkeypatch):
    import helpers.encounter.scene_rows as rows

    listed = load_replay_auras().control
    monkeypatch.setattr(rows, "ABILITIES", {c.spell_id: c.name for c in listed})
    table = [(i, ON, c.spell_id, ALICE, None, ADD, 1) for i, c in enumerate(listed)]
    spans = held(*table)
    assert len(spans) == len(listed) and None not in {s.effect for s in spans}


def test_a_recorded_pulls_control_and_movement_buffs(real_events):
    code, fight = "H7z1fqDXjRTFnbtg", 15
    store = ParquetEventStore(real_events / "events")
    key = f"{code}:{fight}"
    [pull] = [p for p in store.pulls(code) if p.fight_id == fight]
    control, movement = (
        replay_aura_table(
            [json.loads((FIXTURES / "replay_auras" / f"{name}.json").read_text(encoding="utf-8"))], pull.start_ms
        )
        for name in ("control", "movement")
    )
    names = store.abilities(code)
    lists = [load_cooldowns(c) for c in ("defensive", "offensive", "utility")]
    src = SceneSource.of(
        *(pull, store.events(key), store.positions(key), store.actors(code), names, None, [], lists),
        control_auras=control,
        movement_auras=movement,
    )
    body = build_scene(src)

    # One Piercing Howl on six adds, for its 8 s.
    assert len(body.enemy_control) == 6
    assert len({(s.unit.actor_id, s.unit.instance) for s in body.enemy_control}) == 6
    assert {(names[s.ability_id], s.effect, s.start_ms) for s in body.enemy_control} == {
        ("Piercing Howl", "slow", 326_875)
    }
    assert {s.end_ms for s in body.enemy_control} == {334_873, 334_884}

    reached = {(names[s.ability_id], s.t_ms): s.reached for s in body.placed}
    assert [len(reached["Wind Rush Totem", t] or []) for t in (15_792, 321_770)] == [12, 22]
    assert [len(reached["Stampeding Roar", t] or []) for t in (172_566, 334_626, 481_027)] == [10, 10, 7]
    assert all(set(r) <= set(pull.friendly_player_ids) for r in reached.values() if r)
    without = SceneSource.of(*(pull, src.events, src.positions, store.actors(code), names, None, [], lists))
    before = {(names[s.ability_id], s.t_ms): s.reached for s in build_scene(without).placed}
    assert {k for k in before if before[k] != reached[k]} == {
        k for k in before if k[0] in ("Wind Rush Totem", "Stampeding Roar")
    }
    assert all(before[k] is None for k in before if before[k] != reached[k])
