"""
tests/unit/scripts/data/test_measure_placed.py

The placed-spell figures: which pulls a sample takes, a player's track between samples, and that a made-up ring is put,
logged and found again.
"""

from __future__ import annotations

import math
import random

import polars as pl
import pytest
from helpers.scripts import load_script

from khadbot.encounter.config_files import PlacedSpellEntry, ReplayUtility
from khadbot.encounter.models import Pull
from khadbot.encounter.scene.models import SceneSource, Spot
from khadbot.encounter.scene.placed import PlacedSpell, PlacedSpot
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA

script = load_script("data", "measure_placed")

PLAYERS = list(range(1, 13))
ZONE = PlacedSpellEntry.model_validate(
    {"spell_id": 900_811, "name": "Made up", "class": "Shaman", "find": "fit", "source": "made up"}
    | {"aura_ids": [900_812], "radii_yd": [8], "stands_s": [8]}
)


def pull(fight: int = 1, duration_ms: int = 30_000) -> Pull:
    return Pull(
        report_code="MADEUP",
        fight_id=fight,
        encounter_id=1,
        encounter_name="Made up",
        difficulty=4,
        kill=False,
        last_phase=None,
        boss_pct=None,
        start_ms=0,
        end_ms=duration_ms,
        duration_ms=duration_ms,
        friendly_player_ids=PLAYERS,
    )


def source() -> SceneSource:
    """Twelve players walking through the middle in lines of their own, a sample every 200 ms."""
    samples = []
    for t in range(0, 30_001, 200):
        for p in PLAYERS:
            along = 1800 * math.sin(2 * math.pi * (t / 16_000 + p / 7))
            angle = math.pi * p / len(PLAYERS)
            samples.append((t, p, None, round(along * math.cos(angle)), round(along * math.sin(angle)), 7))
    positions = pl.DataFrame(samples, schema=POSITION_SCHEMA, orient="row")
    events = pl.DataFrame(schema=EVENT_SCHEMA)
    return SceneSource.of(pull(), events, positions, [], {}, None, [], [], ReplayUtility(placed=[ZONE]))


def test_a_sample_takes_every_nth_pull_and_the_longest():
    pulls = [pull(i, 90_000 if i == 5 else 10_000) for i in range(9)]
    assert [p.fight_id for p in script.pick(pulls, 4)] == [0, 4, 5, 8]
    assert script.pick(pulls, 1) == pulls


def test_a_track_is_read_between_samples():
    src = source()
    [(_, x, y)] = script.track_of(src, 3, 5_100, 5_100, 7)
    ends = src.positions.filter((pl.col("actor_id") == 3) & pl.col("t_ms").is_in([5_000, 5_200]))
    assert (x, y) == pytest.approx((ends["x"].mean() / 100, ends["y"].mean() / 100))
    assert script.track_of(src, 3, 5_100, 5_100, 8) == []  # another map


def test_a_made_up_ring_is_found_again():
    spot = PlacedSpot(
        from_ms=5_000,
        to_ms=13_000,
        at=Spot(x=0, y=0, uimap_id=7),
        found="fitted",
        fit="good",
        misfit_pct=0,
        spread_yd=1,
    )
    spell = PlacedSpell(
        event_ref="MADEUP:1:event:0",
        t_ms=5_000,
        ability_id=ZONE.spell_id,
        by=1,
        end_ms=13_000,
        length_ms=8_000,
        radius_yd=8,
        sizes_yd=[8],
        range_yd=None,
        talents_known=False,
        place="known",
        spots=[spot],
        reached=[],
    )
    spread, off = script.made_up(source(), spell, ZONE, random.Random(5))
    assert spread < 5 and off < 2
    assert script.beside([spell, spell.model_copy(update={"t_ms": 9_000})]) == 2
    assert script.beside([spell, spell.model_copy(update={"t_ms": 19_000})]) == 0
