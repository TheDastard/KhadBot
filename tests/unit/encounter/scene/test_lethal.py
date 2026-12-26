"""
tests/unit/encounter/scene/test_lethal.py

``encounter.scene``'s stacks near a limit, on made-up rows.
"""

from __future__ import annotations

import pytest
from helpers.encounter.scene_rows import ALICE, BOSS, PULL_MS, _row, scene

from khadbot.encounter.config_files import ReplayStackLimit, ReplayView, ReplayViewDebuff
from khadbot.encounter.scene.lethal import SceneLethal, shown_from

VENOM = 900_811


def _view(limit: int | None, burst: int | None = None) -> ReplayView:
    debuff = ReplayViewDebuff(
        mechanic_id="venom",
        name="Venom",
        dispellable=False,
        lasts_ms=None,
        no_fixed_length=True,
        then=None,
        radius=None,
        stack_limit=None
        if limit is None
        else ReplayStackLimit(
            stacks=limit, outcome="kills" if burst is None else "bursts", burst_id=burst, source="made up"
        ),
        tank_stacks=None,
    )
    return ReplayView(debuffs={VENOM: debuff})


def _row_at(t: int, kind: str, stack: int | None = None) -> dict:
    return _row(t, "Debuffs", kind, BOSS, ALICE, VENOM, stack=stack)


def _lethal(*rows: dict, limit: int | None = 5, burst: int | None = None) -> list[SceneLethal]:
    return scene(*rows, replay=_view(limit, burst)).lethal


@pytest.mark.parametrize(("limit", "first"), [(1, 1), (3, 1), (5, 3), (10, 8), (15, 12), (100, 80)])
def test_the_warning_starts_two_or_a_fifth_below_the_limit(limit, first):
    assert shown_from(limit) == first


def test_each_count_near_the_limit_is_a_row_until_it_changes():
    rows = [_row_at(1_000, "applydebuff"), _row_at(2_000, "applydebuffstack", 2)]
    rows += [_row_at(3_000, "applydebuffstack", 3), _row_at(4_000, "applydebuffstack", 4)]
    rows += [_row_at(5_000, "removedebuffstack", 2), _row_at(6_000, "applydebuffstack", 3)]
    out = _lethal(*rows, _row_at(7_000, "removedebuff"))
    assert [(s.stacks, s.start_ms, s.end_ms) for s in out] == [(3, 3_000, 4_000), (4, 4_000, 5_000), (3, 6_000, 7_000)]
    assert {(s.player_id, s.ability_id, s.mechanic_id, s.limit, s.outcome, s.verified) for s in out} == {
        (ALICE, VENOM, "venom", 5, "kills", False)
    }
    assert out[0].event_ref == "ev:MADEUP01:1:event:2"


def test_a_limit_that_bursts_is_not_called_a_kill():
    rows = [_row_at(1_000, "applydebuff"), _row_at(2_000, "applydebuffstack", 4)]
    assert [(s.stacks, s.limit, s.outcome) for s in _lethal(*rows, burst=900_812)] == [(4, 5, "bursts")]


def test_several_stacks_in_one_moment_are_one_row():
    rows = [_row_at(1_000, "applydebuff"), _row_at(1_000, "applydebuffstack", 3)]
    out = _lethal(*rows, _row_at(1_000, "applydebuffstack", 4))
    assert [(s.stacks, s.start_ms, s.end_ms) for s in out] == [(4, 1_000, PULL_MS)]


def test_a_debuff_without_a_limit_warns_of_nothing():
    rows = [_row_at(1_000, "applydebuff"), _row_at(2_000, "applydebuffstack", 99)]
    assert _lethal(*rows, limit=None) == []
    assert scene(*rows).lethal == []


def test_rows_cut_short_are_a_gap():
    gaps = scene(truncated=["Debuffs"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "lethal"] == [("truncated", False)]
