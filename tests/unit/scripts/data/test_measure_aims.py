"""
tests/unit/scripts/data/test_measure_aims.py

The frontal figures: how a frontal is named on the command line, and that a made-up frontal is counted as aimed, hitting
inside its cone and following its target, on players other than the one it was aimed at.
"""

from __future__ import annotations

import argparse
from collections import defaultdict

import pytest
from helpers.encounter.scene_rows import ALICE, BOB, BOLT, BOSS, PULL, begin, death, finish, hit, scene_source, swing
from helpers.scripts import load_script

from khadbot.encounter.config_files import ReplayAimMark, ReplayView

script = load_script("data", "measure_aims")

CAROL = 12
PULL_OF_THREE = PULL.model_copy(update={"friendly_player_ids": [ALICE, BOB, CAROL]})


def test_a_frontal_from_the_command_line():
    ability, frontal = script.frontal_of("900401=melee_target@60x35")
    assert (ability, frontal.aim, frontal.cone.angle_deg, frontal.cone.range_yd) == (900401, "melee_target", 60, 35)
    assert script.frontal_of("900501=900502@45x15")[1].aim == ReplayAimMark(marked_by=900502)
    for bad in ("900401", "900401=tank@60x35", "900401=facing@60"):
        with pytest.raises(argparse.ArgumentTypeError):
            script.frontal_of(bad)


def stand(actor: int, x_yd: float, y_yd: float, times: range) -> list[tuple]:
    return [(t, actor, None, 10_000 + round(x_yd * 100), 10_000 + round(y_yd * 100), 7) for t in times]


def measured(hits: list[int], *rows: dict) -> script.Tally:
    """Alice goes from east of the boss to south of it during a cast; Bob stays east and Carol south."""
    whole = range(0, 20_001, 500)
    places = [*stand(BOSS, 0, 0, whole), *stand(BOB, 12, 0, whole), *stand(CAROL, 0, -12, whole)]
    places += [*stand(ALICE, 10, 0, range(0, 10_001, 500)), *stand(ALICE, 0, -10, range(12_000, 20_001, 500))]
    src = scene_source(
        *(
            swing(9_000, ALICE),
            begin(10_000),
            finish(13_000),
            *({**hit(13_020, p), "target_friendly": True} for p in hits),
            *rows,
        ),
        positions=places,
        pull=PULL_OF_THREE,
        replay=ReplayView(frontals=dict([script.frontal_of(f"{BOLT}=melee_target@60x35")])),
    )
    tallies: dict[int, script.Tally] = defaultdict(script.Tally)
    script.measure(src, tallies)
    return tallies[BOLT]


def test_who_else_was_hit_tells_whether_it_followed():
    tally = measured([ALICE, CAROL])
    assert (tally.casts, tally.aimed, tally.hits, tally.others) == (1, 1, [True], [True])
    [turning] = tally.turning.values()
    assert (turning.casts, turning.hit) == (1, 1)
    assert (dict(turning.inside), dict(turning.unhit)) == ({"finish": 1}, {"start": 1})
    [locked] = measured([ALICE, BOB]).turning.values()
    assert (dict(locked.inside), dict(locked.unhit)) == ({"start": 1}, {"finish": 1})


def test_the_dead_do_not_count_as_missed():
    [turning] = measured([ALICE, CAROL], death(5_000, BOB)).turning.values()
    assert dict(turning.unhit) == {}
