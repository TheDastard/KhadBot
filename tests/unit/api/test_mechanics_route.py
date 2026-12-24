"""
tests/unit/api/test_mechanics_route.py

``GET /v1/reports/{code}/pulls/{fight}/mechanics`` on the synthetic report and the recorded ones: every failure of the
pull's records in one of its counts, with refs that open through the evidence route, moving nothing that is stored.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api.schemas import PullMechanics
from khadbot.encounter.evidence import EncounterData


def served(client, code: str, fight: int) -> PullMechanics:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/mechanics")
    assert resp.status_code == 200, resp.text
    return PullMechanics.model_validate(resp.json())


def test_every_failure_of_the_records_is_counted(dataset, client):
    data = dataset.encounter_data()
    total = 0
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        got = served(client, dataset.code, fight)
        assert (got.pull_key, got.outcome) == (r.pull.pull_key, "kill" if r.pull.kill else "wipe")
        assert got.has_encounter_file == (r.enc is not None)
        if r.enc is None:
            continue
        ruled = {m.id for m in r.enc.mechanics if m.failure}
        logged = sum(s.failures for s in r.mechanics if s.mechanic_id in ruled)
        c = got.counts
        assert c.stand_out + c.under == c.failures and c.failures + c.after_wipe == logged
        assert c.killed + c.raid + c.job + c.repeat == c.stand_out
        total += c.failures
    assert total


def test_every_ref_opens(dataset, client):
    refs = set()
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        told = [got.headline, got.summary, got.largest_under, *(s for m in got.mechanics for s in m.text)]
        refs |= {ref for s in told if s for ref in s.refs}
        refs |= {o.ref for m in got.mechanics for o in m.occurrences} | {d.ref for m in got.mechanics for d in m.deaths}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


def test_with_no_encounter_file_nothing_is_a_failure(dataset, tmp_path):
    """The same pulls through the same route, as a boss nobody has written a file for."""
    data = EncounterData(dataset.store, enc_root=tmp_path / "no_files", **dataset.registries)
    client = TestClient(build_app(data, data_dir=tmp_path))
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        r = data.records(f"{dataset.code}:{fight}")
        assert not got.has_encounter_file and not got.mechanics and got.counts.failures == 0
        assert got.taken is not None
        assert [a.damage for a in got.taken.abilities] == sorted((a.damage for a in got.taken.abilities), reverse=True)
        hits = r.annotated.hits
        if (cutoff := r.annotated.cutoff_ms) is not None:
            hits = hits.filter(hits["t_ms"] <= cutoff)
        unnamed = hits.filter(hits["ability_id"].is_null())["amount"].sum() or 0
        assert sum(a.damage for a in got.taken.abilities) + got.taken.own_damage + unnamed == hits["amount"].sum()


def test_it_moves_nothing_a_review_depends_on(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/digest"
    before = client.get(url).json()["produced_from"]
    served(client, dataset.code, dataset.fights[0])
    assert client.get(url).json()["produced_from"] == before


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/mechanics")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
