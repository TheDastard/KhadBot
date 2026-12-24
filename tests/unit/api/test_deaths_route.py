"""
tests/unit/api/test_deaths_route.py

``GET /v1/reports/{code}/pulls/{fight}/deaths`` on the synthetic report and the recorded ones: every death of the pull
in the story's groups, with refs that open through the evidence route, moving nothing that is stored.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api.schemas import PullDeaths
from khadbot.encounter.analysis.pull_facts import pull_facts
from khadbot.encounter.evidence import EncounterData


def served(client, code: str, fight: int) -> PullDeaths:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/deaths")
    assert resp.status_code == 200, resp.text
    return PullDeaths.model_validate(resp.json())


def test_serves_every_death(dataset, client):
    data = dataset.encounter_data()
    total = 0
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        got = served(client, dataset.code, fight)
        assert (got.pull_key, got.outcome) == (r.pull.pull_key, "kill" if r.pull.kill else "wipe")
        assert got.has_encounter_file == (r.enc is not None)
        assert [(d.ref, d.t_ms, d.player.actor_id) for d in got.deaths] == [
            (d.ref, d.t_ms, d.actor_id) for d in r.deaths
        ]
        total += len(got.deaths)
        charged = {
            (row["mechanic_id"], row["blamed_id"])
            for row in r.annotated.frame.filter(r.annotated.frame["is_failure"].fill_null(False)).to_dicts()
        }
        for d in got.deaths:
            if d.verdict == "avoidable":
                assert any((s.subject.id, d.player.actor_id) in charged for s in d.hit.shares if s.charged == "self")
    assert total


def test_every_ref_opens(dataset, client):
    refs = set()
    for fight in dataset.fights:
        for d in served(client, dataset.code, fight).deaths:
            told = [d.reason, *d.time.sentences, *d.ready.sentences, *d.hit.sentences]
            refs |= {ref for s in told for ref in s.refs} | {ref for s in d.hit.shares for ref in s.refs}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


def test_with_no_encounter_file_nobody_is_at_fault(dataset, tmp_path):
    """The same pulls through the same route, as a boss nobody has written a file for."""
    data = EncounterData(dataset.store, enc_root=tmp_path / "no_files", **dataset.registries)
    client = TestClient(build_app(data, data_dir=tmp_path))
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        assert not got.has_encounter_file
        assert {d.verdict for d in got.deaths} <= {"survivable", "check", "none", None}


def test_the_builds_roles_say_who_tanks(synth_dataset, monkeypatch):
    asked = []

    def spy(r, friendly, **kw):
        asked.append(kw["roles"])
        return pull_facts(r, friendly, **kw)

    monkeypatch.setattr("khadbot.encounter.analysis.night.pull_facts", spy)
    served(synth_dataset.client, "SYNTH01", 1)
    assert asked == [synth_dataset.client.app.state.spec_roles]


def test_a_verdict_moves_nothing_a_review_depends_on(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/digest"
    before = client.get(url).json()["produced_from"]
    served(client, dataset.code, dataset.fights[0])
    assert client.get(url).json()["produced_from"] == before


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/deaths")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
