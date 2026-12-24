"""
tests/unit/encounter/analysis/test_occurrences.py

What ``mechanic_occurrences`` makes of each rule, on small hand-written pulls, and that its rows add up to the pulls'
own mechanic records.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from helpers.encounter.events import BOSS, PLAYERS, make_actors, make_events, make_pull

from khadbot.encounter.analysis.mechanics import TOP_FAILING_PLAYERS
from khadbot.encounter.analysis.occurrences import MechanicOccurrence, basis, charges, has_chances, mechanic_occurrences
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import EncounterFile, FailureRule

SPELL = 900_100
ADD = 11
MYTHIC = {"difficulties": ["mythic"]}


def encounter(failure: dict, **mechanic) -> EncounterFile:
    return EncounterFile.model_validate(
        {
            "encounter_id": 90001,
            "name": "Synthetic Boss",
            "zone": {"id": 9000, "name": "Synthetic Citadel"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "Phase 1", "start": {"trigger": "pull"}, **MYTHIC}],
            "mechanics": [
                {"id": "m", "name": "M", "ability_ids": [SPELL], "kind": "avoidable", "description": "d",
                 "failure": failure, "cluster_window_ms": 1000, **MYTHIC, **mechanic},
            ],
        }
    )  # fmt: skip


def run(failure: dict, rows: list[dict], *, cutoff_ms: int | None = None, **mechanic) -> list[MechanicOccurrence]:
    enc = encounter(failure, **mechanic)
    a = annotate(make_pull(), make_events(rows), enc, make_actors())
    annotated = SimpleNamespace(pull=a.pull, frame=a.frame, cutoff_ms=cutoff_ms)
    return mechanic_occurrences(SimpleNamespace(enc=enc, annotated=annotated))  # type: ignore[arg-type]


def row(t: int, kind: str, source: int = BOSS, target: int | None = None, **kw) -> dict:
    return {"t_ms": t, "type": kind, "source_id": source, "target_id": target, "ability_id": SPELL, **kw}


def hit(t: int, player: int, amount: int = 100, **kw) -> dict:
    return row(t, "damage", target=player, amount=amount, **kw)


def by_player(o: MechanicOccurrence, value: str) -> dict[int, int | float | bool]:
    return {p.actor_id: getattr(p, value) for p in o.players}


def charged(o: MechanicOccurrence) -> dict[int, int]:
    return {a: n for a, n in by_player(o, "failures").items() if n}


def could(o: MechanicOccurrence) -> set[int]:
    return {p.actor_id for p in o.players if p.could}


# ---------------------------------------------------------------------------
# What a rule can say
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"rule": "any_hit"}, ("failures_only", True, False)),
        ({"rule": "hits_per_cluster_gt", "value": 0}, ("failures_only", True, False)),
        ({"rule": "hits_per_cluster_gt", "value": 1}, ("all", True, True)),
        ({"rule": "soak_count_lt", "value": 3}, ("all", False, False)),
        ({"rule": "cast_completed"}, ("all", False, False)),
        ({"rule": "debuff_duration_gt", "ms": 10}, ("all", True, True)),
        ({"rule": "enemy_aura_applied"}, ("failures_only", False, False)),
    ],
)
def test_what_each_rule_lets_a_view_say(rule, expected):
    r = FailureRule.model_validate(rule)
    assert (basis(r), charges(r), has_chances(r)) == expected


# ---------------------------------------------------------------------------
# Hits
# ---------------------------------------------------------------------------


def test_each_cluster_of_hits_is_one_occurrence():
    first, second = run({"rule": "any_hit"}, [hit(1000, 3), hit(1500, 4), hit(5000, 3, amount=40)])
    assert (first.n, first.t_ms, first.end_ms, first.outcome, charged(first)) == (1, 1000, 1500, "failed", {3: 1, 4: 1})
    assert (second.n, second.damage, by_player(second, "failed_damage")) == (2, 40, {3: 40})
    assert could(first) == set()  # a hit is the only thing the log says, so there is no rate


def test_a_rule_with_clean_occurrences_counts_who_could_have_failed():
    rows = [hit(1000, 3), row(2000, "death", source=BOSS, target=5), hit(5000, 3), hit(5100, 3)]
    clean, failed = run({"rule": "hits_per_cluster_gt", "value": 1}, rows)
    assert (clean.outcome, failed.outcome) == ("clean", "failed")
    assert could(clean) == set(PLAYERS)
    assert could(failed) == {1, 2, 3, 4}  # the dead player could not


def test_only_a_player_with_the_aura_could_fail_a_rule_about_it():
    aura = 900_200
    rows = [
        {**row(100, "applydebuff", target=3), "ability_id": aura},
        {**row(100, "applydebuff", target=4), "ability_id": aura},
        hit(1000, 3),
    ]
    (o,) = run({"rule": "hit_while_aura", "aura_ids": [aura]}, rows)
    assert charged(o) == {3: 1}
    assert could(o) == {3, 4}


def test_a_hit_meant_for_somebody_is_not_judged_without_its_cast():
    failure = {"rule": "hits_on_non_target", "ms": 2000}
    (unjudged,) = run(failure, [hit(5000, 3)])
    assert unjudged.outcome == "not_judged"
    cast = row(4000, "cast", target=3)
    (clean,) = run(failure, [cast, hit(5000, 3)])
    assert (clean.outcome, could(clean)) == ("clean", {1, 2, 4, 5})  # anyone but the player it was meant for
    (failed,) = run(failure, [cast, hit(5000, 3), hit(5000, 4)])
    assert (failed.outcome, charged(failed), could(failed)) == ("failed", {4: 1}, {1, 2, 4, 5})


def test_a_soak_is_the_raids_to_fail_and_keeps_how_many_stood_in_it():
    clean, failed = run({"rule": "soak_count_lt", "value": 2}, [hit(1000, 3), hit(1000, 4), hit(9000, 3)])
    assert (clean.outcome, clean.measured) == ("clean", 2)
    assert (failed.outcome, failed.measured, failed.failures, charged(failed)) == ("failed", 1, 1, {})


# ---------------------------------------------------------------------------
# Casts
# ---------------------------------------------------------------------------

COMPLETED = {"rule": "cast_completed"}


def begin(t: int, unit: int = 1) -> dict:
    return row(t, "begincast", source=ADD, source_instance=unit)


def done(t: int, unit: int = 1) -> dict:
    return row(t, "cast", source=ADD, source_instance=unit)


def dies_(t: int, unit: int) -> dict:
    return row(t, "death", source=BOSS, target=ADD, target_instance=unit)


def test_casts_begun_together_are_one_occurrence():
    rows = [begin(1000, 1), begin(1500, 2), done(5000, 1), dies_(3000, 2), begin(20_000, 3), dies_(21_000, 3)]
    failed, clean = run(COMPLETED, rows)
    assert (failed.outcome, failed.started, failed.measured, failed.failures) == ("failed", 2, 1, 1)
    assert (clean.outcome, clean.started, clean.measured, clean.end_ms) == ("clean", 1, 0, 21_000)


def test_a_cast_the_pull_ended_during_is_neither_clean_nor_failed():
    rows = [begin(1000, 1), done(5000, 1), begin(58_000, 2)]
    _, last = run(COMPLETED, rows)
    assert last.outcome == "unresolved"
    # Older than any completed cast ran: whatever stopped it, it was not still going.
    _, stopped = run(COMPLETED, [begin(1000, 1), done(5000, 1), begin(40_000, 2)])
    assert stopped.outcome == "clean"
    # With no completed cast to measure by, an unfinished one is never claimed clean.
    (unknown,) = run(COMPLETED, [begin(40_000, 1)])
    assert unknown.outcome == "unresolved"


def test_a_unit_starting_again_as_it_goes_off_is_not_a_new_occurrence():
    rows = [begin(1000), done(5000), begin(5100)]
    (only,) = run(COMPLETED, rows)
    assert (only.outcome, only.started) == ("failed", 1)
    # A caster that is kicked can really cast again straight away.
    failed, again = run({"rule": "not_interrupted"}, rows)
    assert (failed.outcome, again.t_ms) == ("failed", 5100)


def test_a_cast_mechanics_hits_are_in_one_damage_row():
    rows = [begin(1000), done(2000), hit(2100, 3), hit(9000, 3), hit(9000, 4)]
    damage, cast = run(COMPLETED, rows)
    assert (damage.part, damage.n, damage.outcome, damage.damage) == ("damage", 0, "not_judged", 300)
    assert (cast.part, cast.damage) == ("judged", 0)


# ---------------------------------------------------------------------------
# Auras
# ---------------------------------------------------------------------------


def on(t: int, player: int) -> dict:
    return row(t, "applydebuff", target=player)


def off(t: int, player: int) -> dict:
    return row(t, "removedebuff", target=player)


def test_applications_together_are_one_occurrence_and_a_late_failure_is_the_waves():
    rows = [on(1000, 3), on(1000, 4), off(2000, 4), off(8000, 3), on(20_000, 3), off(21_000, 3)]
    first, second = run({"rule": "debuff_duration_gt", "ms": 5000}, rows)
    assert (first.outcome, charged(first), could(first)) == ("failed", {3: 1}, {3, 4})
    assert by_player(first, "measured") == {3: 7000, 4: 1000}
    assert (second.outcome, second.t_ms, could(second)) == ("clean", 20_000, {3})


def test_an_aura_still_on_at_the_end_is_no_chance_to_have_removed_it_too_soon():
    (o,) = run({"rule": "debuff_duration_lt", "ms": 5000}, [on(1000, 3)])
    assert could(o) == set()


# ---------------------------------------------------------------------------
# After the pull was decided
# ---------------------------------------------------------------------------


def test_every_figure_says_how_much_of_it_came_after_the_pull_was_decided():
    rows = [hit(1000, 3), hit(1900, 4), hit(9000, 3)]
    first, second = run({"rule": "any_hit"}, rows, cutoff_ms=1500)
    assert first.after_wipe is False  # its first failure came before
    assert by_player(first, "failures_after") == {3: 0, 4: 1}
    assert by_player(first, "damage_after") == {3: 0, 4: 100}
    assert (second.after_wipe, by_player(second, "failed_damage_after")) == (True, {3: 100})


def test_an_occurrence_keeps_each_failure_row_with_who_it_is_charged_to():
    first, second = run({"rule": "any_hit"}, [hit(1000, 3), hit(1900, 4), hit(9000, 3)], cutoff_ms=1500)
    assert [(x.t_ms, x.blamed_id, x.after) for x in first.failure_rows] == [(1000, 3, False), (1900, 4, True)]
    (late,) = second.failure_rows
    assert (late.seq, late.after) == (second.seq, True)
    (short,) = run({"rule": "soak_count_lt", "value": 2}, [hit(1000, 3)])
    assert [x.blamed_id for x in short.failure_rows] == [None]


# ---------------------------------------------------------------------------
# Against the records
# ---------------------------------------------------------------------------


def assert_adds_up(r) -> None:
    """Every hit, failure and point of damage in the pull's mechanic records is in exactly one occurrence row."""
    found = mechanic_occurrences(r)
    ruled = {m.id for m in r.enc.mechanics if m.failure} if r.enc else set()
    assert {o.mechanic_id for o in found} <= ruled
    actors = {a.actor_id: a.name for a in r.actors}
    for stat in r.mechanics:
        if stat.mechanic_id not in ruled:
            continue
        rows = [o for o in found if o.mechanic_id == stat.mechanic_id]
        assert sum(o.failures for o in rows) == sum(len(o.failure_rows) for o in rows) == stat.failures
        assert sum(o.damage for o in rows) == stat.damage_taken
        assert sum(p.hits for o in rows for p in o.players) == stat.hits
        per_player: dict[str, int] = {}
        for o in rows:
            for p in o.players:
                if p.failures:
                    per_player[actors[p.actor_id]] = per_player.get(actors[p.actor_id], 0) + p.failures
        top = sorted(per_player.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_FAILING_PLAYERS]  # as the record keeps
        assert dict(top) == stat.failures_by_player, (r.pull.pull_key, stat.mechanic_id)


def test_the_rows_of_every_stored_pull_add_up_to_its_mechanic_records(dataset):
    data = dataset.ctx.data
    pulls = [p for code in data.store.reports() for p in data.store.pulls(code)]
    assert pulls
    for p in pulls:
        assert_adds_up(data.records(p.pull_key))
