"""
tests/unit/api/raids/test_encounters.py

``GET /v1/encounters`` over a test encounter root: seasons in the registry's order with their raids and bosses in its
order, files no raid lists after their season's raids, zones no season claims last, the difficulties each file covers,
an hour's cache with an ETag that changes when a file or the registry does, and the committed files listed whole.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app

from khadbot.api.raids.encounters import ENCOUNTER_LIST_MAX_AGE_S, encounter_list
from khadbot.api.schemas import EncounterList
from khadbot.encounter.config_files import load_all_encounters, load_seasons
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


SEASON_ZONE = (12, "Season Raid", "season_raid")
LOOSE_ZONE = (7, "Loose Raid", "loose_raid")

SEASONS = """\
seasons:
  - expansion: Testland
    name: Season 9
    zone_id: 12
    raids:
      - {name: The Lair, kind: lair, encounters: [31]}
      - {name: The Main Raid, encounters: [33, 32, 99]}
"""


@pytest.fixture
def root(tmp_path) -> Path:
    root = tmp_path / "encounters"
    _write(root, SEASON_ZONE, (32, "Alpha", "alpha"), "heroic")
    _write(root, SEASON_ZONE, (33, "Zed", "zed"), "heroic, mythic")
    _write(root, SEASON_ZONE, (31, "Lurker", "lurker"), "normal")
    _write(root, SEASON_ZONE, (34, "Unlisted", "unlisted"), "heroic")
    _write(root, LOOSE_ZONE, (21, "alpha Boss", "alpha_boss"), "heroic")
    _write(root, LOOSE_ZONE, (20, "Mid'ra", "midra"), "mythic, normal")
    (root / "seasons.yaml").write_text(SEASONS, encoding="utf-8")
    return root


@pytest.fixture
def client(tmp_path, root) -> TestClient:
    data = EncounterData(ParquetEventStore(tmp_path / "events"), enc_root=root)
    return TestClient(build_app(data, SqliteFindingsStore(tmp_path / "khadbot.sqlite"), data_dir=tmp_path))


def test_seasons_then_unclaimed_zones_each_with_raids_in_order(client):
    response = client.get("/v1/encounters")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "seasons": [
            {
                "expansion": "Testland",
                "name": "Season 9",
                "zone_id": 12,
                "zone_name": "Season Raid",
                "raids": [
                    {
                        "name": "The Lair",
                        "kind": "lair",
                        "encounters": [{"encounter_id": 31, "name": "Lurker", "difficulties": ["normal"]}],
                    },
                    {
                        "name": "The Main Raid",
                        "kind": "raid",
                        "encounters": [
                            {"encounter_id": 33, "name": "Zed", "difficulties": ["heroic", "mythic"]},
                            {"encounter_id": 32, "name": "Alpha", "difficulties": ["heroic"]},
                        ],
                    },
                    {
                        "name": "Season Raid",
                        "kind": "raid",
                        "encounters": [{"encounter_id": 34, "name": "Unlisted", "difficulties": ["heroic"]}],
                    },
                ],
            },
            {
                "expansion": None,
                "name": "Loose Raid",
                "zone_id": 7,
                "zone_name": "Loose Raid",
                "raids": [
                    {
                        "name": "Loose Raid",
                        "kind": "raid",
                        "encounters": [
                            {"encounter_id": 21, "name": "alpha Boss", "difficulties": ["heroic"]},
                            {"encounter_id": 20, "name": "Mid'ra", "difficulties": ["normal", "mythic"]},
                        ],
                    }
                ],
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
    _write(root, LOOSE_ZONE, (19, "Aardvark", "aardvark"), "lfr")
    after = client.get("/v1/encounters", headers={"If-None-Match": before.headers["etag"]})
    assert after.status_code == 200
    assert after.headers["etag"] != before.headers["etag"]
    loose = after.json()["seasons"][1]["raids"][0]["encounters"]
    assert [(e["encounter_id"], e["difficulties"]) for e in loose][0] == (19, ["lfr"])


def test_an_edited_registry_changes_the_list(client, root):
    before = client.get("/v1/encounters")
    (root / "seasons.yaml").write_text(SEASONS.replace("[33, 32, 99]", "[32, 33, 34]"), encoding="utf-8")
    after = client.get("/v1/encounters", headers={"If-None-Match": before.headers["etag"]})
    assert after.status_code == 200
    raids = after.json()["seasons"][0]["raids"]
    assert [r["name"] for r in raids] == ["The Lair", "The Main Raid"]
    assert [e["encounter_id"] for e in raids[1]["encounters"]] == [32, 33, 34]


def test_without_a_registry_every_zone_is_its_own_season(tmp_path, root):
    (root / "seasons.yaml").unlink()
    listing = encounter_list(load_all_encounters(root), load_seasons(root))
    assert [(s.name, [r.name for r in s.raids]) for s in listing.seasons] == [
        ("Loose Raid", ["Loose Raid"]),
        ("Season Raid", ["Season Raid"]),
    ]


def test_an_empty_root_lists_no_seasons(tmp_path):
    data = EncounterData(ParquetEventStore(tmp_path / "events"), enc_root=tmp_path / "none")
    client = TestClient(build_app(data, SqliteFindingsStore(tmp_path / "khadbot.sqlite"), data_dir=tmp_path))
    assert client.get("/v1/encounters").json() == {"seasons": []}


def test_the_committed_files_are_listed_whole_and_each_in_a_season_raid():
    encounters = load_all_encounters()
    seasons = load_seasons()
    listing = encounter_list(encounters, seasons)
    listed = {
        e.encounter_id: (s.zone_id, e.difficulties) for s in listing.seasons for r in s.raids for e in r.encounters
    }
    assert listed == {i: (enc.zone.id, enc.difficulties()) for i, enc in encounters.items()}
    in_registry = {e for s in seasons.seasons for r in s.raids for e in r.encounters}
    assert set(encounters) <= in_registry, "add these bosses to config/encounters/seasons.yaml"
    by_zone = {s.zone_id: s for s in seasons.seasons}
    for enc in encounters.values():
        season = by_zone.get(enc.zone.id)
        assert season and any(enc.encounter_id in r.encounters for r in season.raids), enc.name
