"""
tests/unit/encounter/analysis/test_pull_facts.py

What ``pull_facts`` gathers for the wipe rule, on small hand-written pulls.
"""

from __future__ import annotations

from types import SimpleNamespace

import polars as pl
import pytest
from helpers.encounter.events import BOSS, PLAYERS, make_actors, make_events, make_positions, make_pull

from khadbot.encounter.analysis.pull_facts import MELEE, PullFacts, pull_facts, tanks_of, usual_damage
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import EncounterFile, FriendlyDamageRegistry
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.spec_roles import Spec, SpecRoles

SLAM, SLAM_ECHO, BEAM, NOVA, SHARED, FURY = 900_100, 900_101, 900_102, 900_103, 900_104, 900_105
ABILITIES = {1: "Melee", 3: "Falling", SLAM: "Synth Slam", SLAM_ECHO: "Synth Slam", BEAM: "Synth Beam",
             NOVA: "Synth Nova", SHARED: "Shared Pain", FURY: "Synth Fury"}  # fmt: skip
MYTHIC = {"difficulties": ["mythic"]}

ENC = EncounterFile.model_validate(
    {
        "encounter_id": 90001,
        "name": "Synthetic Boss",
        "zone": {"id": 9000, "name": "Synthetic Citadel"},
        "file_version": 1,
        "phases": [{"id": "p1", "name": "Phase 1", "start": {"trigger": "pull"}, **MYTHIC}],
        "mechanics": [
            {"id": "synth_slam", "name": "Synth Slam", "ability_ids": [SLAM], "kind": "avoidable", **MYTHIC,
             "description": "Avoid it.", "failure": {"rule": "any_hit"}},
            {"id": "synth_fury", "name": "Synth Fury", "ability_ids": [FURY], "kind": "unavoidable", "severity": "high",
             **MYTHIC, "description": "It ends the fight.", "failure": {"rule": "enemy_aura_applied"}},
        ],
        "damage_windows": [{"id": "nova", "name": "Nova", "ability_ids": [NOVA], **MYTHIC}],
    }
)  # fmt: skip
FRIENDLY = FriendlyDamageRegistry.model_validate(
    {"abilities": [{"ability_id": SHARED, "name": "Shared Pain", "class": "redistribution"}]}
)


def hit(t: int, player: int, ability: int = BEAM, pct: float | None = None, amount: int = 100, **kw) -> dict:
    return {"t_ms": t, "type": "damage", "source_id": BOSS, "target_id": player, "ability_id": ability,
            "hp_pct": pct, "amount": amount, **kw}  # fmt: skip


def gather(rows: list[dict], *, enc: EncounterFile | None = ENC, positions: pl.DataFrame | None = None, **kw) -> PullFacts:  # fmt: skip
    """The facts of a pull of these rows; a ``death`` row may carry ``killing`` and ``overkill`` for its record."""
    dead = [r for r in rows if r["type"] == "death"]
    deaths = [
        SimpleNamespace(
            ref=f"ev:TEST:1:death:{n}", t_ms=r["t_ms"], actor_id=r["target_id"], name=f"P{r['target_id']}",
            killing_ability_id=r.get("ability_id"), overkill=r.get("overkill"),
        )
        for n, r in enumerate(dead, 1)
    ]  # fmt: skip
    pull, actors = make_pull(), make_actors()
    annotated = annotate(pull, make_events(rows), enc, actors, positions=positions)
    records = SimpleNamespace(
        pull=pull, annotated=annotated, enc=enc, actors=actors, abilities=ABILITIES, deaths=deaths, windows=[]
    )
    return pull_facts(records, FRIENDLY, positions=positions, **kw)  # type: ignore[arg-type]


def dies(t: int, player: int, ability: int | None = None, **kw) -> dict:
    return {"t_ms": t, "type": "death", "target_id": player, "ability_id": ability, **kw}


# Three hits of 100 that each took 10% show that everyone has 1,000 health.
CALIBRATE = [hit(t, 5, BEAM, pct) for t, pct in ((100, 100.0), (200, 90.0), (300, 80.0), (400, 70.0))]


# ---------------------------------------------------------------------------
# Damage and its sources
# ---------------------------------------------------------------------------


def test_a_death_counts_the_health_each_source_took_in_ten_seconds():
    rows = [*CALIBRATE, hit(19_999, 1, BEAM, 90), hit(20_000, 1, BEAM, 80), hit(28_000, 1, SLAM, 60, 200)]
    rows += [hit(30_000, 1, 1, 0, 600), dies(30_000, 1, 1)]
    (d,) = gather(rows).deaths
    assert dict(d.fatal) == {"ability:synth_beam": 10, "synth_slam": 20, MELEE: 60}
    assert dict(d.last) == {"synth_slam": 20, MELEE: 60}
    assert (d.killer, d.unexplained, d.off, d.back_ms) == (MELEE, False, False, None)


def test_abilities_of_one_name_are_one_source_and_a_mechanics_name_is_its_own():
    rows = [*CALIBRATE, hit(29_000, 1, SLAM, 80), hit(29_500, 1, SLAM_ECHO, 70), dies(30_000, 1, SLAM_ECHO)]
    f = gather(rows)
    assert dict(f.deaths[0].fatal) == {"synth_slam": 20} and f.deaths[0].killer == "synth_slam"
    assert f.sources["synth_slam"].ability_ids == (SLAM, SLAM_ECHO)


def test_falling_and_the_players_own_damage_are_no_source():
    rows = [*CALIBRATE, hit(29_000, 1, 3, 80), hit(29_500, 1, SHARED, 70), hit(29_600, 1, NOVA, 60), dies(30_000, 1, 3)]
    (d,) = gather(rows).deaths
    assert dict(d.fatal) == {"window:nova": 10} and d.killer is None


def test_with_no_encounter_file_every_source_is_an_ability():
    f = gather([*CALIBRATE, hit(29_000, 1, SLAM, 80), dies(30_000, 1, SLAM)], enc=None)
    assert dict(f.deaths[0].fatal) == {"ability:synth_slam": 10}
    assert (f.failures, dict(f.mechanics), dict(f.boss_gains)) == ((), {}, {})


def test_an_earlier_lifes_hits_dont_count_after_a_resurrection():
    rows = [*CALIBRATE, hit(29_000, 1, BEAM, 80), dies(30_000, 1, BEAM)]
    rows += [{"t_ms": 32_000, "type": "resurrect", "source_id": 2, "target_id": 1}, hit(35_000, 1, SLAM, 10)]
    rows += [dies(35_100, 1, SLAM)]
    first, second = gather(rows).deaths
    assert first.back_ms == 32_000 and second.back_ms is None
    assert dict(second.fatal) == {"synth_slam": 10}


def test_usual_damage_is_the_median_stretch():
    rows = [*CALIBRATE, *(hit(t, p, NOVA, 50) for t in (1_000, 11_000, 21_000) for p in PLAYERS)]
    f = gather(rows)
    assert usual_damage(f, 30_000, 10_000)["window:nova"] == pytest.approx(10)
    assert usual_damage(f, 60_000, 10_000)["window:nova"] == pytest.approx(5)


# ---------------------------------------------------------------------------
# Deaths no hit explains
# ---------------------------------------------------------------------------


def test_a_death_no_hit_explains():
    healthy = [*CALIBRATE, hit(20_000, 1, BEAM, 90)]
    assert gather([*healthy, dies(30_000, 1)]).deaths[0].unexplained
    assert not gather([*healthy, hit(29_900, 1, BEAM, None, 700), dies(30_000, 1, BEAM)]).deaths[0].unexplained
    assert not gather([*healthy, dies(30_000, 1, BEAM, overkill=50)]).deaths[0].unexplained
    assert not gather([*CALIBRATE, hit(20_000, 1, BEAM, 25), dies(30_000, 1)]).deaths[0].unexplained
    assert not gather([*CALIBRATE, dies(30_000, 1)]).deaths[0].unexplained  # no reading: nothing is claimed


def stand(players: list[int], until: int, x: int = 0) -> list[tuple]:
    return [(t, p, x + 10 * p, 0) for p in players for t in range(0, until, 1_000)]


def test_off_the_platform_is_away_from_where_the_living_stood():
    rows = [*CALIBRATE, hit(20_000, 1, BEAM, 90), dies(30_000, 1)]
    away = [*stand(PLAYERS, 28_000), *stand(PLAYERS[1:], 59_000), (29_500, 1, 900, 0)]
    (d,) = gather(rows, positions=make_positions(away)).deaths
    assert d.off and d.unexplained and (d.raid_moved or 0) < 1  # one running back moves the average a little
    near = [*away[:-1], (29_500, 1, 700, 0)]
    assert not gather(rows, positions=make_positions(near)).deaths[0].off
    hit_there = [*rows[:-1], dies(30_000, 1, BEAM, overkill=5)]
    assert not gather(hit_there, positions=make_positions(away)).deaths[0].off
    assert not gather(rows).deaths[0].off  # no positions, no claim


def test_how_fast_the_living_were_moved_together():
    rows = [*CALIBRATE, *(hit(20_000, p, BEAM, 90) for p in PLAYERS), dies(30_000, 1)]
    table = [(t, p, 0, 0) for p in PLAYERS for t in range(0, 27_000, 500)]
    table += [(t, p, (t - 27_000) // 1_000 * 1_200, 0) for p in PLAYERS for t in range(27_000, 30_001, 500)]
    assert gather(rows, positions=make_positions(table)).deaths[0].raid_moved == pytest.approx(12, abs=0.1)
    apart = [(t, p, x if p % 2 else -x, 0) for t, p, x, _ in table]  # running both ways moves nobody together
    assert (gather(rows, positions=make_positions(apart)).deaths[0].raid_moved or 0) < 5


# ---------------------------------------------------------------------------
# Failures, enrages and tanks
# ---------------------------------------------------------------------------


def test_a_failed_occurrence_keeps_its_rows_and_who_is_charged():
    rows = [*CALIBRATE, hit(20_000, 1, SLAM, 50, 400), hit(20_100, 2, SLAM, 50, 200)]
    (f,) = gather(rows).failures
    assert (f.source, f.t_ms, f.refs) == ("synth_slam", 20_000, ("ev:TEST:1:event:4", "ev:TEST:1:event:5"))
    assert (f.blamed, f.raid, f.hit, f.mean_pct) == ({1, 2}, False, {1, 2}, pytest.approx(30))


def test_a_bosss_enrage_and_not_an_adds():
    gain = {"t_ms": 50_000, "type": "applybuff", "source_id": BOSS, "target_id": BOSS, "ability_id": FURY}
    f = gather([*CALIBRATE, gain, {**gain, "t_ms": 51_000, "target_id": 11}])
    assert [(g.t_ms, g.boss, g.ref) for g in f.boss_gains["synth_fury"]] == [(50_000, "Boss", "ev:TEST:1:event:4")]
    assert [(x.t_ms, x.raid) for x in f.failures] == [(50_000, True), (51_000, True)]


def test_a_gain_the_rule_doesnt_count_is_no_enrage():
    def enc(**rule) -> EncounterFile:
        fury = ENC.mechanics[1]
        assert fury.failure is not None
        fury = fury.model_copy(update={"failure": fury.failure.model_copy(update=rule)})
        return ENC.model_copy(update={"mechanics": [ENC.mechanics[0], fury]})

    gain = {"t_ms": 50_000, "type": "applybuff", "source_id": BOSS, "target_id": BOSS, "ability_id": FURY}
    ended = {**gain, "t_ms": 50_900, "type": "removebuff"}
    rows = [*CALIBRATE, gain, ended, {**gain, "t_ms": 55_000}]
    assert [g.t_ms for g in gather(rows).boss_gains["synth_fury"]] == [50_000, 55_000]
    assert [g.t_ms for g in gather(rows, enc=enc(ms=1_000)).boss_gains["synth_fury"]] == [55_000]  # interrupted once
    assert not gather(rows, enc=enc(phases=["p2"])).boss_gains


def swing(t: int, player: int) -> dict:
    return {"t_ms": t, "type": "cast", "data_type": "Threat", "source_id": BOSS, "target_id": player, "ability_id": 1}


def test_tanks_come_from_builds_else_from_the_bosss_swings():
    rows = [swing(1_000 + i, 1 if i < 18 else 2 if i < 20 else 3) for i in range(21)]
    a = annotate(make_pull(), make_events(rows), None, make_actors())
    assert tanks_of(a, make_actors()) == {1}  # two of 21 swings is under a tenth
    specs = {66: ("Protection", "tank"), 65: ("Holy", "healer")}
    roles = SpecRoles(
        {i: Spec.model_validate({"class": "Paladin", "spec": s, "role": r}) for i, (s, r) in specs.items()}
    )
    builds = [PlayerBuild.model_construct(actor_id=4, spec_id=66), PlayerBuild.model_construct(actor_id=1, spec_id=65)]
    assert tanks_of(a, make_actors(), builds, roles) == {4}
    unknown = [PlayerBuild.model_construct(actor_id=4, spec_id=999)]
    assert tanks_of(a, make_actors(), unknown, roles) == {1}
