"""
tests/unit/encounter/scene/test_aims.py

``encounter.scene.aims`` on made-up rows: each way a frontal's direction is known, when each gives none, and what a
pull lacks. A boss file that turns them on is in ``tests/unit/api/test_scene_route.py``; the check against recorded hits
is ``scripts/data/measure_aims.py``.
"""

from __future__ import annotations

import math

import polars as pl
import pytest
from helpers.encounter.scene_rows import (
    ADD,
    ALICE,
    BOB,
    BOLT,
    BOSS,
    PET,
    PULL_MS,
    SLAM,
    begin,
    debuff,
    finish,
    kick,
    scene,
    swing,
    taunt,
)

from khadbot.encounter.config_files import ReplayAim, ReplayAimMark, ReplayTurns, ReplayView, ReplayViewFrontal
from khadbot.encounter.scene import PullScene
from khadbot.encounter.scene.aims import MARK_ENDS_MS, SWING_MS, SceneAim
from khadbot.encounter.scene.models import SceneGap
from khadbot.encounter.store import FACING_SCHEMA

MARK = 900_901
WEST = round(math.pi / 2, 3)
SOUTH = round(math.pi, 3)
EAST = round(3 * math.pi / 2, 3)


def view(aim: ReplayAim | None, turns: ReplayTurns | None = None) -> ReplayView:
    frontal = ReplayViewFrontal(mechanic_id="cone", name="Cone", aim=aim, turns=turns, cone=None, meant_for=None)
    return ReplayView(frontals={BOLT: frontal})


def facings(*samples: tuple[int, int, int, int | None]) -> pl.DataFrame:
    """``(t_ms, actor, instance, facing)``."""
    return pl.DataFrame(list(samples), schema=FACING_SCHEMA, orient="row")


def stand(
    actor: int, x_yd: float, y_yd: float, *times: int, instance: int | None = None, uimap: int = 7
) -> list[tuple]:
    """Samples on WCL's axes, its x east and its y north, from a spot 100 yd off the world's origin each way."""
    times = times or tuple(range(0, PULL_MS + 1, 500))
    return [(t, actor, instance, 10_000 + round(x_yd * 100), 10_000 + round(y_yd * 100), uimap) for t in times]


# Alice east of the boss, Bob south of it.
PLACES = [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0), *stand(BOB, 0, -10)]


def build(
    aim: ReplayAim | None, *rows: dict, positions: list[tuple] = PLACES, turns: ReplayTurns | None = None, **more
) -> PullScene:
    return scene(*rows, positions=positions, replay=view(aim, turns), **more)


def aims(aim: ReplayAim | None, *rows: dict, **more) -> list[SceneAim]:
    return build(aim, *rows, **more).aims


CAST = (begin(10_000), finish(13_000))
MARKED = ReplayAimMark(marked_by=MARK)

# ---------------------------------------------------------------------------
# Facing
# ---------------------------------------------------------------------------


def test_a_facing_is_the_casters_own_at_the_finish_and_has_no_preview():
    table = facings((10_000, BOSS, 1, -157), (13_000, BOSS, 1, -314), (13_100, BOSS, 1, -471))
    result = build("facing", *CAST, facing=table)
    [aim] = result.aims
    assert aim.settled_heading == pytest.approx(WEST, abs=0.005)
    assert (aim.known_by, aim.player_id, aim.preview_from_ms) == ("facing", None, None)
    assert (aim.start_ms, aim.settled_from_ms, aim.end_ms) == (10_000, 13_000, 13_000)
    assert (aim.caster.actor_id, aim.ability_id) == (BOSS, BOLT)
    assert aim.cast_ref == result.casts[0].event_ref == "ev:MADEUP01:1:event:0"
    assert aim.event_ref == "ev:MADEUP01:1:event:1"
    assert "aims" not in {g.section for g in result.gaps}


@pytest.mark.parametrize(
    "sample",
    [(11_900, BOSS, 1, -314), (13_001, BOSS, 1, -314), (13_000, BOSS, 1, None), (13_000, ADD, 1, -314)],
    ids=["over a second old", "later", "rows that disagree", "another unit"],
)
def test_a_facing_that_does_not_say_gives_no_aim_and_no_gap(sample):
    result = build("facing", *CAST, facing=facings(sample))
    assert result.aims == []
    assert "aims" not in {g.section for g in result.gaps}


def test_a_pull_without_facings_says_so_only_when_it_needed_them():
    missing = SceneGap(section="aims", reason="not_recorded", partial=False)
    assert missing in build("facing", *CAST).gaps
    assert build("facing", *CAST).aims == []
    assert "aims" not in {g.section for g in build("facing", begin(10_000, SLAM), finish(13_000, SLAM)).gaps}
    assert "aims" not in {g.section for g in build("melee_target", *CAST).gaps}


def test_a_facing_aim_never_falls_back_to_the_casts_target():
    assert aims("facing", begin(10_000), finish(13_000, target=ALICE), facing=facings()) == []


# ---------------------------------------------------------------------------
# The cast's target
# ---------------------------------------------------------------------------


def test_a_cast_target_is_the_player_the_finish_names():
    [aim] = aims("cast_target", begin(10_000), finish(13_000, target=ALICE))
    assert (aim.known_by, aim.player_id, aim.preview_from_ms) == ("cast_target", ALICE, None)
    assert aim.settled_heading == EAST


def test_a_finish_that_names_nobody_an_npc_or_several_gives_no_aim():
    assert aims("cast_target", *CAST) == []
    assert aims("cast_target", begin(10_000), finish(13_000, target=ADD)) == []
    two = (finish(13_010, 900_402, target=ALICE), finish(13_010, 900_402, target=BOB))  # its damage, on two players
    assert aims("cast_target", *CAST, *two) == []


# ---------------------------------------------------------------------------
# The melee target
# ---------------------------------------------------------------------------


def test_a_melee_target_is_followed_from_the_start_and_settles_where_they_stand_at_the_finish():
    walking = [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0, 0, 12_500), *stand(ALICE, 0, -10, 13_000, 13_500)]
    [aim] = aims("melee_target", swing(9_000, ALICE), *CAST, positions=walking)
    assert (aim.known_by, aim.player_id) == ("melee_target", ALICE)
    assert (aim.preview_from_ms, aim.settled_from_ms, aim.end_ms) == (10_000, 13_000, 13_000)
    assert aim.settled_heading == SOUTH


def test_a_swing_during_the_cast_starts_the_preview():
    [aim] = aims("melee_target", swing(9_000, BOB), swing(11_000, ALICE), *CAST)
    assert (aim.player_id, aim.preview_from_ms, aim.start_ms) == (ALICE, 11_000, 10_000)


@pytest.mark.parametrize(
    ("rows", "player"),
    [
        ([swing(9_000, ALICE), swing(14_000, ALICE)], ALICE),
        ([swing(9_000, ALICE), swing(14_000, BOB)], None),
        ([swing(9_000, ALICE), taunt(13_500, BOB), swing(14_000, BOB)], ALICE),
        ([swing(9_000, ALICE), taunt(12_000, BOB), swing(14_000, BOB)], None),
        ([swing(9_000, ALICE), taunt(12_000, BOB)], None),
        ([swing(9_000, ALICE), taunt(8_000, BOB), swing(14_000, ALICE)], ALICE),
        ([swing(9_000, ALICE), swing(14_000, BOB), taunt(14_500, BOB)], None),
        ([swing(9_000, ALICE), swing(13_000 + SWING_MS + 1, BOB)], ALICE),
        ([swing(13_000 - SWING_MS - 1, ALICE)], None),
        ([swing(9_000, ALICE), swing(9_500, PET)], None),
        ([swing(9_000, ALICE, ADD)], None),
        ([], None),
    ],
    ids=[
        "both swings agree",
        "the next swing is at another",
        "a swap after the finish",
        "a taunt during the cast",
        "a taunt during the cast and no next swing",
        "a taunt before the last swing",
        "a taunt after the next swing explains nothing",
        "a next swing long after",
        "a last swing long before",
        "it was on a pet",
        "another unit's swing",
        "no swing",
    ],
)
def test_who_the_caster_was_meleeing(rows, player):
    assert [a.player_id for a in aims("melee_target", *CAST, *rows)] == ([player] if player else [])


def test_two_adds_of_one_kind_keep_their_own_targets():
    places = [*stand(ADD, 0, 0, instance=1), *stand(ADD, 0, 0, instance=2), *PLACES]
    rows = [swing(9_000, ALICE, ADD, 1), swing(9_000, BOB, ADD, 2)]
    rows += [begin(10_000, caster=ADD, instance=n) for n in (1, 2)]
    rows += [finish(13_000, caster=ADD, instance=n) for n in (1, 2)]
    found = aims("melee_target", *rows, positions=places)
    assert [(a.caster.instance, a.player_id, a.settled_heading) for a in found] == [(1, ALICE, EAST), (2, BOB, SOUTH)]


# ---------------------------------------------------------------------------
# The marked player
# ---------------------------------------------------------------------------


def test_a_marked_frontal_without_a_cast_time_runs_from_the_mark_and_has_no_row_in_casts():
    result = build(MARKED, debuff(9_000, ALICE, MARK), finish(13_000), debuff(13_010, ALICE, MARK, "removedebuff"))
    assert result.casts == []
    [aim] = result.aims
    assert (aim.cast_ref, aim.known_by, aim.player_id) == (None, "marked_player", ALICE)
    assert (aim.start_ms, aim.preview_from_ms, aim.end_ms, aim.settled_heading) == (9_000, 9_000, 13_000, EAST)


def test_a_mark_put_on_during_a_cast_starts_the_preview():
    [aim] = aims(MARKED, *CAST, debuff(11_000, ALICE, MARK))
    assert (aim.start_ms, aim.preview_from_ms) == (10_000, 11_000)


@pytest.mark.parametrize(
    ("rows", "player"),
    [
        ([debuff(9_000, ALICE, MARK), debuff(13_000 - MARK_ENDS_MS, ALICE, MARK, "removedebuff")], ALICE),
        ([debuff(9_000, ALICE, MARK), debuff(12_000, ALICE, MARK, "removedebuff")], None),
        ([debuff(13_001, ALICE, MARK)], None),
        ([debuff(9_000, ALICE, MARK), debuff(9_000, BOB, MARK)], None),
        ([debuff(9_000, ALICE, MARK), debuff(9_000, BOB, MARK, by=ADD)], ALICE),
        ([debuff(9_000, ALICE, MARK, by=ADD)], ALICE),
        ([debuff(9_000, ALICE, SLAM)], None),
    ],
    ids=[
        "gone just before",
        "gone long before",
        "marked too late",
        "two players",
        "two casters each mark one",
        "marked by another unit",
        "another debuff",
    ],
)
def test_who_was_marked(rows, player):
    assert [a.player_id for a in aims(MARKED, *CAST, *rows)] == ([player] if player else [])


# ---------------------------------------------------------------------------
# Locking when the cast starts, or following until the finish
# ---------------------------------------------------------------------------

# Alice walks from east of the boss to south of it while it casts.
WALKING = [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0, *range(0, 10_001, 500)), *stand(ALICE, 0, -10, 13_000, 13_500)]
WAYS: list[tuple[ReplayAim, list[dict]]] = [
    ("cast_target", [begin(10_000), finish(13_000, target=ALICE)]),
    ("melee_target", [swing(9_000, ALICE), *CAST]),
    (MARKED, [debuff(9_000, ALICE, MARK), *CAST]),
]


@pytest.mark.parametrize(("aim", "rows"), WAYS)
def test_a_locking_frontal_points_where_its_target_stood_when_the_cast_began(aim, rows):
    [locked] = aims(aim, *rows, positions=WALKING, turns="locks")
    assert (locked.settled_heading, locked.settled_from_ms) == (EAST, 10_000)
    assert (locked.start_ms, locked.preview_from_ms, locked.end_ms) == (10_000, None, 13_000)


@pytest.mark.parametrize(("aim", "rows"), WAYS)
def test_a_following_one_settles_at_the_finish_and_so_does_one_nobody_has_measured(aim, rows):
    [follows] = aims(aim, *rows, positions=WALKING, turns="follows")
    assert (follows.settled_heading, follows.settled_from_ms) == (SOUTH, 13_000)
    assert aims(aim, *rows, positions=WALKING, turns=None) == [follows]


@pytest.mark.parametrize(
    ("samples", "settled"),
    [
        ([(9_900, -157), (10_030, -314), (10_300, -314), (13_000, -314)], 10_030),
        ([(9_900, -314), (13_000, -314)], 13_000),
        ([(10_030, -200), (10_400, -314), (13_000, -314)], 10_400),
        ([(10_030, -314), (11_000, None), (12_000, -314), (13_000, -314)], 12_000),
    ],
    ids=["just after the start", "only the finish", "it turned a moment longer", "rows that disagree"],
)
def test_a_locked_facing_holds_from_the_first_sample_that_shows_it(samples, settled):
    table = facings(*((t, BOSS, 1, f) for t, f in samples))
    [aim] = aims("facing", *CAST, facing=table, turns="locks")
    assert aim.settled_heading == pytest.approx(WEST, abs=0.005)
    assert (aim.start_ms, aim.settled_from_ms, aim.end_ms) == (10_000, settled, 13_000)
    [follows] = aims("facing", *CAST, facing=table, turns="follows")
    assert follows.settled_from_ms == 13_000


def test_a_locking_frontals_melee_target_is_who_it_was_on_when_the_cast_began():
    taken_over = [swing(9_000, ALICE), taunt(11_000, BOB), swing(12_000, BOB), *CAST]
    assert [a.player_id for a in aims("melee_target", *taken_over, turns="locks")] == [ALICE]
    assert [a.player_id for a in aims("melee_target", *taken_over, turns="follows")] == [BOB]


def test_a_mark_that_comes_after_the_start_locks_when_it_comes():
    [aim] = aims(MARKED, *CAST, debuff(11_000, ALICE, MARK), turns="locks")
    assert (aim.start_ms, aim.settled_from_ms) == (10_000, 11_000)
    [unbarred] = aims(MARKED, debuff(9_000, ALICE, MARK), finish(13_000), positions=WALKING, turns="locks")
    assert (unbarred.start_ms, unbarred.settled_from_ms, unbarred.settled_heading) == (9_000, 9_000, EAST)


# ---------------------------------------------------------------------------
# Which casts have one, and from where
# ---------------------------------------------------------------------------


def test_a_frontal_without_an_aim_or_a_finish_has_no_row():
    swung = swing(9_000, ALICE)
    assert aims(None, swung, *CAST) == []
    assert scene(swung, *CAST, positions=PLACES).aims == []
    assert aims("melee_target", swung, begin(10_000), kick(11_000)) == []
    assert aims("melee_target", swung, begin(10_000)) == []


def test_a_spells_later_cast_rows_are_ticks_beside_its_starts():
    assert len(aims("melee_target", swing(9_000, ALICE), *CAST, finish(14_000), finish(15_000))) == 1


def test_rows_of_one_unbarred_cast_are_one_frontal():
    rows = [swing(9_000, ALICE), finish(13_000), finish(13_020), finish(16_000)]
    assert [a.end_ms for a in aims("melee_target", *rows)] == [13_000, 16_000]


@pytest.mark.parametrize(
    "positions",
    [
        [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0, 11_000)],
        [*stand(BOSS, 0, 0, 11_000), *stand(ALICE, 10, 0)],
        [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0, uimap=8)],
        [*stand(BOSS, 0, 0), *stand(ALICE, 0.5, 0)],
        stand(BOSS, 0, 0),
    ],
    ids=["an old place", "the caster's is old", "another map", "on top of each other", "never placed"],
)
def test_without_both_places_there_is_no_direction(positions):
    assert aims("melee_target", swing(9_000, ALICE), *CAST, positions=positions) == []


def test_a_place_is_read_between_two_samples():
    walking = [*stand(BOSS, 0, 0), *stand(ALICE, 10, 0, 12_500), *stand(ALICE, 0, -10, 13_500)]
    [aim] = aims("melee_target", swing(9_000, ALICE), *CAST, positions=walking)
    assert aim.settled_heading == round(5 * math.pi / 4, 3)  # halfway: south-east


def test_a_pull_without_positions_says_so():
    result = build("melee_target", swing(9_000, ALICE), *CAST, positions=[])
    assert SceneGap(section="aims", reason="not_recorded", partial=False) in result.gaps
    by_facing = build("facing", *CAST, positions=[], facing=facings((13_000, BOSS, 1, -314)))
    assert len(by_facing.aims) == 1 and "aims" not in {g.section for g in by_facing.gaps}


@pytest.mark.parametrize(
    ("aim", "spec", "gap"),
    [
        ("melee_target", "Threat", True),
        ("melee_target", "Debuffs", False),
        (MARKED, "Debuffs", True),
        ("cast_target", "Threat", False),
        ("cast_target", "Casts-Enemies", True),
    ],
)
def test_only_the_rows_an_aim_reads_can_be_cut_short(aim, spec, gap):
    result = build(aim, swing(9_000, ALICE), *CAST, truncated=[spec])
    assert (SceneGap(section="aims", reason="truncated", partial=bool(result.aims)) in result.gaps) == gap
