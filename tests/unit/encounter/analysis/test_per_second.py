"""
tests/unit/encounter/analysis/test_per_second.py

Damage taken and healing per second: bucketing, the friendly-damage registry's abilities left out, overheal left
out and shield absorbs counted, on a hand-written frame; and on recorded pulls, sums equal to the frame's totals.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.events import BOSS, make_actors, make_events, make_pull
from helpers.encounter.real_fixtures import REAL_PULLS

from khadbot.encounter.analysis.per_second import per_second
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import FriendlyDamageRegistry, load_friendly_damage
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.store import ParquetEventStore

LINK = 98021
REGISTRY = FriendlyDamageRegistry.model_validate(
    {
        "abilities": [
            {"ability_id": LINK, "name": "Link", "class": "redistribution", "origin": "class", "verified": True}
        ]
    }
)


def _series(rows, duration_ms=3_500):
    pull = make_pull(duration_ms=duration_ms, end_ms=duration_ms)
    return per_second(annotate(pull, make_events(rows), None, make_actors()), REGISTRY)


def test_values_land_in_their_whole_second():
    rows = [
        {
            "t_ms": 0,
            "type": "damage",
            "source_id": BOSS,
            "target_id": 1,
            "ability_id": 1,
            "amount": 100,
            "absorbed": 20,
        },
        {"t_ms": 999, "type": "damage", "source_id": BOSS, "target_id": 2, "ability_id": 1, "amount": 5},
        {"t_ms": 1_000, "type": "damage", "source_id": BOSS, "target_id": 2, "ability_id": 1, "amount": 7},
        {"t_ms": 3_400, "type": "damage", "source_id": BOSS, "target_id": 3, "ability_id": 1, "amount": 9},
        {"t_ms": 3_600, "type": "damage", "source_id": BOSS, "target_id": 3, "ability_id": 1, "amount": 1},  # past
        {"t_ms": 500, "type": "damage", "source_id": 1, "target_id": BOSS, "ability_id": 2, "amount": 999},  # enemy
        {"t_ms": 500, "type": "damage", "source_id": 2, "target_id": 3, "ability_id": LINK, "amount": 50},  # listed
    ]
    got = _series(rows)
    assert got.damage_taken == [125, 7, 0, 10]
    assert got.healing == [0, 0, 0, 0]


def test_healing_counts_heals_and_shields_without_overheal():
    rows = [
        {"t_ms": 100, "type": "heal", "source_id": 2, "target_id": 1, "amount": 300, "absorbed": 40, "overheal": 900},
        {"t_ms": 1_100, "type": "heal", "source_id": 2, "target_id": 1, "amount": 0, "overheal": 500},
        {"t_ms": 2_100, "type": "absorbed", "data_type": "Healing", "source_id": 2, "target_id": 3, "amount": 70},
        {"t_ms": 2_200, "type": "heal", "source_id": 2, "target_id": BOSS, "amount": 1_000},  # an enemy healed
    ]
    assert _series(rows).healing == [340, 0, 70, 0]


def test_a_short_pull_has_one_second():
    assert _series([], duration_ms=0) == ([0], [0])


@pytest.fixture(scope="module")
def real_data(real_events):
    return EncounterData(ParquetEventStore(real_events / "events"))


@pytest.mark.parametrize("pull_key", REAL_PULLS)
def test_recorded_series_sum_to_the_frame_totals(real_data, pull_key):
    a = real_data.records(pull_key).annotated
    registry = load_friendly_damage()
    got = per_second(a, registry)
    seconds = -(-a.pull.duration_ms // 1000)
    assert len(got.damage_taken) == len(got.healing) == seconds

    frame = a.frame.with_columns(pl.col("type").cast(pl.Utf8), pl.col("amount", "absorbed").fill_null(0))
    listed = [e.ability_id for e in registry.abilities]
    hits = frame.filter((pl.col("type") == "damage") & pl.col("target_friendly") & ~pl.col("ability_id").is_in(listed))
    heals = frame.filter((pl.col("type") == "heal") & pl.col("target_friendly"))
    shields = frame.filter((pl.col("type") == "absorbed") & pl.col("target_friendly"))
    assert sum(got.damage_taken) == hits["amount"].sum() + hits["absorbed"].sum() > 0
    assert sum(got.healing) == heals["amount"].sum() + heals["absorbed"].sum() + shields["amount"].sum() > 0
