"""
tests/unit/conftest.py

Shared fixtures for the encounter and CLI command unit tests: the synthetic SYNTH01 raw cache copied into tmp_path,
plus the filter inputs its pages were recorded with. Every unit test gets the root logger back as it found it, since
``main()`` installs a handler on it, and no test loads the developer's ``.env`` through ``main()``.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

import pytest
from helpers.encounter.synth import (
    FIXTURES,
    SYNTH_DEFENSIVE_COOLDOWN_IDS,
    SYNTH_ENEMY_CAST_IDS,
    SYNTH_OFFENSIVE_COOLDOWN_IDS,
)

from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import ParquetEventStore


@pytest.fixture(autouse=True)
def restore_root_logger():
    """Put the root logger's handlers and level back after the test (``main()`` and ``configure_logging`` set them)."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """``main()`` finds no ``.env``, so the developer's settings never reach a test (the ``.env`` tests point it at one)."""
    monkeypatch.setattr("dotenv.find_dotenv", lambda *args, **kwargs: "")


@pytest.fixture
def synth_cache(tmp_path) -> RawPageCache:
    shutil.copytree(FIXTURES / "wcl" / "SYNTH01", tmp_path / "raw" / "SYNTH01")
    return RawPageCache(tmp_path / "raw")


@pytest.fixture
def synth_store(tmp_path) -> ParquetEventStore:
    return ParquetEventStore(tmp_path / "events")


@pytest.fixture
def synth_ingest_kwargs(synth_cache, synth_store) -> dict:
    return {
        "cache": synth_cache,
        "store": synth_store,
        "offline": True,
        "defensive_spell_ids": SYNTH_DEFENSIVE_COOLDOWN_IDS,
        "offensive_spell_ids": SYNTH_OFFENSIVE_COOLDOWN_IDS,
        "enemy_cast_ids": SYNTH_ENEMY_CAST_IDS,
    }


@pytest.fixture(scope="session")
def synth_events(tmp_path_factory) -> Path:
    """
    SYNTH01 ingested offline, once per run for all xdist workers (tests/helpers/shared.py): a directory holding
    ``events/``. Read-only: ``synth_ingested`` gives each test its own copy.
    """
    from helpers.shared import shared_build

    return shared_build(tmp_path_factory, "synth_events", _ingest_synth)


def _ingest_synth(root: Path) -> None:
    from khadbot.encounter.ingest import ingest_report

    result = asyncio.run(
        ingest_report(
            "SYNTH01",
            cache=RawPageCache(FIXTURES / "wcl"),
            store=ParquetEventStore(root / "events"),
            offline=True,
            defensive_spell_ids=SYNTH_DEFENSIVE_COOLDOWN_IDS,
            offensive_spell_ids=SYNTH_OFFENSIVE_COOLDOWN_IDS,
            enemy_cast_ids=SYNTH_ENEMY_CAST_IDS,
        )
    )
    assert not result.failed


@pytest.fixture
def synth_ingested(synth_events, synth_store, tmp_path) -> ParquetEventStore:
    """SYNTH01 ingested offline into ``synth_store``, over whatever the test already stored there."""
    shutil.copytree(synth_events / "events", tmp_path / "events", dirs_exist_ok=True)
    return synth_store


@pytest.fixture
def synth_enc():
    from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE

    from khadbot.encounter.config_files import load_encounter_file

    return load_encounter_file(SYNTH_ENCOUNTER_FILE)


@pytest.fixture
def synth_defensive():
    from helpers.encounter.synth import SYNTH_DEFENSIVE_COOLDOWNS_FILE

    from khadbot.encounter.config_files import load_cooldowns

    return load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)


@pytest.fixture
def synth_offensive():
    from helpers.encounter.synth import SYNTH_OFFENSIVE_COOLDOWNS_FILE

    from khadbot.encounter.config_files import load_cooldowns

    return load_cooldowns("offensive", SYNTH_OFFENSIVE_COOLDOWNS_FILE)


@pytest.fixture
def synth_utility():
    from helpers.encounter.synth import SYNTH_UTILITY_COOLDOWNS_FILE

    from khadbot.encounter.config_files import load_cooldowns

    return load_cooldowns("utility", SYNTH_UTILITY_COOLDOWNS_FILE)


@pytest.fixture
def synth_cooldown_builds(synth_defensive, synth_offensive, synth_utility):
    from helpers.encounter.synth import SYNTH_COOLDOWN_BUILDS_FILE

    from khadbot.encounter.config_files import load_cooldown_builds

    return load_cooldown_builds(SYNTH_COOLDOWN_BUILDS_FILE, [synth_defensive, synth_offensive, synth_utility])


@pytest.fixture
def synth_enc_root(tmp_path):
    """Encounter-file root holding only the synthetic encounter file, at its canonical path."""
    from helpers.encounter.synth import install_synth_encounter

    root = tmp_path / "synth_encounters"
    install_synth_encounter(root)
    return root


@pytest.fixture
def synth_data(synth_ingested, synth_enc_root, synth_defensive, synth_offensive, synth_utility, synth_cooldown_builds):
    """EncounterData over ingested SYNTH01 with the synthetic encounter file, cooldown registries and builds file."""
    from khadbot.encounter.evidence import EncounterData

    return EncounterData(
        synth_ingested,
        enc_root=synth_enc_root,
        defensive=synth_defensive,
        offensive=synth_offensive,
        utility=synth_utility,
        cooldown_builds=synth_cooldown_builds,
    )
