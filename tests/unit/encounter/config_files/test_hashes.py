"""
tests/unit/encounter/config_files/test_hashes.py

An encounter file's content hash.
"""

from __future__ import annotations

from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE

from khadbot.encounter.config_files import EncounterFile, encfile_hash, load_encounter_file, parse_encounter


class TestEncounterFile:
    def test_view_hash_ignores_other_difficulties(self, enc_data):
        enc_data["phases"] = [{**p, "difficulties": ["heroic", "mythic"]} for p in enc_data["phases"]]
        before = parse_encounter(enc_data)
        extra = {**enc_data["mechanics"][0], "id": "new", "ability_ids": [7], "difficulties": ["heroic"]}
        enc_data["mechanics"].append(extra)
        after = parse_encounter(enc_data)
        assert encfile_hash(after.for_difficulty(5)) == encfile_hash(before.for_difficulty(5))
        assert encfile_hash(after.for_difficulty(4)) != encfile_hash(before.for_difficulty(4))

    def test_hash(self, enc_data):
        a = parse_encounter(enc_data)
        assert encfile_hash(a) == encfile_hash(load_encounter_file(SYNTH_ENCOUNTER_FILE))
        enc_data["mechanics"][0]["cluster_window_ms"] = 1500
        assert encfile_hash(parse_encounter(enc_data)) != encfile_hash(a)
        assert encfile_hash(None) == "none"

    def test_hash_is_computed_once_per_model_object(self, enc_data, monkeypatch):
        a = parse_encounter(enc_data)
        first = encfile_hash(a)
        dumps = []
        real = EncounterFile.model_dump

        def counting(self, *args, **kwargs):
            dumps.append(1)
            return real(self, *args, **kwargs)

        monkeypatch.setattr(EncounterFile, "model_dump", counting)
        assert encfile_hash(a) == first and dumps == []
        # An equal object parsed again hashes the same; a changed one differs.
        assert encfile_hash(parse_encounter(enc_data)) == first and dumps == [1]
        enc_data["mechanics"][0]["cluster_window_ms"] = 1500
        assert encfile_hash(parse_encounter(enc_data)) != first
