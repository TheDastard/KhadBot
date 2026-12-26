"""
tests/unit/encounter/scene/test_kicks.py

``encounter.scene``'s kick list on made-up rows: one row per interrupt of an enemy, and must-kick casts that got through
without a cast bar.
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
    SLAM,
    begin,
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


def _short(kicks: list[SceneKick]) -> list[tuple]:
    return [(k.t_ms, k.caster.actor_id, k.ability_id, k.outcome, k.player_id) for k in kicks]


def test_every_interrupt_of_an_enemy_is_a_row_with_or_without_a_cast_bar():
    # Two at once, then a channel (no begincast), then a pet's.
    rows = [begin(1_000), kick(2_000), kick(2_000, by=BOB), kick(9_000, SLAM, by=PET)]
    result = scene(*rows, kick(8_000, target=ALICE, by=BOSS))  # an enemy interrupting a player is not one
    assert _short(result.kicks) == [
        (2_000, BOSS, BOLT, "kicked", ALICE),
        (2_000, BOSS, BOLT, "kicked", BOB),
        (9_000, BOSS, SLAM, "kicked", BOB),
    ]
    assert {(k.kick_ability_id, k.must_kick) for k in result.kicks} == {(KICK, False)}
    assert result.kicks[0].event_ref == "ev:MADEUP01:1:event:1"
    assert all(k.must_kick == (k.ability_id == BOLT) for k in scene(*rows, enc=_must(BOLT)).kicks)


def test_a_must_kick_instant_cast_that_nobody_interrupted_got_through():
    [row] = scene(finish(3_000), enc=_must(BOLT)).kicks
    assert (row.outcome, row.player_id, row.kick_ability_id, row.must_kick) == ("got_through", None, None, True)
    assert (row.t_ms, row.caster.actor_id, row.event_ref) == (3_000, BOSS, "ev:MADEUP01:1:event:0")


def test_without_a_rule_nothing_is_said_to_have_got_through():
    assert scene(finish(3_000)).kicks == []
    assert scene(finish(3_000, SLAM), enc=_must(BOLT)).kicks == []


def test_a_cast_with_a_bar_shows_its_own_ending_instead():
    result = scene(begin(1_000), finish(3_000), enc=_must(BOLT))
    [cast] = result.casts
    assert (cast.must_kick, cast.ended, cast.kick, result.kicks) == (True, "finished", None, [])


def test_an_interrupt_before_the_casters_next_cast_stopped_it():
    # A channel: the cast row starts it and the interrupt comes later.
    stopped = scene(finish(3_000), kick(4_000), finish(10_000), enc=_must(BOLT)).kicks
    assert [(k.t_ms, k.outcome) for k in stopped] == [(4_000, "kicked"), (10_000, "got_through")]


def test_each_instance_is_interrupted_on_its_own():
    rows = [finish(3_000, caster=ADD, instance=1), finish(3_000, caster=ADD, instance=2)]
    rows.append(kick(3_050, target=ADD, instance=2))
    assert [(k.caster.instance, k.outcome) for k in scene(*rows, enc=_must(BOLT)).kicks] == [
        (1, "got_through"),
        (2, "kicked"),
    ]


def test_rows_cut_short_are_a_gap():
    gaps = scene(truncated=["Interrupts"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "kicks"] == [("truncated", False)]
