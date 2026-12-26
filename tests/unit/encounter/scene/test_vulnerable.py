"""
tests/unit/encounter/scene/test_vulnerable.py

``encounter.scene.vulnerable`` on a made-up boss: hits on a player who already had the debuff that makes them worse.
"""

from __future__ import annotations

from helpers.encounter.made_up_scene import RAID, aura, boss_file, death, hit, mechanic, source

from khadbot.encounter.scene.vulnerable import SceneVulnerableHit, build_vulnerable

STRIKE, SORE, SLAM, BRUISE = 720_001, 720_002, 720_003, 720_004

STRIKES = mechanic("strikes", [STRIKE], kind="unavoidable")
SORES = mechanic("sores", [SORE], kind="debuff", replay={"debuffs": [{"ability_id": SORE, "worsens": [STRIKE]}]})
FILE = boss_file(STRIKES, SORES)


def slams(**more) -> dict:
    """Slams that each add a stack: three make one set, by the mechanic's own rule when it has one."""
    replay = {"debuffs": [{"ability_id": BRUISE, "worsens": [SLAM]}]}
    return boss_file(mechanic("slams", [SLAM, BRUISE], kind="unavoidable", replay=replay, **more))


def found(file: dict | None, *rows: dict, **more) -> list[SceneVulnerableHit]:
    return build_vulnerable(source(file, *rows, **more))[0]


def test_the_hit_that_gives_the_debuff_never_counts_itself():
    # The log writes the debuff a moment before or after the hit that gives it, or in the same millisecond.
    rows = [
        *(aura(9_960, 1, SORE), hit(10_000, 1, STRIKE)),
        *(hit(10_000, 2, STRIKE), aura(10_040, 2, SORE)),
        *(aura(10_000, 3, SORE), hit(10_000, 3, STRIKE)),
    ]
    assert found(FILE, *rows) == []
    [again] = found(FILE, *rows, hit(12_000, 2, STRIKE), at=[(12_000, 2, 4.0)])
    assert (again.t_ms, again.player_id, again.stacks, again.immune, again.killed) == (12_000, 2, 1, False, False)
    assert (again.mechanic_id, again.ability_id, again.aura_ability_id) == ("strikes", STRIKE, SORE)
    assert again.at is not None and again.at.uimap_id == 7


def test_a_refresh_keeps_it_and_a_removal_or_a_death_ends_it():
    rows = [aura(10_000, p, SORE) for p in (1, 2, 3)]
    rows += [aura(11_000, 1, SORE, "refreshdebuff"), aura(11_000, 2, SORE, "removedebuff"), death(11_000, 3)]
    assert [v.player_id for v in found(FILE, *rows, *[hit(15_000, p, STRIKE) for p in (1, 2, 3)])] == [1]


def test_an_immune_hit_is_told_apart():
    # A hit an immunity stops has hit type 10 and no damage; an absorbed one still lands.
    rows = [aura(10_000, p, SORE) for p in (1, 2)]
    rows += [hit(12_000, 1, STRIKE, 0, hit_type=10), hit(12_000, 2, STRIKE, 0, absorbed=900)]
    assert [(v.player_id, v.immune) for v in found(FILE, *rows, death(12_100, 1))] == [(1, True), (2, False)]


def test_a_killing_hit_counts_though_its_debuff_row_ends_first():
    rows = [aura(10_000, 1, SORE), aura(11_970, 1, SORE, "removedebuff"), hit(12_000, 1, STRIKE), death(12_030, 1)]
    [killed] = found(FILE, *rows)
    assert killed.killed
    rows = [aura(10_000, 2, SORE), hit(12_000, 2, STRIKE), death(14_000, 2)]
    assert [v.killed for v in found(FILE, *rows)] == [False]


def test_stacks_the_mechanics_rule_allows_are_the_plan():
    rows: list[dict] = []
    for n, t in enumerate((10_000, 13_000, 16_000, 40_000), start=1):
        rows += [hit(t, 1, SLAM), aura(t + 5, 1, BRUISE, "applydebuff" if n == 1 else "applydebuffstack", n)]
    limited = slams(failure={"rule": "debuff_stacks_gt", "value": 3})
    assert [(v.t_ms, v.stacks) for v in found(limited, *rows)] == [(40_000, 3)]
    assert [v.stacks for v in found(slams(), *rows)] == [1, 2, 3]  # with no rule, every hit after the first


def test_a_player_outside_the_pull_is_not_here():
    outsider = max(RAID) + 1
    assert found(FILE, aura(10_000, outsider, SORE), hit(12_000, outsider, STRIKE)) == []


def test_rows_cut_short_leave_a_gap_only_when_a_debuff_worsens_something():
    for key in ("DamageTaken", "Debuffs", "Deaths"):
        [gap] = build_vulnerable(source(FILE, truncated=(key,)))[1]
        assert (gap.section, gap.partial) == ("vulnerable", False)
    assert build_vulnerable(source(boss_file(STRIKES), truncated=("Debuffs",))) == ([], [])
    assert build_vulnerable(source(None, truncated=("Debuffs",))) == ([], [])
