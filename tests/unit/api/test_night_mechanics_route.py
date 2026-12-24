"""
tests/unit/api/test_night_mechanics_route.py

``GET /v1/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics`` and what the report's pull list says ended
each pull.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from urllib.parse import quote

import pytest

from khadbot.api.night_mechanics import mechanic_over_night
from khadbot.api.schemas import BossMechanics, ReportDetail
from khadbot.db.read_models import OccurrenceRow
from khadbot.encounter.config_files import Mechanic
from khadbot.encounter.evidence import EncounterData


def url(dataset) -> str:
    pull = dataset.store.pulls(dataset.code)[0]
    return f"/v1/reports/{dataset.code}/encounters/{pull.encounter_id}/{pull.difficulty}/mechanics"


def served(dataset, client) -> BossMechanics:
    resp = client.get(url(dataset))
    assert resp.status_code == 200, resp.text
    return BossMechanics.model_validate(resp.json())


def summaries(dataset, client) -> dict[int, object]:
    resp = client.get(f"/v1/reports/{dataset.code}")
    assert resp.status_code == 200, resp.text
    return {p.fight: p for g in ReportDetail.model_validate(resp.json()).groups for p in g.pulls}


# ---------------------------------------------------------------------------
# One boss across the night
# ---------------------------------------------------------------------------


def test_every_total_is_the_pulls_own_mechanic_records(dataset, client):
    body = served(dataset, client)
    fights = [p.fight for p in body.pulls]
    assert fights and all(p.state == "ready" for p in body.pulls)
    stats: Counter[tuple[str, str]] = Counter()
    for fight in fights:
        for stat in dataset.records(fight).mechanics:
            stats["failures", stat.mechanic_id] += stat.failures
            stats["damage", stat.mechanic_id] += stat.damage_taken
    for m in body.mechanics:
        assert sum(o.failures for o in m.occurrences) == stats["failures", m.mechanic_id], m.mechanic_id
        taken = sum(t.damage_taken + t.damage_taken_after_wipe for t in m.players)
        assert taken == stats["damage", m.mechanic_id], m.mechanic_id
        charged = sum(t.failures + t.failures_after_wipe for t in m.players)
        assert charged <= stats["failures", m.mechanic_id]
        for t in m.players:
            assert (t.chances is None) == (t.failed_chances is None)
            if t.chances is not None:
                assert t.failed_chances <= t.chances and t.failed_chances_after_wipe <= t.chances_after_wipe
    known = {p.actor_id for p in body.players}
    assert {t.actor_id for m in body.mechanics for t in m.players} <= known


def test_it_is_revalidated_and_gzipped(dataset, client):
    first = client.get(url(dataset), headers={"Accept-Encoding": "gzip"})
    assert first.headers["content-encoding"] == "gzip"
    again = client.get(url(dataset), headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304


def test_new_words_for_the_same_rows_are_a_new_answer(dataset, client, monkeypatch):
    first = client.get(url(dataset)).headers["etag"]
    monkeypatch.setattr("khadbot.api.night_mechanics.BODY_VERSION", "next")
    again = client.get(url(dataset), headers={"If-None-Match": first})
    assert (again.status_code, again.headers["etag"] != first) == (200, True)


def test_every_mechanic_says_how_it_went_and_its_refs_open(dataset, client):
    body = served(dataset, client)
    for m in body.mechanics:
        assert m.summary
        for ref in {r for s in m.summary for r in s.refs}:
            assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/v1/reports/NOPE/encounters/90001/5/mechanics", "report_not_found"),
        ("/v1/reports/{}/encounters/1/5/mechanics", "encounter_not_found"),
    ],
)
def test_errors(dataset, client, path, code):
    resp = client.get(path.format(dataset.code))
    assert (resp.status_code, resp.json()["code"]) == (404, code)


@pytest.mark.parametrize("state", ["pending", "stale"])
def test_a_pull_not_worked_out_under_the_current_rules_is_named_and_not_counted(synth_dataset, monkeypatch, state):
    worked_out = EncounterData.night

    def night(self, records):
        data = worked_out(self, records)
        if records.pull.fight_id != 1:
            return data
        return None if state == "pending" else dataclasses.replace(data, key="an older key")

    monkeypatch.setattr(EncounterData, "night", night)
    body = served(synth_dataset, synth_dataset.client)
    assert [p.state for p in body.pulls if p.fight == 1] == [state]
    assert not any(o.fight == 1 for m in body.mechanics for o in m.occurrences)
    # And what is said of the night is said of the other pulls alone.
    assert not any(":1:" in ref for m in body.mechanics for s in m.summary for ref in s.refs)
    listed = summaries(synth_dataset, synth_dataset.client)
    assert (listed[1].cause_state, listed[1].cause) == (state, None)
    assert listed[2].cause_state == "ready" and listed[2].cause is not None


# ---------------------------------------------------------------------------
# The pull list
# ---------------------------------------------------------------------------


def test_the_pull_list_names_what_the_pulls_story_names(dataset, client):
    listed = summaries(dataset, client)
    for fight in dataset.fights:
        story = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/story").json()
        pull = listed[fight]
        assert pull.cause_state == "ready"
        cause = pull.cause.model_dump()
        assert {k: cause[k] for k in ("short", "basis", "sure", "cause", "sources")} == {
            k: story[k] for k in ("short", "basis", "sure", "cause", "sources")
        }
        deaths = dataset.records(fight).deaths
        first = min(deaths, key=lambda d: d.t_ms, default=None)
        assert (pull.first_death and pull.first_death.ref) == (first and first.ref)


# ---------------------------------------------------------------------------
# Counting over a night
# ---------------------------------------------------------------------------


def occurrence(fight: int, outcome: str, after_wipe: bool, players: dict[int, tuple[int, int, bool]]) -> OccurrenceRow:
    """A row with ``players`` as actor -> (failures, of which after the pull was decided, could)."""
    ids = sorted(players)
    zeros = [0] * len(ids)
    return OccurrenceRow(
        report_code="TEST", fight_id=fight, mechanic_id="m", part="judged", n=1, rule="hit_amount_gt",
        ref=f"ev:TEST:{fight}:event:1", t_ms=1000, end_ms=1000, phase_id=None, outcome=outcome,
        after_wipe=after_wipe, failures=sum(v[0] for v in players.values()), damage=0, started=None, measured=None,
        actor_ids=ids, hits=zeros, damage_by=zeros, damage_after=None,
        failures_by=[players[i][0] for i in ids], failures_after=[players[i][1] for i in ids],
        failed_damage=zeros, failed_damage_after=None, could=[players[i][2] for i in ids], measured_by=None,
        dist_by=None,
    )  # fmt: skip


def test_every_figure_is_split_at_the_moment_each_pull_was_decided():
    mechanic = Mechanic.model_validate(
        {"id": "m", "name": "M", "ability_ids": [1], "kind": "avoidable", "description": "d",
         "failure": {"rule": "hit_amount_gt", "value": 1}, "difficulties": ["mythic"]}
    )  # fmt: skip
    rows = [
        occurrence(1, "failed", False, {3: (1, 0, True), 4: (1, 1, True), 5: (0, 0, True)}),
        occurrence(2, "failed", True, {3: (1, 1, True), 5: (0, 0, True)}),
        occurrence(3, "clean", False, {3: (0, 0, True)}),
        occurrence(4, "failed", False, {3: (1, 0, True)}),  # the kill
        occurrence(5, "unresolved", False, {3: (0, 0, True)}),
    ]
    m = mechanic_over_night(mechanic, rows, kills={4}, ready=[1, 2, 3, 4, 5], code="TEST")

    assert (m.wipes_failed, m.wipes_failed_after_wipe, m.kills_failed) == (1, 1, 1)
    assert [s.text for s in m.summary] == [
        "Failed in 1 of 4 wipes and on the kill.",
        "1 more wipe failed it only after the pull was decided, which isn't counted.",
    ]
    assert m.summary[0].refs == [f"ev:TEST:{f}:mech:m" for f in (1, 2, 4)]
    assert (m.occurrences_judged, m.occurrences_judged_after_wipe) == (3, 1)
    assert (m.occurrences_failed, m.occurrences_failed_after_wipe) == (2, 1)
    by_actor = {t.actor_id: t for t in m.players}
    three, four, five = by_actor[3], by_actor[4], by_actor[5]
    assert (three.failures, three.failures_after_wipe) == (2, 1)
    assert (three.chances, three.chances_after_wipe) == (3, 1)  # the unresolved one is no chance
    assert (three.failed_chances, three.failed_chances_after_wipe) == (2, 1)
    # Their own failure came after, though the occurrence's first one did not.
    assert (four.chances, four.chances_after_wipe, four.failed_chances_after_wipe) == (0, 1, 1)
    # Got it right: the occurrence's own time says which side it is.
    assert (five.chances, five.chances_after_wipe) == (1, 1)
