"""
tests/unit/api/test_story_route.py

``GET /v1/reports/{code}/pulls/{fight}/story`` on the synthetic report and the recorded ones: it serves the engine's
story, whose refs all resolve through the evidence route, and moves nothing that is stored.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest

from khadbot.api.schemas import PullStory
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import pull_facts
from khadbot.encounter.analysis.pull_story import pull_story


def told(client, code: str, fight: int) -> PullStory:
    resp = client.get(f"/v1/reports/{code}/pulls/{fight}/story")
    assert resp.status_code == 200, resp.text
    return PullStory.model_validate(resp.json())


def test_serves_the_engines_story(dataset, client):
    data = dataset.encounter_data()
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        facts = pull_facts(r, data.friendly_registry(), positions=data.store.positions(r.pull.pull_key))
        cause = PullCause() if r.pull.kill else pull_cause(facts)
        got = told(client, dataset.code, fight)
        assert got == pull_story(r, facts, cause, data.cooldown_registries()[0])
        assert got.pull_key == r.pull.pull_key and got.outcome == ("kill" if r.pull.kill else "wipe")


def test_every_ref_opens(dataset, client):
    story = told(client, dataset.code, dataset.fights[0])
    said = [story.verdict, *story.detail, *story.after, *(c.why for c in story.changes)]
    said += [s for step in story.steps for s in step.sentences]
    refs = {ref for s in said for ref in s.refs}
    assert refs
    for ref in refs:
        assert client.get(f"/v1/evidence/{quote(ref, safe='')}").status_code == 200, ref


def test_a_window_deaths_added_up_to_stands_at_its_hit(synth_dataset):
    story = told(synth_dataset.client, "SYNTH01", 1)
    step = next(s for s in story.steps if s.group == "cause")
    assert step.sentences[0].text == "Synth Cataclysm #2 hit at 0:40.0 with no raid cooldown up."
    assert step.t_ms == 40_000
    assert [s.t_ms for s in story.steps] == sorted(s.t_ms for s in story.steps)


def test_the_builds_roles_say_who_tanks(synth_dataset, monkeypatch):
    asked = []

    def spy(r, friendly, **kw):
        asked.append(kw["roles"])
        return pull_facts(r, friendly, **kw)

    monkeypatch.setattr("khadbot.encounter.analysis.night.pull_facts", spy)
    told(synth_dataset.client, "SYNTH01", 1)
    assert asked == [synth_dataset.client.app.state.spec_roles]


def test_a_story_moves_nothing_a_review_depends_on(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/digest"
    before = client.get(url).json()["produced_from"]
    told(client, dataset.code, dataset.fights[0])
    assert client.get(url).json()["produced_from"] == before
    assert not any("cause" in k or "story" in k for k in before)


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/story")
    assert (resp.status_code, resp.json()["code"]) == (404, code)
