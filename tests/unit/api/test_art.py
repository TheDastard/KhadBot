"""
tests/unit/api/test_art.py

The game art routes over a hand-made local blob store: the encounter listing's portrait and thumbnail paths present
and absent, the spell listing (manifest spells whose file is uploaded), the index re-read every five minutes and a
missing or malformed one meaning nothing is stored, one warning per distinct index that lacks manifest files, and the
file route's PNG, cache header and 404s (a file ID outside the manifest, one not uploaded, a malformed name). No
request leaves the process, and no Blizzard client is built. The floors listing and floor images (registry floors only,
only what the floors index names) are at the end.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from types import MappingProxyType

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api import openapi_document
from khadbot.api.arenas import load_arenas
from khadbot.api.art import ATTRIBUTION, MISSING_LISTED, ArtService, parse_index
from khadbot.api.art_files import (
    ARENAS_INDEX_KEY,
    ART_INDEX_KEY,
    FLOORS_INDEX_KEY,
    ArtFiles,
    arena_key,
    file_key,
    floor_key,
)
from khadbot.api.boss_art import BossArt
from khadbot.api.floors import Floors, load_floors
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


def _partial_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "lacks" in r.getMessage()]


def test_a_full_index_logs_nothing(tmp_path, caplog):
    store = _store(tmp_path)
    _upload(store, {5001: PNG_PORTRAIT, 5002: PNG_PORTRAIT, 6001: PNG_THUMB, 7001: PNG_SPELL, 7002: PNG_SPELL})
    with caplog.at_level(logging.WARNING, logger="khadbot.api.art"):
        assert len(ArtService(REGISTRY, FILES, store).index()) == 5
    assert caplog.records == []


def test_a_partial_index_warns_once_per_distinct_index(tmp_path, caplog):
    clock = Clock()
    store = _store(tmp_path)
    service = ArtService(REGISTRY, FILES, store, clock=clock)
    _upload(store, {5001: PNG_PORTRAIT, 6001: PNG_THUMB, 7001: PNG_SPELL})
    with caplog.at_level(logging.WARNING, logger="khadbot.api.art"):
        service.index()
        clock.now += 301
        service.index()  # the same index read again: quiet
        assert _partial_warnings(caplog) == [
            "Art index art/index.json lacks 2 of 5 manifest files, which the dashboard draws as fallbacks; rerun "
            "scripts/data/upload_art.py. Missing file IDs: 5002, 7002"
        ]
        _upload(store, {5001: PNG_PORTRAIT, 5002: PNG_PORTRAIT})  # a later upload, still partial
        clock.now += 301
        service.index()
        warnings = _partial_warnings(caplog)
        assert len(warnings) == 2 and "lacks 3 of 5 manifest files" in warnings[1]
        assert warnings[1].endswith("Missing file IDs: 6001, 7001, 7002")
    assert len(caplog.records) == 2


def test_a_partial_index_warning_lists_a_capped_number_of_ids(tmp_path, caplog):
    count = MISSING_LISTED + 5
    files = ArtFiles(
        portraits=MappingProxyType({}),
        achievements=MappingProxyType({}),
        spells=MappingProxyType({spell: 9000 + spell for spell in range(1, count + 2)}),
    )
    store = _store(tmp_path)
    _upload(store, {9001: PNG_SPELL})
    with caplog.at_level(logging.WARNING, logger="khadbot.api.art"):
        ArtService(REGISTRY, files, store).index()
    (message,) = _partial_warnings(caplog)
    listed = ", ".join(str(9002 + i) for i in range(MISSING_LISTED))
    assert f"lacks {count} of {count + 1} manifest files" in message
    assert message.endswith(f"Missing file IDs: {listed} and 5 more")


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
    expected = ("/v1/art/encounters", "/v1/art/files/{filename}", "/v1/art/spells", "/v1/art/floors")
    assert all(p in paths for p in (*expected, "/v1/art/floors/{filename}"))
    assert "/v1/art/portraits/{filename}" not in paths


# ---------------------------------------------------------------------------
# Floors
# ---------------------------------------------------------------------------

_TILES = "[" + ", ".join(str(7000 + i) for i in range(12)) + "]"
FLOORS = {
    2610: "{min_x: 980, min_y: -581.25, max_x: 1755, max_y: 581.25}",
    2632: "{min_x: 4610.5, min_y: -12325, max_x: 4939.5, max_y: -11831.25}",
}


def _floors(tmp_path: Path) -> Floors:
    text = "".join(
        f"{ui}:\n  name: Floor {ui}\n  map_id: 1\n  bounds: {b}\n  world_map_tiles: {_TILES}\n  minimap_tiles: []\n"
        for ui, b in FLOORS.items()
    )
    path = tmp_path / "floors.yaml"
    path.write_text(text, encoding="utf-8")
    return load_floors(path)


def _floor_client(tmp_path: Path, floors: Floors | None = None) -> TestClient:
    return TestClient(
        build_app(data_dir=tmp_path, boss_art=REGISTRY, art_files=FILES, floors=floors or _floors(tmp_path))
    )


def _floor_upload(store: LocalBlobStore, images: dict[str, bytes]) -> None:
    index = {}
    for name, data in images.items():
        ui, kind = name.split("-")
        store.put(floor_key(int(ui), kind), data)
        index[name] = "ab12cd34"
    store.put(FLOORS_INDEX_KEY, json.dumps(index).encode())


def test_the_floor_listing_has_bounds_and_paths_for_what_is_uploaded(tmp_path):
    _floor_upload(
        _store(tmp_path), {"2610-world": b"\x89PNG w", "2632-world": b"\x89PNG w2", "2632-minimap": b"\x89PNG m"}
    )
    response = _floor_client(tmp_path).get("/v1/art/floors")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=3600"
    body = response.json()
    assert body["attribution"] == ATTRIBUTION
    assert [f["uimap_id"] for f in body["floors"]] == [2610, 2632]
    first, second = body["floors"]
    assert first == {
        "uimap_id": 2610,
        "name": "Floor 2610",
        "bounds": {"min_x": 980.0, "min_y": -581.25, "max_x": 1755.0, "max_y": 581.25},
        "minimap_url": None,  # blank minimaps are never uploaded
        "world_map_url": "/v1/art/floors/2610-world.png?v=ab12cd34",
    }
    assert second["minimap_url"] == "/v1/art/floors/2632-minimap.png?v=ab12cd34"


def test_the_floor_listing_before_any_upload_has_null_urls(tmp_path):
    body = _floor_client(tmp_path).get("/v1/art/floors").json()
    assert len(body["floors"]) == 2
    assert all(f["minimap_url"] is None and f["world_map_url"] is None for f in body["floors"])


def test_listed_floor_images_are_served_immutably(tmp_path):
    _floor_upload(_store(tmp_path), {"2610-world": b"\x89PNG w"})
    client = _floor_client(tmp_path)
    response = client.get(client.get("/v1/art/floors").json()["floors"][0]["world_map_url"])
    assert response.status_code == 200 and response.content == b"\x89PNG w"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(
    "filename",
    [
        "2610-minimap.png",
        "9999-world.png",
        "2606-world.png",
        "2610-world.jpg",
        "2610-sky.png",
        "2610.png",
        "-world.png",
    ],
)
def test_only_indexed_registry_floor_images_are_served(tmp_path, filename):
    store = _store(tmp_path)
    _floor_upload(store, {"2610-world": b"\x89PNG w"})
    store.put(floor_key(2610, "minimap"), b"stored but not indexed")
    store.put(floor_key(9999, "world"), b"outside the registry")
    store.put(floor_key(2606, "world"), b"in the real registry, not this one")
    response = _floor_client(tmp_path).get(f"/v1/art/floors/{filename}")
    assert response.status_code == 404 and response.json()["code"] == "art_not_found"


def test_the_shipped_floor_registry_is_listed(tmp_path):
    client = TestClient(build_app(data_dir=tmp_path, boss_art=REGISTRY, art_files=FILES))
    ids = [f["uimap_id"] for f in client.get("/v1/art/floors").json()["floors"]]
    assert 2610 in ids and 2632 in ids and ids == sorted(ids)


# ---------------------------------------------------------------------------
# Arena backgrounds
# ---------------------------------------------------------------------------


STAGE_THREE = "3492-ulatek_stage_three"
WEBP_HASH = hashlib.sha256(b"webp").hexdigest()


def _arena_client(tmp_path: Path, index: bytes | None) -> TestClient:
    """Two backgrounds, of which only the stage's own names an image, over a store holding three."""
    folder = tmp_path / "arenas" / "season"
    folder.mkdir(parents=True)
    text = (
        "encounter_id: 3492\nuimap_id: 2610\nbounds: {min_x: 1395, min_y: -160, max_x: 1715, max_y: 160}\ncapture: {}\n"
    )
    (folder / "3492-ulatek.yaml").write_text(text)
    (folder / f"{STAGE_THREE}.yaml").write_text(text + f"phases: [p3]\nimage: {WEBP_HASH}\n")
    store = _store(tmp_path)
    for name in ("3492-ulatek", "9-other", STAGE_THREE):
        store.put(arena_key(name), b"webp")
    if index is not None:
        store.put(ARENAS_INDEX_KEY, index)
    arenas = load_arenas(tmp_path / "arenas")
    return TestClient(build_app(data_dir=tmp_path, boss_art=REGISTRY, art_files=FILES, arenas=arenas))


def _index(*names: str) -> bytes:
    return json.dumps(dict.fromkeys(names, WEBP_HASH[:16])).encode()


def test_uploaded_arenas_are_listed_and_served(tmp_path):
    client = _arena_client(tmp_path, _index(STAGE_THREE))
    (arena,) = client.get("/v1/art/floors").json()["arenas"]
    assert arena == {
        "encounter_id": 3492,
        "uimap_id": 2610,
        "phases": ["p3"],
        "bounds": {"min_x": 1395.0, "min_y": -160.0, "max_x": 1715.0, "max_y": 160.0},
        "url": f"/v1/art/arenas/{STAGE_THREE}.webp?v={WEBP_HASH[:16]}",
    }
    response = client.get(arena["url"])
    assert response.content == b"webp" and response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(
    "index",
    [None, b"not json", b"[]", _index("3492-ulatek", "9-other"), json.dumps({STAGE_THREE: "ab12cd34"}).encode()],
)
def test_an_arena_is_only_drawn_with_the_image_its_file_names(tmp_path, index):
    client = _arena_client(tmp_path, index)
    assert client.get("/v1/art/floors").json()["arenas"] == []
    assert client.get(f"/v1/art/arenas/{STAGE_THREE}.webp").status_code == 404


@pytest.mark.parametrize("filename", ["3492-ulatek.webp", "9-other.webp", f"{STAGE_THREE}.png", "index.json"])
def test_no_other_blob_is_served(tmp_path, filename):
    client = _arena_client(tmp_path, _index("3492-ulatek", "9-other", STAGE_THREE))
    response = client.get(f"/v1/art/arenas/{filename}")
    assert response.status_code == 404 and response.json()["code"] == "art_not_found"
