"""
tests/unit/encounter/scene/test_stack_bursts.py

``encounter.scene``'s stacks that burst at a limit, on made-up rows.
"""

from __future__ import annotations

from helpers.encounter.scene_rows import ALICE, BOB, BOSS, _row, scene

from khadbot.encounter.config_files import ReplayStackLimit, ReplayView, ReplayViewDebuff
from khadbot.encounter.scene.stack_bursts import SceneStackBurst

VENOM, BURST = 900_811, 900_812
BURSTS = ReplayStackLimit(stacks=5, outcome="bursts", burst_id=BURST, source="made up")
KILLS = ReplayStackLimit(stacks=5, outcome="kills", source="made up")


def _view(limit: ReplayStackLimit) -> ReplayView:
    debuff = ReplayViewDebuff(
        mechanic_id="venom",
        name="Venom",
        dispellable=False,
        lasts_ms=None,
        no_fixed_length=True,
        then=None,
        radius=None,
        stack_limit=limit,
        tank_stacks=None,
    )
    return ReplayView(debuffs={VENOM: debuff})


def _bursts(*rows: dict, limit: ReplayStackLimit = BURSTS) -> list[SceneStackBurst]:
    return scene(*rows, replay=_view(limit)).stack_bursts


def _stack(t: int, n: int, player: int = ALICE) -> dict:
    return _row(t, "Debuffs", "applydebuffstack", BOSS, player, VENOM, stack=n)


def _gone(t: int, player: int = ALICE) -> dict:
    return _row(t, "Debuffs", "removedebuff", BOSS, player, VENOM)


def _hit(t: int, player: int = ALICE, amount: int = 400) -> dict:
    return _row(t, "DamageTaken", "damage", BOSS, player, BURST, amount=amount, absorbed=50)


def test_the_hit_as_the_stacks_go_is_a_burst():
    (burst,) = _bursts(_stack(1_000, 4), _hit(5_001), _gone(5_000))
    assert (burst.t_ms, burst.player_id, burst.stacks, burst.damage, burst.killed) == (5_001, ALICE, 4, 450, False)
    assert (burst.ability_id, burst.debuff_id, burst.mechanic_id) == (BURST, VENOM, "venom")
    assert burst.event_ref == "ev:MADEUP01:1:event:2"


def test_players_bursting_together_are_a_row_each_in_log_order():
    rows = [_stack(1_000, 4), _stack(1_000, 3, BOB), _gone(5_000, BOB), _hit(5_000, BOB), _gone(5_001), _hit(5_001)]
    assert [(b.player_id, b.stacks) for b in _bursts(*rows)] == [(BOB, 3), (ALICE, 4)]


def test_a_burst_that_leaves_a_stack_counts_too():
    left = _row(5_000, "Debuffs", "removedebuffstack", BOSS, ALICE, VENOM, stack=1)
    assert [(b.t_ms, b.stacks) for b in _bursts(_stack(1_000, 4), left, _hit(5_000))] == [(5_000, 4)]


def test_only_a_death_the_log_credits_to_it_is_its_kill():
    rows = [_stack(1_000, 4), _gone(5_000), _hit(5_000)]
    credited = _row(5_003, "Deaths", "death", None, ALICE, BURST)
    assert [b.killed for b in _bursts(*rows, credited)] == [True]
    assert [b.killed for b in _bursts(*rows, {**credited, "ability_id": VENOM})] == [False]
    assert [b.killed for b in _bursts(*rows, {**credited, "target_id": BOB})] == [False]


def test_a_hit_or_a_removal_alone_is_no_burst():
    assert _bursts(_stack(1_000, 4), _hit(3_000), _gone(5_000)) == []  # the stacks stayed, so not the burst
    assert _bursts(_stack(1_000, 4), _gone(5_000)) == []  # removed by something else
    assert _bursts(_stack(1_000, 4), _gone(5_000), _hit(5_000, BOB)) == []
    assert _bursts(_stack(1_000, 4), _hit(60_000)) == []  # still up when the pull ended


def test_a_limit_that_kills_has_no_bursts():
    assert _bursts(_stack(1_000, 4), _gone(5_000), _hit(5_000), limit=KILLS) == []


def test_rows_cut_short_are_a_gap():
    for spec in ("Debuffs", "DamageTaken"):
        gaps = scene(truncated=[spec], replay=_view(BURSTS)).gaps
        assert [(g.reason, g.partial) for g in gaps if g.section == "stack_bursts"] == [("truncated", False)]
