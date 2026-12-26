"""
tests/unit/api/test_tanks_route.py

``GET /v1/reports/{code}/pulls/{fight}/tanks`` and the timeline's spans of who held each boss, on the synthetic report
and the recorded ones: the spans and the counts match the digest's aggro summary, and every ref opens.
"""

from __future__ import annotations

from collections import Counter
from urllib.parse import quote

import pytest

from khadbot.api.schemas import PullTanks, PullTimeline


def served(client, code: str, fight: int) -> PullTanks:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/tanks")
    assert resp.status_code == 200, resp.text
    return PullTanks.model_validate(resp.json())


def timeline(client, code: str, fight: int) -> PullTimeline:
    return PullTimeline.model_validate(client.get(f"/v1/reports/{code}/pulls/{fight}/timeline").json())


def test_the_bands_match_the_digests_aggro_summary(dataset, client):
    data = dataset.encounter_data()
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        line = timeline(client, dataset.code, fight)
        got = served(client, dataset.code, fight)
        summary = {a.npc: a for a in r.digest.aggro}
        assert {h.npc for h in line.tank_holds} == set(summary) == {b.npc for b in got.bosses}
        for npc, a in summary.items():
            swings: Counter[str] = Counter()
            for h in line.tank_holds:
                if h.npc == npc:
                    swings[h.player] += h.swings
            swings = +swings  # a taunt that no swing followed holds no swings
            assert swings.total() == a.swings
            assert {t.name: t.swings for t in a.targets}.items() <= swings.items()
            assert [n for _, n in swings.most_common(len(a.targets))] == [t.swings for t in a.targets]
            assert Counter(t.player for t in line.taunts if t.npc == npc) == Counter(a.taunts)
            boss = next(b for b in got.bosses if b.npc == npc)
            assert boss.swings == a.swings
            assert {h.player: h.swings for h in boss.holders if h.swings} == dict(swings)
        for h in line.tank_holds:
            assert 0 <= h.start_ms <= h.end_ms <= line.duration_ms


def test_every_ref_opens(dataset, client):
    refs = set()
    for fight in dataset.fights:
        got = served(client, dataset.code, fight)
        line = timeline(client, dataset.code, fight)
        told = [got.answer, *got.detail]
        for m in got.moments:
            told += [m.answer, *(s.words for s in m.steps), *([m.note] if m.note else [])]
        refs |= {ref for s in told for ref in s.refs} | {h.ref for h in got.hits}
        refs |= {d.ref for h in got.hits for d in h.up}
        refs |= {h.ref for h in line.tank_holds[:5]} | {t.ref for t in line.taunts[:5]}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


def test_it_moves_nothing_a_review_depends_on(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/digest"
    before = client.get(url).json()["produced_from"]
    served(client, dataset.code, dataset.fights[0])
    assert client.get(url).json()["produced_from"] == before


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/tanks")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
