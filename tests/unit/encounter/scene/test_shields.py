"""
tests/unit/encounter/scene/test_shields.py

``encounter.scene``'s enemy buffs on made-up rows, and telling a pull with none from one loaded without them.
"""

from __future__ import annotations

from helpers.encounter.scene_rows import ADD, BOSS, PET, _row, death, scene

from khadbot.encounter.config_files import ReplayView, ReplayViewEnemyBuff
from khadbot.encounter.scene import PullScene

WARD, OTHER = 900_831, 900_832
WARDED = ReplayViewEnemyBuff(mechanic_id="ward", name="Ward", judged=False, kind="shield", label=None)
VIEW = ReplayView(enemy_buffs={WARD: WARDED})


def _buff(t: int, kind: str = "applybuff", target: int = BOSS, ability: int = WARD, instance: int | None = None):
    return _row(t, "Buffs", kind, target, target, ability, target_instance=instance)


def _scene(*rows: dict, fetched: list[str] | None = None, truncated: list[str] | None = None) -> PullScene:
    return scene(*rows, replay=VIEW, fetched=fetched, truncated=truncated)


def _spans(result: PullScene) -> list[tuple]:
    return [(s.unit.actor_id, s.start_ms, s.end_ms) for s in result.shields]


def _gaps(result: PullScene) -> list[tuple[str, bool]]:
    return [(g.reason, g.partial) for g in result.gaps if g.section == "shields"]


def test_a_listed_buff_runs_from_its_apply_to_its_removal():
    result = _scene(_buff(1_000), _buff(2_000), _buff(5_000, "removebuff"), _buff(3_000, ability=OTHER))
    assert _spans(result) == [(BOSS, 1_000, 5_000)]  # a second apply is the same buff
    [shield] = result.shields
    assert (shield.ability_id, shield.mechanic_id, shield.event_ref) == (WARD, "ward", "ev:MADEUP01:1:event:0")


def test_one_never_removed_has_no_end_and_one_already_up_starts_at_the_pull():
    rows = [_buff(1_000, target=ADD, instance=1), _buff(5_000, "removebuff")]
    assert _spans(_scene(*rows)) == [(BOSS, 0, 5_000), (ADD, 1_000, None)]


def test_a_death_within_half_a_second_of_the_removal_is_what_ended_it():
    def ended(*rows: dict) -> bool | None:
        [shield] = _scene(_buff(1_000), _buff(5_000, "removebuff"), *rows).shields
        return shield.ended_by_death

    assert ended() is False
    assert [ended(death(t)) for t in (4_499, 4_500, 5_000, 5_054, 5_500, 5_501)] == [
        False,
        True,
        True,
        True,
        True,
        False,
    ]
    assert ended(death(5_000, ADD)) is False  # another unit's death
    assert ended(death(5_000, instance=2)) is False  # another instance's
    assert ended(death(5_000, instance=1)) is True  # no instance reads as 1


def test_one_never_removed_doesnt_say_what_ended_it():
    [shield] = _scene(_buff(1_000), death(30_000)).shields
    assert (shield.end_ms, shield.ended_by_death) == (None, None)


def test_a_pull_without_enemy_buffs_says_not_recorded_rather_than_none():
    assert _gaps(_scene()) == [("not_recorded", False)]
    assert _gaps(_scene(_buff(1_000, target=PET))) == [("not_recorded", False)]  # pets' buffs come another way
    assert _scene().shields == []


def test_the_manifest_or_any_enemy_buff_shows_they_were_fetched():
    assert _gaps(_scene(fetched=["Buffs-Enemies"])) == []
    assert _gaps(_scene(_buff(1_000, ability=OTHER))) == []


def test_rows_cut_short_are_a_gap():
    assert _gaps(_scene(truncated=["Buffs-Enemies"])) == [("truncated", False)]
    assert _gaps(_scene(_buff(1_000), truncated=["Buffs-Enemies"])) == [("truncated", True)]


def test_without_a_listed_buff_there_is_nothing_to_show():
    assert scene(_buff(1_000)).shields == []
