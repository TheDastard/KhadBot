"""
tests/unit/encounter/config_files/conftest.py

The synthetic encounter file and defensive cooldown file, parsed afresh for a test to change.
"""

from __future__ import annotations

import pytest
import yaml
from helpers.encounter.synth import SYNTH_DEFENSIVE_COOLDOWNS_FILE, SYNTH_ENCOUNTER_FILE


@pytest.fixture
def enc_data() -> dict:
    return yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def reg_data() -> dict:
    return yaml.safe_load(SYNTH_DEFENSIVE_COOLDOWNS_FILE.read_text(encoding="utf-8"))
