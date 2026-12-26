"""
tests/unit/api/test_burn_windows_route.py

``GET /v1/reports/{code}/pulls/{fight}/burn-windows`` on the synthetic report and the recorded ones: it agrees with the
pull's records and its timeline, and its refs open through the evidence route.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest

from khadbot.api.schemas import PullBurnWindows


def served(client, code: str, fight: int) -> PullBurnWindows:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/burn-windows")
    assert resp.status_code == 200, resp.text
    return PullBurnWindows.model_validate(resp.json())


def test_agrees_with_the_records_and_the_timeline(dataset, client):
    data = dataset.encounter_data()
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        got = served(client, dataset.code, fight)
        line = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()
        assert (got.pull_key, got.outcome) == (r.pull.pull_key, "kill" if r.pull.kill else "wipe")
        assert [w.ref for w in got.windows] == [b["ref"] for b in line["burns"]]
        uses = {b.ref: b for b in r.burns}
        for w in got.windows:
            assert [c.ref for c in w.used] == [u.cast_ref for u in uses[w.ref].offensives_used]
            assert [(c.player, c.spell_id) for c in w.held] == [(h.player, h.spell_id) for h in uses[w.ref].held]
            assert w.length_ms is None or w.length_ms == w.end_ms - w.start_ms


def test_every_ref_opens(dataset, client):
    refs = set()
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        told = [got.answer, *got.detail]
        for w in got.windows:
            told += [w.answer, *w.detail, *(c.words for c in (*w.held, *w.cast_before) if c.words)]
        refs |= {ref for s in told for ref in s.refs} | {w.ref for w in got.windows}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/burn-windows")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
