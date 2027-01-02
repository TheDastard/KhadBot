"""
tests/unit/encounter/config_files/test_checks.py

The filters ingest takes from the cooldown and encounter files.
"""

from __future__ import annotations

import pytest
from helpers.encounter.synth import (
    SYNTH_DEFENSIVE_COOLDOWNS_FILE,
    SYNTH_ENCOUNTER_FILE,
    SYNTH_ENCOUNTER_ID,
    SYNTH_OFFENSIVE_COOLDOWNS_FILE,
    SYNTH_UTILITY_COOLDOWNS_FILE,
    _cooldown_file,
)

from khadbot.encounter.config_files import fetch_filter_inputs, load_cooldowns, load_encounter_file, parse_cooldowns
from khadbot.errors import ConfigurationError


class TestEncounterFile:
    def test_fetch_filter_inputs(self):
        enc = load_encounter_file(SYNTH_ENCOUNTER_FILE)
        inputs = fetch_filter_inputs(
            load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE),
            load_cooldowns("offensive", SYNTH_OFFENSIVE_COOLDOWNS_FILE),
            {enc.encounter_id: enc},
        )
        assert inputs == {
            "defensive_spell_ids": [900301, 900311, 900302],
            "offensive_spell_ids": [902001, 902011, 902002],
            "enemy_cast_ids": {SYNTH_ENCOUNTER_ID: [900101, 900201, 900401, 900501, 900601]},
        }
        assert fetch_filter_inputs(None, None, {}) == {
            "defensive_spell_ids": None,
            "offensive_spell_ids": None,
            "enemy_cast_ids": {},
        }

    def test_fetch_filter_inputs_give_utility_no_filter(self):
        """Utility casts come from the unfiltered Casts request; the file is only checked against the others."""
        defensive = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        offensive = load_cooldowns("offensive", SYNTH_OFFENSIVE_COOLDOWNS_FILE)
        utility = load_cooldowns("utility", SYNTH_UTILITY_COOLDOWNS_FILE)
        assert fetch_filter_inputs(defensive, offensive, {}, utility=utility) == fetch_filter_inputs(
            defensive, offensive, {}
        )
        clash = parse_cooldowns(_cooldown_file("utility", spell_id=902011, role="stun"), "utility")
        with pytest.raises(ConfigurationError, match="902011 is in both the offensive and the utility"):
            fetch_filter_inputs(defensive, offensive, {}, utility=clash)

    def test_fetch_filter_inputs_reject_a_shared_id(self):
        defensive = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        offensive = parse_cooldowns(
            {
                "category": "offensive",
                "cooldowns": [{"spell_id": 900311, "name": "X", "class": "Mage", "target": "raid"}],
            },
            "offensive",
        )
        with pytest.raises(ConfigurationError, match="900311 is in both"):
            fetch_filter_inputs(defensive, offensive, {})
