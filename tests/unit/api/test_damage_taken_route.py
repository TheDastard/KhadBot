"""
tests/unit/api/test_damage_taken_route.py

``GET /v1/reports/{code}/pulls/{fight}/damage-taken`` on the synthetic report and the recorded ones: it agrees with the
pull's records and its timeline, its refs open through the evidence route, and it moves nothing that is stored.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api.schemas import PullDamageTaken
from khadbot.encounter.evidence import EncounterData


def served(client, code: str, fight: int) -> PullDamageTaken:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/damage-taken")
    assert resp.status_code == 200, resp.text
    return PullDamageTaken.model_validate(resp.json())


def test_agrees_with_the_records_and_the_timeline(dataset, client):
    data = dataset.encounter_data()
    raid = {c.spell_id for c in data.cooldown_registries()[0].cooldowns if c.target == "raid"}
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        got = served(client, dataset.code, fight)
        line = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()
        assert (got.pull_key, got.outcome) == (r.pull.pull_key, "kill" if r.pull.kill else "wipe")
        assert {(w.ref, w.t_ms, w.state == "covered") for w in got.windows} == {
            (w.ref, w.t_ms, w.covered) for w in r.windows
        }
        drawn = {c["ref"]: c for c in line["cooldowns"] if c["category"] == "defensive" and c["spell_id"] in raid}
        assert {c.ref: (c.t_ms, c.end_ms) for c in got.casts} == {
            ref: (c["t_ms"], c["end_ms"]) for ref, c in drawn.items()
        }
        for h in got.big_hits:
            seconds = slice(h.from_ms // 1000, h.to_ms // 1000)
            assert h.damage == sum(line["damage_taken_per_s"][seconds])
        assert got.after_wipe.windows == sum(w.after_wipe for w in got.windows)


def test_the_synthetic_wipe(synth_dataset):
    got = served(synth_dataset.client, "SYNTH01", 1)
    assert got.answer.text == "A raid cooldown was up 1 of the 2 times Synth Cataclysm hit."
    assert [(c.name, c.player, c.note) for c in got.casts] == [("Synth Link Totem", "Healz", "up for #1")]


def test_every_ref_opens(dataset, client):
    refs = set()
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        told = [got.answer, *got.detail, *got.lanes]
        for w in got.windows:
            told += [w.answer, *w.detail, *w.row, *(c.question for c in w.to_check if c.question)]
        told += [s for h in got.big_hits for s in h.sentences]
        refs |= {ref for s in told for ref in s.refs} | {c.ref for c in got.casts}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


def test_with_no_encounter_file_no_window_is_known(dataset, tmp_path):
    data = EncounterData(dataset.store, enc_root=tmp_path / "no_files", **dataset.registries)
    client = TestClient(build_app(data, data_dir=tmp_path))
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        assert (got.has_encounter_file, got.windows_known, got.windows) == (False, False, [])
        assert got.detail[0].text == "No damage windows are known for this boss."
        assert "damage window" not in got.answer.text


def test_it_moves_nothing_a_review_depends_on(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/digest"
    before = client.get(url).json()["produced_from"]
    served(client, dataset.code, dataset.fights[0])
    assert client.get(url).json()["produced_from"] == before


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/damage-taken")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
