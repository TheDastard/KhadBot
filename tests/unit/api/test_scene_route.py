"""
tests/unit/api/test_scene_route.py

``GET /v1/reports/{code}/pulls/{fight}/scene`` on the synthetic report and the recorded ones: its units against the
positions route's, a recorded cast for each ending, its caching, and that nothing in a review depends on it. The rules
on made-up rows are in ``tests/unit/encounter/scene/``.
"""

from __future__ import annotations

import ast
from pathlib import Path
from urllib.parse import quote

import polars as pl
import pytest
from helpers.api.datasets import MULTI_GROUP_REPORT, build_synth

import khadbot.encounter
from khadbot.api.schemas import PullPositions, PullScene
from khadbot.encounter.config_files import encfile_hash, load_encounter_view
from khadbot.encounter.scene import build

LONGEST_RECORDED = (MULTI_GROUP_REPORT, 15)  # Heroic Ula'tek, 618 s
EVERY_ENDING = ("trMgApZCVYkv3jdq", 11)


def get(client, code: str, fight: int, **headers):
    return client.get(f"/v1/reports/{code}/pulls/{fight}/scene", headers=headers)


def parsed(client, code: str, fight: int) -> PullScene:
    resp = get(client, code, fight)
    assert resp.status_code == 200, resp.text
    return PullScene.model_validate(resp.json())


def etag_of(client, code: str = "SYNTH01", fight: int = 1) -> str:
    return get(client, code, fight).headers["etag"]


# ===========================================================================
# The scene
# ===========================================================================


def test_synth_casts(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    assert (body.pull_key, body.gaps, body.unplaced_units) == ("SYNTH01:1", [], [])
    bolts = [c for c in body.casts if c.ability_id == 900401]
    # The add's first bolt is kicked, its second lands on the healer.
    assert [(c.start_ms, c.ended, c.end_ms, c.length_ms) for c in bolts] == [
        (10_000, "kicked", 11_970, 2_000),
        (30_000, "finished", 32_000, 2_000),
    ]
    actors = {a.name: a.actor_id for a in synth_dataset.store.actors("SYNTH01")}
    assert bolts[0].kick is not None and bolts[0].kick.player_id == actors["Betadps"]
    assert bolts[1].hit == [actors["Healz"]]


def test_a_casts_ref_resolves_to_its_start(synth_dataset):
    cast = parsed(synth_dataset.client, "SYNTH01", 1).casts[0]
    resp = synth_dataset.client.get("/v1/evidence/" + quote(cast.event_ref, safe=""))
    assert resp.status_code == 200, resp.text


def test_every_unit_is_the_positions_routes_or_named_as_unplaced(real_dataset):
    unplaced = 0
    for code in real_dataset.store.reports():
        for pull in real_dataset.store.pulls(code):
            body = parsed(real_dataset.client, code, pull.fight_id)
            resp = real_dataset.client.get(f"/v1/reports/{code}/pulls/{pull.fight_id}/positions")
            actors = PullPositions.model_validate(resp.json()).actors
            placed = {(a.id, a.instance) for a in actors}
            named = {(u.actor_id, u.instance) for u in body.unplaced_units}
            units = {(u.actor_id, u.instance) for c in body.casts for u in (c.caster, c.target) if u is not None}
            assert units <= placed | named
            assert not named & placed
            assert named <= units  # only the ones an event names
            players = {a.id for a in actors if a.kind == "player"}
            assert {p for c in body.casts for p in c.hit} <= players
            assert {c.kick.player_id for c in body.casts if c.kick} <= players
            unplaced += len(named)
    assert unplaced  # the recordings do hold such NPCs


def test_each_ending_on_a_recorded_pull(real_dataset):
    code, fight = EVERY_ENDING
    pull_ms = next(p.duration_ms for p in real_dataset.store.pulls(code) if p.fight_id == fight)
    casts = {c.start_ms: c for c in parsed(real_dataset.client, code, fight).casts if c.start_ms != 242_806}
    names = real_dataset.store.abilities(code)

    finished = casts[10_018]
    assert (names[finished.ability_id], finished.ended, finished.length_ms) == ("Mother's Wrath", "finished", 5_017)
    assert finished.target is not None and finished.hit == [finished.target.actor_id]

    kicked = casts[178_452]
    assert (names[kicked.ability_id], kicked.ended, kicked.end_ms) == ("Malice", "kicked", 179_240)
    assert kicked.kick is not None and (kicked.kick.t_ms, kicked.kick.ability_id) == (179_240, 47_528)
    assert (kicked.target, kicked.length_ms) == (None, None)  # no Malice finished in this pull

    died = casts[218_391]
    assert (names[died.ability_id], died.ended, died.end_ms) == ("Writhing Gestation", "caster_died", 218_953)
    assert died.length_ms == 3_005  # from the ones that finished

    unfinished = casts[164_132]
    assert (names[unfinished.ability_id], unfinished.ended, unfinished.end_ms) == ("Hatching Doom", "not_logged", None)

    running = [c for c in parsed(real_dataset.client, code, fight).casts if c.start_ms == 242_806]
    assert [(c.ended, c.end_ms) for c in running] == [("pull_ended", pull_ms)] * 2


def test_every_start_in_the_log_is_one_cast(real_dataset):
    code, fight = LONGEST_RECORDED
    begins = real_dataset.store.events(f"{code}:{fight}", types=["begincast"]).filter(
        (pl.col("data_type").cast(pl.Utf8) == "Casts") & ~pl.col("source_friendly")
    )
    assert begins.height > 50
    assert [c.start_ms for c in parsed(real_dataset.client, code, fight).casts] == begins.sort("seq")["t_ms"].to_list()


def test_the_longest_recorded_pull_is_small(real_dataset):
    resp = get(real_dataset.client, *LONGEST_RECORDED, **{"accept-encoding": "gzip"})
    assert int(resp.headers["content-length"]) < 80_000


# ===========================================================================
# The route
# ===========================================================================


def test_responses_are_gzipped_when_accepted_and_revalidate_by_etag(synth_dataset):
    client = synth_dataset.client
    plain = get(client, "SYNTH01", 1, **{"accept-encoding": "identity"})
    zipped = get(client, "SYNTH01", 1, **{"accept-encoding": "gzip"})
    assert "content-encoding" not in plain.headers and zipped.headers["content-encoding"] == "gzip"
    assert zipped.json() == plain.json()
    assert zipped.headers["cache-control"] == "private, no-cache"
    again = get(client, "SYNTH01", 1, **{"if-none-match": zipped.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")


def test_the_etag_changes_with_a_sections_version(synth_dataset, monkeypatch):
    before = etag_of(synth_dataset.client)
    monkeypatch.setitem(build._VERSIONS, "casts", 999)
    assert etag_of(synth_dataset.client) != before


def test_the_etag_changes_with_the_events_the_positions_and_what_was_cut_short(tmp_path):
    ds = build_synth(tmp_path)
    store, key = ds.store, "SYNTH01:1"
    seen = [etag_of(ds.client)]
    [pull] = [p for p in store.pulls("SYNTH01") if p.pull_key == key]
    events, positions = store.events(key), store.positions(key)

    store.write_pull(pull, events.head(events.height - 1), "other-events", [], positions)
    seen.append(etag_of(ds.client))
    store.write_pull(pull, events, "other-events", [], positions.head(10))
    seen.append(etag_of(ds.client))
    store.write_pull(pull, events, "other-events", ["Interrupts"], positions.head(10))
    seen.append(etag_of(ds.client))
    assert len(set(seen)) == len(seen)


def test_the_etag_changes_with_the_fields_no_reviews_key_covers(tmp_path):
    """A mechanic's ``fix`` stands for every field left out of ``encfile_hash``: the ETag hashes the whole file."""
    ds = build_synth(tmp_path)
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]

    def review_hash() -> str:
        return encfile_hash(load_encounter_view(pull.encounter_id, pull.difficulty, ds.enc_root))

    before = etag_of(ds.client), review_hash()
    assert ds.enc_root is not None
    [file] = [p for p in ds.enc_root.rglob("*.yaml") if "mechanics:" in p.read_text(encoding="utf-8")]
    file.write_text(
        file.read_text(encoding="utf-8").replace("    kind:", "    fix: Move.\n    kind:", 1), encoding="utf-8"
    )
    assert etag_of(ds.client) != before[0]
    assert review_hash() == before[1]


def test_a_pull_stored_before_positions_has_a_scene(tmp_path):
    ds = build_synth(tmp_path)
    store = ds.store
    pull = next(p for p in store.pulls("SYNTH01") if p.fight_id == 2)
    store.write_pull(pull, store.events(pull.pull_key), store.events_hash(pull.pull_key), [], None)
    body = parsed(ds.client, "SYNTH01", 2)
    assert body.casts
    assert {u.name for u in body.unplaced_units} == {"Synthetic Boss", "Synthetic Add"}


@pytest.mark.parametrize(
    ("code", "fight", "error"), [("SYNTH01", 99, "pull_not_found"), ("NOSUCHREPORT", 1, "report_not_found")]
)
def test_unknown_pull_and_report(synth_dataset, code, fight, error):
    resp = get(synth_dataset.client, code, fight)
    assert (resp.status_code, resp.json()["code"]) == (404, error)


# ===========================================================================
# Beside the records, never in them
# ===========================================================================


def test_no_review_depends_on_the_scene(tmp_path):
    root = Path(khadbot.encounter.__file__).parent
    for path in root.rglob("*.py"):
        if path.is_relative_to(root / "scene"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            names += [a.name for a in node.names] if isinstance(node, ast.Import) else []
            assert not any(n.startswith("khadbot.encounter.scene") for n in names), path

    ds = build_synth(tmp_path)
    digest = ds.digest(1)

    def files() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and "sqlite" not in p.name}

    before = files()
    parsed(ds.client, "SYNTH01", 1)
    assert files() == before  # a request stores nothing
    assert ds.digest(1) == digest
