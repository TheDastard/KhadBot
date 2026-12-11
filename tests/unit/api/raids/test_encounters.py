"""
tests/unit/api/raids/test_encounters.py

``GET /v1/encounters`` over a test encounter root: every zone by ID, its encounters by name with the difficulties
their files cover, an hour's cache with an ETag that changes when a file does, and the committed files listed whole.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api.raids.encounters import ENCOUNTER_LIST_MAX_AGE_S, encounter_list
from khadbot.api.schemas import EncounterList
from khadbot.encounter.config_files import load_all_encounters
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.encounter.store import ParquetEventStore


def _write(root: Path, zone: tuple[int, str, str], encounter: tuple[int, str, str], difficulties: str) -> Path:
    """One minimal encounter file at its canonical path: a single pull phase on ``difficulties``."""
    zone_id, zone_name, zone_slug = zone
    enc_id, enc_name, enc_slug = encounter
    path = root / f"{zone_id}-{zone_slug}" / f"{enc_id}-{enc_slug}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"encounter_id: {enc_id}\n"
        f'name: "{enc_name}"\n'
        f"zone: {{id: {zone_id}, name: {zone_name}}}\n"
        "file_version: 1\n"
        "phases:\n"
        f"  - {{id: p1, name: One, difficulties: [{difficulties}], start: {{trigger: pull}}}}\n",
        encoding="utf-8",
    )
    return path


LATER = (12, "Later Raid", "later_raid")
EARLIER = (7, "Earlier Raid", "earlier_raid")


@pytest.fixture
def root(tmp_path) -> Path:
    root = tmp_path / "encounters"
    _write(root, LATER, (30, "Zed", "zed"), "heroic")
    _write(root, EARLIER, (20, "Mid'ra", "midra"), "mythic, normal")
    _write(root, EARLIER, (21, "alpha Boss", "alpha_boss"), "heroic")
    return root


@pytest.fixture
def client(tmp_path, root) -> TestClient:
    data = EncounterData(ParquetEventStore(tmp_path / "events"), enc_root=root)
    return TestClient(build_app(data, SqliteFindingsStore(tmp_path / "khadbot.sqlite"), data_dir=tmp_path))


def test_zones_by_id_and_encounters_by_name_with_their_difficulties(client):
    response = client.get("/v1/encounters")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "zones": [
            {
                "id": 7,
                "name": "Earlier Raid",
                "encounters": [
                    {"encounter_id": 21, "name": "alpha Boss", "difficulties": ["heroic"]},
                    {"encounter_id": 20, "name": "Mid'ra", "difficulties": ["normal", "mythic"]},
                ],
            },
            {
                "id": 12,
                "name": "Later Raid",
                "encounters": [{"encounter_id": 30, "name": "Zed", "difficulties": ["heroic"]}],
            },
        ]
    }
    EncounterList.model_validate(response.json())


def test_cached_for_an_hour_and_revalidated_with_its_etag(client):
    first = client.get("/v1/encounters")
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == f"public, max-age={ENCOUNTER_LIST_MAX_AGE_S}"
    again = client.get("/v1/encounters", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["etag"] == etag and again.content == b""


def test_a_new_file_changes_the_list_and_its_etag(client, root):
    before = client.get("/v1/encounters")
    _write(root, LATER, (31, "Yon", "yon"), "lfr")
    after = client.get("/v1/encounters", headers={"If-None-Match": before.headers["etag"]})
    assert after.status_code == 200
    assert after.headers["etag"] != before.headers["etag"]
    later = after.json()["zones"][1]["encounters"]
    assert [(e["encounter_id"], e["difficulties"]) for e in later] == [(31, ["lfr"]), (30, ["heroic"])]


def test_an_empty_root_lists_no_zones(tmp_path):
    data = EncounterData(ParquetEventStore(tmp_path / "events"), enc_root=tmp_path / "none")
    client = TestClient(build_app(data, SqliteFindingsStore(tmp_path / "khadbot.sqlite"), data_dir=tmp_path))
    assert client.get("/v1/encounters").json() == {"zones": []}


def test_the_committed_files_are_listed_whole():
    encounters = load_all_encounters()
    listing = encounter_list(encounters)
    listed = {e.encounter_id: (z.id, e.difficulties) for z in listing.zones for e in z.encounters}
    assert listed == {i: (enc.zone.id, enc.difficulties()) for i, enc in encounters.items()}
    assert [z.id for z in listing.zones] == sorted(z.id for z in listing.zones)
