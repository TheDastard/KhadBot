"""
tests/unit/test_wiring_dev_encounters.py

``KHADBOT_DEV_ENCOUNTERS``: the development encounter root serves the synthetic boss's file to the dev loop, never
reaches a real deployment, never stands in for a real boss, and stays out of the encounter list and the fetch filters.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE, SYNTH_ENCOUNTER_ID, SYNTH_ENCOUNTER_ROOT

from khadbot import wiring
from khadbot.api import create_app
from khadbot.encounter.config_files import DEFAULT_ENCOUNTER_ROOT, load_all_encounters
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
    assert SYNTH_ENCOUNTER_ID not in default_filter_kwargs()["enemy_cast_ids"]
