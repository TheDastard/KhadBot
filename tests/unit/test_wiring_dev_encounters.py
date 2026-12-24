"""
tests/unit/test_wiring_dev_encounters.py

``KHADBOT_DEV_ENCOUNTERS``: the development encounter root serves the synthetic boss's file and cooldowns to the dev
loop, never reaches a real deployment, never stands in for a real boss, and stays out of the encounter list and the fetch filters.
"""

from __future__ import annotations

import shutil
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE, SYNTH_ENCOUNTER_ID, SYNTH_ENCOUNTER_ROOT, synth_registries

from khadbot import wiring
from khadbot.api import create_app
from khadbot.encounter.config_files import (
    DEFAULT_DEFENSIVE_COOLDOWNS_PATH,
    DEFAULT_ENCOUNTER_ROOT,
    load_all_encounters,
    load_cooldown_builds,
    load_cooldowns,
)
from khadbot.encounter.evidence import EncounterData
from khadbot.errors import ConfigurationError
from khadbot.jobs.run import default_filter_kwargs

REAL_ID = 3492  # Ula'tek, in config/encounters


@pytest.fixture
def switched_on(monkeypatch, tmp_path):
    monkeypatch.delenv("KHADBOT_MODE", raising=False)
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KHADBOT_DEV_ENCOUNTERS", str(SYNTH_ENCOUNTER_ROOT))
    return monkeypatch


@pytest.fixture
def hosted(switched_on):
    switched_on.setenv("KHADBOT_MODE", "hosted")
    switched_on.setenv("DATABASE_URL", "postgresql://fake:fake@localhost/fake")
    return switched_on


def test_a_real_deployment_refuses_it_at_start_up_and_whenever_data_is_opened(hosted):
    hosted.setenv("KHADBOT_WCL_REDIRECT_URI", "https://api.example.test/v1/auth/callback")
    with pytest.raises(ConfigurationError, match="development switch"):
        wiring.check_dev_encounters()
    with pytest.raises(ConfigurationError, match="development switch"):
        wiring.encounter_data()


def test_plain_http_localhost_may_use_it(hosted, caplog):
    hosted.setenv("KHADBOT_WCL_REDIRECT_URI", "http://localhost:8000/v1/auth/callback")
    with caplog.at_level("WARNING"):
        wiring.check_dev_encounters()
    assert "Synthetic Boss" in caplog.text


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("KHADBOT_DEV_ENCOUNTERS", raising=False)
    assert wiring.dev_encounters() is None
    wiring.check_dev_encounters()


def test_only_the_encounters_it_has_come_from_it(switched_on):
    data = wiring.encounter_data()
    assert data.encounter_root_for(SYNTH_ENCOUNTER_ID) == SYNTH_ENCOUNTER_ROOT
    assert data.encounter_root_for(REAL_ID) is None  # config/encounters
    assert EncounterData(data.store).encounter_root_for(SYNTH_ENCOUNTER_ID) is None


def test_a_file_for_a_real_boss_is_refused(switched_on, tmp_path):
    real = next(DEFAULT_ENCOUNTER_ROOT.glob(f"*/{REAL_ID}-*.yaml"))
    copy = tmp_path / "root" / real.relative_to(DEFAULT_ENCOUNTER_ROOT)
    copy.parent.mkdir(parents=True)
    copy.write_bytes(real.read_bytes())
    switched_on.setenv("KHADBOT_DEV_ENCOUNTERS", str(tmp_path / "root"))
    with pytest.raises(ConfigurationError, match=str(REAL_ID)):
        wiring.check_dev_encounters()


CATEGORIES = ("defensive", "offensive", "utility")
CONFIG = tuple(load_cooldowns(c) for c in CATEGORIES)
SYNTH_IDS = {i for r in list(synth_registries().values())[:3] for i in r.all_ids()}


def test_the_synthetic_boss_is_judged_by_its_own_cooldowns(switched_on):
    data = wiring.encounter_data()
    own = synth_registries()
    assert data.cooldown_registries(SYNTH_ENCOUNTER_ID) == (own["defensive"], own["offensive"], own["utility"])
    assert data.cooldown_builds(SYNTH_ENCOUNTER_ID) == own["cooldown_builds"]
    # So the night seeding stores (scripts/data/seed_stack.py) is current to the API.
    seeded = EncounterData(data.store, enc_root=SYNTH_ENCOUNTER_ROOT, **own)
    assert data.night_key(SYNTH_ENCOUNTER_ID, 5) == seeded.night_key(SYNTH_ENCOUNTER_ID, 5)


def test_no_real_boss_can_be_judged_by_a_synthetic_cooldown(switched_on):
    """Every authored encounter, one nobody has a file for, and a caller that names none."""
    data = wiring.encounter_data()
    plain = EncounterData(data.store)
    for encounter_id in [*load_all_encounters(), 1, None]:
        assert data.cooldown_registries(encounter_id) == CONFIG, encounter_id
        assert data.cooldown_builds(encounter_id) is load_cooldown_builds()
    for encounter_id in load_all_encounters():
        assert data.night_key(encounter_id, 5) == plain.night_key(encounter_id, 5)
    assert not SYNTH_IDS & {i for r in CONFIG for i in r.all_ids()}
    filters = default_filter_kwargs()
    assert not SYNTH_IDS & {*filters["defensive_spell_ids"], *filters["offensive_spell_ids"]}


def test_a_stored_pull_of_a_real_boss_keeps_its_records(switched_on, synth_ingested):
    """The same stored pull, once as a real boss's: what its records are built from is the same with the switch on."""
    stored = synth_ingested.stored_pull("SYNTH01:1")
    real = replace(stored, pull=stored.pull.model_copy(update={"encounter_id": REAL_ID}))
    on = EncounterData(synth_ingested, dev_enc_root=SYNTH_ENCOUNTER_ROOT)
    off = EncounterData(synth_ingested)
    assert on._inputs(real).inputs == off._inputs(real).inputs
    assert on._inputs(stored).inputs != off._inputs(stored).inputs


def test_a_synthetic_pull_has_cooldowns_and_covered_windows(synth_ingested):
    r = EncounterData(synth_ingested, dev_enc_root=SYNTH_ENCOUNTER_ROOT).records("SYNTH01:1")
    assert [w.covered for w in r.windows] == [True, False]
    assert {c.spell_id for c in r.cooldowns} <= SYNTH_IDS


def test_a_cooldown_config_has_is_refused(switched_on, tmp_path):
    root = tmp_path / "dev" / "encounters"
    shutil.copytree(SYNTH_ENCOUNTER_ROOT.parent / "registries", root.parent / "registries")
    shutil.copytree(SYNTH_ENCOUNTER_ROOT, root)
    switched_on.setenv("KHADBOT_DEV_ENCOUNTERS", str(root))
    wiring.check_dev_encounters()
    file = root.parent / "registries" / "defensive_cooldowns.yaml"
    taken = load_cooldowns("defensive", DEFAULT_DEFENSIVE_COOLDOWNS_PATH).cooldowns[0].spell_id
    file.write_text(file.read_text(encoding="utf-8").replace("[900311]", f"[{taken}]"), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=str(taken)):
        wiring.check_dev_encounters()


def test_a_missing_directory_is_refused(switched_on, tmp_path):
    switched_on.setenv("KHADBOT_DEV_ENCOUNTERS", str(tmp_path / "missing"))
    with pytest.raises(ConfigurationError, match="not a directory"):
        wiring.check_dev_encounters()


def test_config_never_holds_the_synthetic_boss():
    assert SYNTH_ENCOUNTER_ID not in load_all_encounters()
    assert DEFAULT_ENCOUNTER_ROOT not in SYNTH_ENCOUNTER_FILE.parents


def test_the_names_route_serves_it_but_the_list_and_the_fetch_filters_do_not(switched_on, tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    names = client.get(f"/v1/encounters/{SYNTH_ENCOUNTER_ID}/names", params={"difficulty": 5}).json()
    assert names["mechanics"]["swirl"] == "Synth Swirl"
    assert "Synthetic" not in client.get("/v1/encounters").text
    assert client.get("/v1/cooldowns").json()["cooldowns"]["900301"]["name"] == "Synth Link Totem"
    assert SYNTH_ENCOUNTER_ID not in default_filter_kwargs()["enemy_cast_ids"]
