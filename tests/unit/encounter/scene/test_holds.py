"""
tests/unit/encounter/scene/test_holds.py

``encounter.scene``'s holds on made-up rows: who each boss was attacking.
"""

from __future__ import annotations

from helpers.encounter.scene_rows import ADD, ALICE, BOB, BOSS, PET, _row, scene

from khadbot.encounter.scene.holds import SceneHold

TAUNT = 900_821


def _swing(t: int, player: int, boss: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "Threat", "cast", boss, player, 1, source_instance=instance)


def _taunt(t: int, player: int, boss: int = BOSS) -> dict:
    return _row(t, "Threat", "applydebuff", player, boss, TAUNT, target_instance=1)


def _short(holds: list[SceneHold]) -> list[tuple]:
    return [(h.boss.actor_id, h.player_id, h.start_ms, h.end_ms) for h in holds]


def test_a_tank_swap_is_two_holds_and_nothing_more():
    result = scene(_swing(1_000, ALICE), _swing(3_000, ALICE), _taunt(5_000, BOB), _swing(7_000, BOB))
    # The second runs to the boss's last swing: it went quiet long before the pull ended.
    assert _short(result.holds) == [(BOSS, ALICE, 1_000, 5_000), (BOSS, BOB, 5_000, 7_000)]
    assert [h.event_ref for h in result.holds] == ["ev:MADEUP01:1:event:0", "ev:MADEUP01:1:event:2"]
    assert [h.swapped_from for h in result.holds] == [None, ALICE]
    # A hold states who had the boss and whom it left: nothing in it judges the swap.
    assert set(SceneHold.model_fields) == {"event_ref", "boss", "player_id", "start_ms", "end_ms", "swapped_from"}


def test_a_swap_is_from_a_hold_that_ran_to_within_2_s_of_it():
    # Alice's hold ends at her last swing, when the boss goes quiet for more than 20 s.
    def after(quiet_ms: int) -> list[int | None]:
        rows = [_swing(1_000, ALICE), _swing(2_000, ALICE), _swing(2_000 + quiet_ms, BOB), _swing(40_000, BOB)]
        return [h.swapped_from for h in scene(*rows).holds][:2]

    assert after(20_000) == [None, ALICE]  # not quiet for long enough to end her hold early
    assert after(20_001) == [None, None]  # it ended 20 s ago: the boss only picks somebody


def test_the_same_player_again_is_no_swap_and_each_boss_has_its_own():
    second = [_swing(1_500, BOB, instance=2), _swing(2_500, ALICE, instance=2), _swing(9_000, ALICE, instance=2)]
    rows = [_swing(1_000, ALICE), _swing(2_000, ALICE), _swing(9_000, ALICE), *second]
    assert [(h.boss.instance, h.player_id, h.swapped_from) for h in scene(*rows).holds] == [
        (None, ALICE, None),
        (2, BOB, None),
        (2, ALICE, BOB),
    ]


def test_a_boss_row_without_an_instance_is_the_same_unit_as_instance_1():
    result = scene(
        _swing(1_000, ALICE), _swing(2_000, ALICE, instance=1), _swing(3_000, BOB, instance=1), _swing(4_000, BOB)
    )
    assert [(h.player_id, h.start_ms) for h in result.holds] == [(ALICE, 1_000), (BOB, 3_000)]
    assert result.holds[0].end_ms == 3_000


def test_only_bosses_and_only_players_are_held():
    rows = [_swing(1_000, ALICE, boss=ADD), _swing(2_000, PET), _swing(4_000, ALICE), _swing(6_000, ALICE)]
    assert [(h.boss.actor_id, h.player_id) for h in scene(*rows).holds] == [(BOSS, ALICE)]


def test_no_threat_rows_give_no_holds_and_cut_ones_a_gap():
    assert scene().holds == []
    gaps = scene(truncated=["Threat"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "holds"] == [("truncated", False)]
