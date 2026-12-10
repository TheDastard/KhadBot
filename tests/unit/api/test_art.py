"""
tests/unit/api/test_art.py

The game art routes over a hand-made local blob store: the encounter listing's portrait and thumbnail paths present
and absent, the spell listing (manifest spells whose file is uploaded), the index re-read every five minutes and a
missing or malformed one meaning nothing is stored, and the file route's PNG, cache header and 404s (a file ID outside
the manifest, one not uploaded, a malformed name). No request leaves the process, and no Blizzard client is built.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import MappingProxyType

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api import openapi_document
from khadbot.api.art import ATTRIBUTION, ArtService, parse_index
from khadbot.api.art_files import ART_INDEX_KEY, ArtFiles, file_key
from khadbot.api.boss_art import BossArt
from khadbot.storage import LocalBlobStore

PNG_PORTRAIT = b"\x89PNG portrait"
PNG_THUMB = b"\x89PNG thumbnail"
PNG_SPELL = b"\x89PNG spell"

REGISTRY = {
    1: BossArt(encounter_id=1, name="Alpha", journal_encounter_id=101, kill_achievement_id=11, verified=False),
    2: BossArt(encounter_id=2, name="Beta", journal_encounter_id=102, kill_achievement_id=22, verified=False),
    3: BossArt(encounter_id=3, name="Gamma", verified=False),
}
FILES = ArtFiles(
    portraits=MappingProxyType({101: 5001, 102: 5002}),
    achievements=MappingProxyType({11: 6001, 22: None}),
    spells=MappingProxyType({99: 7001, 1292403: 7002, 500: None}),
)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _store(tmp_path: Path) -> LocalBlobStore:
    return LocalBlobStore(tmp_path.resolve())


def _upload(store: LocalBlobStore, files: dict[int, bytes], index: dict[str, str] | None = None) -> None:
    for fdid, data in files.items():
        store.put(file_key(fdid), data)
    store.put(ART_INDEX_KEY, json.dumps(index or {str(f): f"{f:016x}" for f in files}).encode())


def _client(tmp_path: Path) -> TestClient:
    return TestClient(build_app(data_dir=tmp_path, boss_art=REGISTRY, art_files=FILES))


# ---------------------------------------------------------------------------
# Listings
# ---------------------------------------------------------------------------


def test_listing_has_paths_for_what_is_uploaded(tmp_path):
    _upload(_store(tmp_path), {5001: PNG_PORTRAIT, 6001: PNG_THUMB})
    response = _client(tmp_path).get("/v1/art/encounters")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=3600"
    body = response.json()
    assert body["attribution"] == ATTRIBUTION
    assert body["encounters"] == [
        {
            "encounter_id": 1,
            "name": "Alpha",
            "portrait_url": f"/v1/art/files/5001.png?v={5001:016x}",
            "thumbnail_url": f"/v1/art/files/6001.png?v={6001:016x}",
        },
        {"encounter_id": 2, "name": "Beta", "portrait_url": None, "thumbnail_url": None},  # 5002 not uploaded
        {"encounter_id": 3, "name": "Gamma", "portrait_url": None, "thumbnail_url": None},
    ]


def test_spell_listing_is_the_manifest_spells_that_are_uploaded(tmp_path):
    _upload(_store(tmp_path), {7001: PNG_SPELL, 7002: PNG_SPELL})
    response = _client(tmp_path).get("/v1/art/spells")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.json() == {
        "attribution": ATTRIBUTION,
        "icons": {"99": f"/v1/art/files/7001.png?v={7001:016x}", "1292403": f"/v1/art/files/7002.png?v={7002:016x}"},
    }


def test_listed_paths_serve_the_stored_pngs(tmp_path):
    _upload(_store(tmp_path), {5001: PNG_PORTRAIT, 6001: PNG_THUMB, 7001: PNG_SPELL})
    client = _client(tmp_path)
    alpha = client.get("/v1/art/encounters").json()["encounters"][0]
    spell = client.get("/v1/art/spells").json()["icons"]["99"]
    for url, data in ((alpha["portrait_url"], PNG_PORTRAIT), (alpha["thumbnail_url"], PNG_THUMB), (spell, PNG_SPELL)):
        response = client.get(url)
        assert response.status_code == 200 and response.content == data
        assert response.headers["content-type"] == "image/png"
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("index", [None, b"not json", b"[1, 2]", b'"text"'])
def test_a_missing_or_malformed_index_means_nothing_is_stored(tmp_path, caplog, index):
    store = _store(tmp_path)
    store.put(file_key(5001), PNG_PORTRAIT)
    if index is not None:
        store.put(ART_INDEX_KEY, index)
    client = _client(tmp_path)
    with caplog.at_level(logging.WARNING, logger="khadbot.api.art"):
        encounters = client.get("/v1/art/encounters").json()["encounters"]
        assert client.get("/v1/art/spells").json()["icons"] == {}
    assert all(e["portrait_url"] is None and e["thumbnail_url"] is None for e in encounters)
    assert sum("Art index" in r.getMessage() for r in caplog.records) == 1  # warned once


def test_bad_index_entries_are_dropped():
    data = json.dumps({"5001": "abc123", "x1": "abc", "5002": "NOT-HEX", "5003": 7, "5004": "../x"}).encode()
    assert parse_index(data) == {5001: "abc123"}


# ---------------------------------------------------------------------------
# Index cache
# ---------------------------------------------------------------------------


def test_the_index_is_reread_every_five_minutes(tmp_path):
    clock = Clock()
    store = _store(tmp_path)
    service = ArtService(REGISTRY, FILES, store, clock=clock)
    assert service.index() == {}
    _upload(store, {5001: PNG_PORTRAIT}, {"5001": "aaaa"})
    assert service.index() == {}  # kept for a few minutes
    clock.now += 299
    assert service.index() == {}
    clock.now += 2
    assert service.index() == {5001: "aaaa"}
    _upload(store, {5001: PNG_PORTRAIT}, {"5001": "bbbb"})
    clock.now += 301
    assert service.index() == {5001: "bbbb"}


# ---------------------------------------------------------------------------
# File route
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename",
    [
        "5002.png",  # in the manifest, not uploaded
        "9999.png",  # not in the manifest, even though a blob exists
        "5001",
        "5001.jpg",
        "abc.png",
        "-5001.png",
        "5001.png.png",
    ],
)
def test_unknown_unuploaded_or_malformed_files_are_404(tmp_path, filename):
    store = _store(tmp_path)
    _upload(store, {5001: PNG_PORTRAIT, 9999: b"secret"})
    response = _client(tmp_path).get(f"/v1/art/files/{filename}")
    assert response.status_code == 404
    assert response.json()["code"] == "art_not_found"


def test_a_file_is_served_without_the_index(tmp_path):
    _store(tmp_path).put(file_key(5001), PNG_PORTRAIT)
    response = _client(tmp_path).get("/v1/art/files/5001.png")
    assert response.status_code == 200 and response.content == PNG_PORTRAIT


# ---------------------------------------------------------------------------
# Wiring and contract
# ---------------------------------------------------------------------------


def test_no_blizzard_client_is_built(tmp_path, monkeypatch):
    import khadbot.blizzard as blizzard

    def _boom(*_a: object, **_k: object) -> None:
        raise AssertionError("the art routes must not build a Blizzard client")

    monkeypatch.setattr(blizzard.BlizzardClient, "from_config", _boom)
    monkeypatch.setattr(blizzard.BlizzardClient, "__init__", _boom)
    with TestClient(build_app(data_dir=tmp_path, boss_art=REGISTRY)) as client:  # the shipped manifest
        assert client.get("/v1/art/encounters").status_code == 200
        assert client.get("/v1/art/spells").status_code == 200


def test_the_contract_shows_the_art_routes():
    paths = openapi_document()
    assert all(p in paths for p in ("/v1/art/encounters", "/v1/art/files/{filename}", "/v1/art/spells"))
    assert "/v1/art/portraits/{filename}" not in paths
