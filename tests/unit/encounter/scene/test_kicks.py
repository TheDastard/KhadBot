"""
tests/unit/encounter/scene/test_kicks.py

``encounter.scene``'s kick list on made-up rows: one row per cast that must be kicked or was interrupted, with how it
ended and who interrupted it.
"""

from __future__ import annotations

from helpers.encounter.scene_rows import (
    ADD,
    ALICE,
    BOB,
    BOLT,
    BOSS,
    KICK,
    PET,
    PULL_MS,
    SLAM,
    begin,
    death,
    encounter,
    finish,
    kick,
    mechanic,
    scene,
)

from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.scene.kicks import SceneKick


def _must(*ability_ids: int) -> EncounterFile:
    bolt = mechanic("bolt", list(ability_ids), failure={"rule": "not_interrupted"}, description="Interrupt it.")
    return encounter(bolt)


def _short(rows: list[SceneKick]) -> list[tuple]:
    """Each row's times, outcome and the players on it."""
    return [(r.start_ms, r.end_ms, r.outcome, [k.player_id for k in r.kickers]) for r in rows]


def test_two_who_interrupted_one_cast_are_both_on_its_row():
    result = scene(begin(1_000), kick(2_000), kick(2_000, by=BOB))
    assert _short(result.kicks) == [(1_000, 2_000, "kicked", [ALICE, BOB])]
    [row] = result.kicks
    assert (row.event_ref, row.length_ms, row.must_kick) == ("ev:MADEUP01:1:event:0", None, False)
    assert row.event_ref == result.casts[0].event_ref
    assert [(k.event_ref, k.t_ms, k.ability_id) for k in row.kickers] == [
        ("ev:MADEUP01:1:event:1", 2_000, KICK),
        ("ev:MADEUP01:1:event:2", 2_000, KICK),
    ]


def test_a_later_second_kicker_keeps_their_own_time():
    [row] = scene(begin(1_000), kick(2_000), kick(2_080, by=BOB), enc=_must(BOLT)).kicks
    assert (row.end_ms, [(k.player_id, k.t_ms) for k in row.kickers]) == (2_000, [(ALICE, 2_000), (BOB, 2_080)])


def test_a_channel_or_an_instant_has_a_row_of_its_own():
    # Two at once on a channel: no begincast, so no bar.
    result = scene(kick(9_000, SLAM), kick(9_050, SLAM, by=BOB))
    assert _short(result.kicks) == [(9_000, 9_000, "kicked", [ALICE, BOB])]
    [row] = result.kicks
    assert (row.event_ref, row.length_ms, row.ability_id, row.must_kick) == ("ev:MADEUP01:1:event:0", None, SLAM, False)
    assert result.casts == []


def test_interrupts_further_apart_stopped_different_casts():
    assert _short(scene(kick(9_000), kick(9_101, by=BOB)).kicks) == [
        (9_000, 9_000, "kicked", [ALICE]),
        (9_101, 9_101, "kicked", [BOB]),
    ]
    # The same after a cast's kick: it doesn't reach back to the cast.
    assert _short(scene(begin(1_000), kick(2_000), kick(2_101, by=BOB)).kicks) == [
        (1_000, 2_000, "kicked", [ALICE]),
        (2_101, 2_101, "kicked", [BOB]),
    ]


def test_a_player_and_their_pet_count_once():
    assert _short(scene(begin(1_000), kick(2_000, by=BOB), kick(2_040, by=PET)).kicks) == [
        (1_000, 2_000, "kicked", [BOB])
    ]


def test_a_kick_belongs_only_to_the_cast_it_stopped():
    # One unit casts the same spell twice; the second is kicked as it starts, within 100 ms of the first's kick.
    rows = [begin(1_000), kick(2_000), begin(2_030), kick(2_050, by=BOB)]
    assert _short(scene(*rows, enc=_must(BOLT)).kicks) == [
        (1_000, 2_000, "kicked", [ALICE]),
        (2_030, 2_050, "kicked", [BOB]),
    ]


def test_a_cast_the_log_gives_no_ending_is_open_never_gone_off():
    [row] = scene(begin(1_000), enc=_must(BOLT)).kicks
    assert (row.outcome, row.end_ms, row.length_ms, row.kickers) == ("open", None, None, [])
    # A cut-short log: the same cast with a usual length that runs past the pull's end.
    rows = [begin(1_000), finish(3_000), begin(PULL_MS - 500)]
    result = scene(*rows, enc=_must(BOLT), truncated=["Casts-Enemies"])
    assert _short(result.kicks) == [(1_000, 3_000, "went_off", []), (PULL_MS - 500, PULL_MS, "open", [])]
    assert [(g.reason, g.partial) for g in result.gaps if g.section == "kicks"] == [("truncated", True)]


def test_a_cast_whose_caster_died_and_an_interrupt_after_the_death():
    result = scene(begin(1_000), death(1_800), kick(1_850), enc=_must(BOLT))
    assert _short(result.kicks) == [(1_000, 1_800, "caster_died", []), (1_850, 1_850, "kicked", [ALICE])]


def test_a_channel_interrupted_after_its_finish_is_kicked():
    [row] = scene(begin(1_000), finish(3_000), kick(5_000), enc=_must(BOLT)).kicks
    assert (row.outcome, row.end_ms, row.length_ms) == ("kicked", 5_000, 2_000)


def test_a_cast_that_need_not_be_kicked_is_listed_only_when_it_was():
    assert scene(begin(1_000), finish(3_000)).kicks == []
    assert scene(begin(1_000)).kicks == []


def test_a_must_kick_cast_with_a_bar_that_nothing_interrupted_went_off():
    [row] = scene(begin(1_000), finish(3_000), enc=_must(BOLT)).kicks
    assert (row.outcome, row.start_ms, row.end_ms, row.length_ms, row.must_kick) == (
        "went_off",
        1_000,
        3_000,
        2_000,
        True,
    )


def test_a_must_kick_instant_cast_that_nobody_interrupted_went_off():
    [row] = scene(finish(3_000), enc=_must(BOLT)).kicks
    assert (row.outcome, row.kickers, row.length_ms, row.must_kick) == ("went_off", [], None, True)
    assert (row.start_ms, row.end_ms, row.caster.actor_id, row.event_ref) == (
        3_000,
        3_000,
        BOSS,
        "ev:MADEUP01:1:event:0",
    )


def test_without_a_rule_nothing_is_said_to_have_got_through():
    assert scene(finish(3_000)).kicks == []
    assert scene(finish(3_000, SLAM), enc=_must(BOLT)).kicks == []


def test_an_interrupt_before_the_casters_next_cast_stopped_it():
    # A channel: the cast row starts it and the interrupt comes later.
    stopped = scene(finish(3_000), kick(4_000), finish(10_000), enc=_must(BOLT)).kicks
    assert [(r.start_ms, r.outcome) for r in stopped] == [(4_000, "kicked"), (10_000, "went_off")]


def test_each_instance_is_interrupted_on_its_own():
    rows = [finish(3_000, caster=ADD, instance=1), finish(3_000, caster=ADD, instance=2)]
    rows.append(kick(3_050, target=ADD, instance=2))
    assert [(r.caster.instance, r.outcome) for r in scene(*rows, enc=_must(BOLT)).kicks] == [
        (1, "went_off"),
        (2, "kicked"),
    ]


def test_a_missing_instance_is_the_first():
    rows = [begin(1_000, caster=ADD), kick(2_000, target=ADD, instance=1), kick(2_000, target=ADD, by=BOB)]
    assert _short(scene(*rows).kicks) == [(1_000, 2_000, "kicked", [ALICE, BOB])]


def test_an_interrupt_by_nobody_known_is_kept():
    [row] = scene(kick(2_000, by=BOSS), kick(2_000, by=BOSS)).kicks
    assert [k.player_id for k in row.kickers] == [None, None]


def test_an_enemy_interrupting_a_player_is_no_row():
    assert scene(kick(8_000, target=ALICE, by=BOSS)).kicks == []


def test_rows_cut_short_are_a_gap():
    gaps = scene(truncated=["Interrupts"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "kicks"] == [("truncated", False)]
