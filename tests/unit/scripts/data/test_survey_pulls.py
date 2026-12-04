"""
tests/unit/scripts/data/test_survey_pulls.py

The pull survey over a hand-built event frame: enemy damage and killing blows, casts and their gaps, auras on players,
enemy units with their lowest health, and deaths. A player's pet is never counted as an enemy.
"""

from __future__ import annotations

import polars as pl
from helpers.scripts import load_script

script = load_script("data", "survey_pulls")

BOSS, ADD, PLAYER, PET = 50, 51, 1, 2
GAME_IDS = {BOSS: 9000, ADD: 9001, PLAYER: 0, PET: 0}
ABILITIES = {7: "Slam", 8: "Bite", 9: "Curse", 10: "Pet Zone"}


def _row(t: int, type_: str, src: int, tgt: int, ability: int, **kw: object) -> dict:
    row = {
        "fight": 1, "t_ms": t, "type": type_, "data_type": "x", "source_id": src, "target_id": tgt,
        "ability_id": ability, "amount": None, "unmitigated": None, "stack": None, "hp_pct": None,
        "source_friendly": src == PLAYER, "target_friendly": tgt == PLAYER,
        "source_instance": 0, "target_instance": 0,
    }  # fmt: skip
    row.update(kw)
    return row


def _frame() -> pl.DataFrame:
    rows = [
        _row(1000, "cast", BOSS, PLAYER, 7, hp_pct=90.0),
        _row(1100, "damage", BOSS, PLAYER, 7, amount=500, unmitigated=800),
        _row(31000, "cast", BOSS, PLAYER, 7, hp_pct=60.0),
        _row(31100, "damage", BOSS, PLAYER, 7, amount=700, unmitigated=1000),
        _row(5000, "damage", ADD, PLAYER, 8, amount=100, unmitigated=100, source_instance=1),
        _row(6000, "damage", ADD, PLAYER, 8, amount=100, unmitigated=100, source_instance=2),
        _row(7000, "applydebuff", BOSS, PLAYER, 9),
        _row(8000, "applydebuffstack", BOSS, PLAYER, 9, stack=3),
        _row(9000, "cast", PET, PLAYER, 10),  # a player's pet, not friendly in WCL's eyes
        _row(9500, "damage", PLAYER, BOSS, 0, amount=10, hp_pct=40.0),
        _row(32000, "death", BOSS, PLAYER, 7),
    ]
    return script.mark_enemies(pl.DataFrame(rows), {PLAYER, PET})


def test_damage_sums_enemy_hits_and_killing_blows() -> None:
    out = script.damage(_frame(), ABILITIES, GAME_IDS)
    assert out.select(
        "name", "total", "hits", "players", "first_s", "npcs", "max_unmitigated", "killing_blows"
    ).rows() == [
        ("Slam", 1200, 2, 1, 1.1, "9000", 1000, 1),
        ("Bite", 200, 2, 1, 5.0, "9001", 100, 0),
    ]


def test_casts_leave_out_pets_and_give_the_gap() -> None:
    out = script.casts(_frame(), ABILITIES, GAME_IDS)
    assert out.select("name", "type", "count", "first_s", "median_gap_s", "first_times_s").rows() == [
        ("Slam", "cast", 2, 1.0, 30.0, [1.0, 31.0]),
    ]


def test_auras_count_applications_and_stacks() -> None:
    out = script.auras(_frame(), ABILITIES)
    assert out.select("name", "type", "count", "max_stack").rows() == [
        ("Curse", "applydebuff", 1, None),
        ("Curse", "applydebuffstack", 1, 3),
    ]


def test_units_give_instances_and_lowest_health() -> None:
    out = script.units(_frame(), GAME_IDS, {BOSS: "Boss", ADD: "Add"})
    assert out.select("npc_id", "name", "instances", "lowest_hp_pct").rows() == [
        (9000, "Boss", 1, 40.0),
        (9001, "Add", 2, None),
    ]


def test_deaths_name_the_killing_ability_not_the_player() -> None:
    assert script.deaths(_frame(), ABILITIES).rows() == [(1, 32.0, PLAYER, 7, "Slam")]
