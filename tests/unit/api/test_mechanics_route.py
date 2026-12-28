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

from khadbot.api.caster_roles import caster_roles
from khadbot.api.schemas import PullMechanics
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.analysis.pull_facts import tanks_of
from khadbot.encounter.config_files import CooldownSpecs, load_cooldown_specs
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.spec_roles import Spec, SpecRoles, load_spec_roles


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
    before = dataset.produced_from()
    served(client, dataset.code, dataset.fights[0])
    assert dataset.produced_from() == before


@pytest.mark.parametrize(("path", "code"), [("NOPE/pulls/1", "report_not_found"), ("{}/pulls/999", "pull_not_found")])
def test_errors(dataset, client, path, code):
    resp = client.get(f"/v1/reports/{path.format(dataset.code)}/mechanics")
    assert (resp.status_code, resp.json()["code"]) == (404, code)


def test_each_players_failed_damage_is_that_of_their_failures(dataset, client):
    """What a mechanic charges a player for, in damage, from before the pull was decided."""
    data = dataset.encounter_data()
    total = 0
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        if r.enc is None:
            continue
        got = served(client, dataset.code, fight)
        logged = {(o.mechanic_id, p.actor_id): 0 for o in mechanic_occurrences(r) for p in o.players}
        for o in mechanic_occurrences(r):
            for p in o.players:
                logged[o.mechanic_id, p.actor_id] += p.failed_damage - p.failed_damage_after
        for m in got.mechanics:
            for p in m.players:
                assert p.failed_damage == logged[m.mechanic_id, p.actor_id], (m.mechanic_id, p.actor_id)
                total += p.failed_damage
    assert total


@pytest.mark.parametrize("with_file", [True, False])
def test_it_names_everyone_in_the_pull_and_guesses_no_role(dataset, tmp_path, client, with_file):
    if not with_file:
        data = EncounterData(dataset.store, enc_root=tmp_path / "no_files", **dataset.registries)
        client = TestClient(build_app(data, data_dir=tmp_path))
    data = dataset.encounter_data()
    for fight in dataset.fights:
        r = data.records(f"{dataset.code}:{fight}")
        got = served(client, dataset.code, fight)
        players = {a.actor_id: a for a in r.actors if a.kind == "player"}
        assert [p.actor_id for p in got.players] == sorted(set(r.pull.friendly_player_ids) & set(players))
        assert [(p.name, p.class_name) for p in got.players] == [
            (players[p.actor_id].name, players[p.actor_id].sub_type) for p in got.players
        ]
        if not dataset.store.builds(r.pull.pull_key):
            tanks = tanks_of(r.annotated, r.actors, (), None)
            spans = cast_spans(r.annotated, data.cooldown_registries(r.pull.encounter_id), r.actors)
            casts = [(c.spell_id, spans[c.ref].caster_id) for c in r.cooldowns]
            shown = caster_roles(casts, (), load_spec_roles(), load_cooldown_specs())
            assert {p.actor_id: p.role for p in got.players} == {
                p.actor_id: "tank" if p.actor_id in tanks else shown.get(p.actor_id) for p in got.players
            }


def test_a_player_with_no_known_role_is_a_healer_by_a_cast_only_healers_have(synth_dataset, monkeypatch):
    client = synth_dataset.client
    before = {p.actor_id: p.role for p in served(client, "SYNTH01", 1).players}
    r = synth_dataset.encounter_data().records("SYNTH01:1")
    spans = cast_spans(r.annotated, synth_dataset.encounter_data().cooldown_registries(), r.actors)
    totem = next(c for c in r.cooldowns if c.spell_id == 900301)
    caster = spans[totem.ref].caster_id
    assert before[caster] is None
    monkeypatch.setattr(
        client.app.state,
        "spec_roles",
        SpecRoles(by_id={9002: Spec.model_validate({"class": "Shaman", "spec": "x", "role": "healer"})}),
    )
    totems = {"spell_id": 900301, "name": "x", "class": "Shaman", "spec_ids": [9002]}
    specs = {"simc_commit": "c" * 40, "wow_build": "1", "spells": [totems]}
    monkeypatch.setattr(client.app.state, "cooldown_specs", CooldownSpecs.model_validate(specs))
    monkeypatch.setattr(type(synth_dataset.ctx.data.store), "builds", lambda *_: None)
    # By actor ID, and nobody else's role moves: a tank by the boss's swings stays one.
    assert {p.actor_id: p.role for p in served(client, "SYNTH01", 1).players} == before | {caster: "healer"}
