"""
tests/unit/encounter/config_files/test_rules.py

Phase triggers, failure rules and blame in an encounter file: what parses, and what stays out of the hash.
"""

from __future__ import annotations

import pytest

from khadbot.encounter.config_files import encfile_hash, parse_encounter
from khadbot.errors import ConfigurationError


class TestRules:
    def test_blame_reach_is_optional_on_both_blame_kinds(self, enc_data):
        enc_data["mechanics"][0]["failure"] = {"rule": "per_cluster", "blame": {"by": "cast_target", "ability_id": 1}}
        assert parse_encounter(enc_data).mechanics[0].failure.blame.reach_yd is None
        for blame in ({"by": "cast_target", "ability_id": 1}, {"by": "aggro_holder", "npc_game_id": 1}):
            enc_data["mechanics"][0]["failure"] = {"rule": "per_cluster", "blame": {**blame, "reach_yd": 17.5}}
            assert parse_encounter(enc_data).mechanics[0].failure.blame.reach_yd == 17.5

    @pytest.mark.parametrize(
        "failure",
        [
            {"rule": "any_hit", "range": {"npc_game_id": 1, "within_yd": 35}},
            {"rule": "hits_per_cluster_gt", "value": 0, "range": {"npc_game_id": 1, "beyond_yd": 10}},
            {"rule": "hit_without_aura", "aura_ids": [5], "range": {"aura_ids": [5], "within_yd": 3}},
            {"rule": "hits_on_non_tank", "ms": 1, "range": {"npc_game_id": 1, "beyond_yd": 0, "npc_max_age_ms": 5_000}},
            {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [5, 6], "max_yd": 8}},
        ],
    )
    def test_position_options_parse(self, enc_data, failure):
        enc_data["mechanics"][0]["failure"] = failure
        parsed = parse_encounter(enc_data).mechanics[0].failure
        assert parsed.model_dump(exclude_defaults=True) == failure

    @pytest.mark.parametrize(
        ("failure", "match"),
        [
            ({"rule": "any_hit", "range": {"within_yd": 5}}, "exactly one of 'npc_game_id' and 'aura_ids'"),
            (
                {"rule": "any_hit", "range": {"npc_game_id": 1, "aura_ids": [5], "within_yd": 5}},
                "exactly one of 'npc_game_id' and 'aura_ids'",
            ),
            ({"rule": "any_hit", "range": {"npc_game_id": 1}}, "exactly one of 'within_yd' and 'beyond_yd'"),
            (
                {"rule": "any_hit", "range": {"npc_game_id": 1, "within_yd": 5, "beyond_yd": 9}},
                "exactly one of 'within_yd' and 'beyond_yd'",
            ),
            ({"rule": "any_hit", "range": {"npc_game_id": 1, "within_yd": 0}}, "within_yd"),
            ({"rule": "any_hit", "range": {"npc_game_id": 1, "beyond_yd": -1}}, "beyond_yd"),
            (
                {"rule": "any_hit", "range": {"aura_ids": [5], "within_yd": 3, "npc_max_age_ms": 1_000}},
                "'npc_max_age_ms' only with 'npc_game_id'",
            ),
            ({"rule": "any_hit", "range": {"npc_game_id": 1, "within_yd": 3, "radius": 2}}, "radius"),
            (
                {"rule": "soak_count_lt", "value": 3, "range": {"npc_game_id": 1, "within_yd": 3}},
                "'range' is allowed only on rules that charge the player hit, not 'soak_count_lt'",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "nobody"}, "range": {"npc_game_id": 1, "within_yd": 3}},
                "not 'per_cluster'",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "max_yd": 5}},
                "blame 'nearest_carrier' requires 'aura_ids'",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [5]}},
                "blame 'nearest_carrier' requires 'max_yd'",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [5], "max_yd": 5, "ms": 9}},
                r"blame 'nearest_carrier' takes only 'aura_ids' and 'max_yd' \(got ms\)",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [], "max_yd": 5}},
                "aura_ids",
            ),
            (
                {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 1, "max_yd": 5}},
                "'aura_ids' and 'max_yd' are allowed on blame 'nearest_carrier' only",
            ),
        ],
    )
    def test_position_option_validation(self, enc_data, failure, match):
        enc_data["mechanics"][0]["failure"] = failure
        with pytest.raises(ConfigurationError, match=match):
            parse_encounter(enc_data)

    def test_unset_position_options_stay_out_of_the_hash(self, enc_data):
        enc_data["mechanics"][0]["failure"] = {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 1}}
        before = parse_encounter(enc_data)
        dumped = before.mechanics[0].failure.model_dump()
        assert "range" not in dumped
        assert "aura_ids" not in dumped["blame"]
        assert "max_yd" not in dumped["blame"]
        enc_data["mechanics"][0]["failure"]["range"] = None
        enc_data["mechanics"][0]["failure"]["blame"] |= {"aura_ids": None, "max_yd": None}
        assert encfile_hash(parse_encounter(enc_data)) == encfile_hash(before)

    def test_new_rule_kinds_parse(self, enc_data):
        rules = [
            {"rule": "hit_without_aura", "aura_ids": [1, 2]},
            {"rule": "hits_on_non_target", "ms": 6_000},
            {"rule": "per_cluster", "blame": {"by": "nobody"}},
            {"rule": "enemy_aura_applied"},
            {"rule": "enemy_aura_applied", "ms": 8_000},
        ]
        for rule in rules:
            enc_data["mechanics"][0]["failure"] = rule
            failure = parse_encounter(enc_data).mechanics[0].failure
            assert failure.model_dump(exclude_defaults=True, exclude_none=True) == rule

    def test_mythic_rule_options_parse(self, enc_data):
        rules = [
            {"rule": "cast_completed"},
            {"rule": "debuff_duration_lt", "ms": 4_000},
            {"rule": "aura_applied_within", "ms": 1_000},
            {"rule": "hit_without_aura", "aura_ids": [1], "grace_ms": 100},
            {"rule": "hit_while_aura", "aura_ids": [1], "min_age_ms": 1, "grace_ms": 0},
            {"rule": "per_cluster", "blame": {"by": "nobody"}, "phases": ["p1"]},
        ]
        for rule in rules:
            enc_data["mechanics"][0]["failure"] = rule
            failure = parse_encounter(enc_data).mechanics[0].failure
            assert failure.model_dump(exclude_defaults=True, exclude_none=True) == rule

    def test_unset_rule_options_and_cluster_per_source_stay_out_of_the_hash(self, enc_data):
        before = parse_encounter(enc_data)
        dumped = before.model_dump()
        assert {"grace_ms", "min_age_ms", "phases"}.isdisjoint(dumped["mechanics"][0]["failure"])
        assert "cluster_per_source" not in dumped["mechanics"][0]
        enc_data["mechanics"][0]["cluster_per_source"] = False
        assert encfile_hash(parse_encounter(enc_data)) == encfile_hash(before)
        enc_data["mechanics"][0]["cluster_per_source"] = True
        per_source = parse_encounter(enc_data)
        assert per_source.mechanics[0].cluster_per_source
        assert encfile_hash(per_source) != encfile_hash(before)
        del enc_data["mechanics"][0]["cluster_per_source"]
        enc_data["mechanics"][0]["failure"] = {**enc_data["mechanics"][0]["failure"], "phases": ["p1"]}
        assert encfile_hash(parse_encounter(enc_data)) != encfile_hash(before)

    def test_a_phase_after_the_repeating_block_parses(self, enc_data):
        enc_data["phases"][1].update(
            repeat=True, start={"trigger": "npc_aura_applied", "ability_id": 1, "npc_game_id": 2}
        )
        enc_data["phases"].append(
            {**enc_data["phases"][1], "id": "p3", "repeat": False, "start": {"trigger": "wcl_phase", "phase": 3}}
        )
        enc = parse_encounter(enc_data)
        assert [p.repeat for p in enc.phases] == [False, True, False]
        assert enc.phases[1].start.npc_game_id == 2

    def test_unset_npc_game_id_stays_out_of_the_dump(self, enc_data):
        assert "npc_game_id" not in parse_encounter(enc_data).phases[1].start.model_dump()

    def test_repeating_phases_parse_and_unset_repeat_stays_out_of_the_hash(self, enc_data):
        before = parse_encounter(enc_data)
        assert "repeat" not in before.phases[1].model_dump()
        enc_data["phases"][1]["repeat"] = False
        assert encfile_hash(parse_encounter(enc_data)) == encfile_hash(before)
        enc_data["phases"][1]["repeat"] = True
        repeating = parse_encounter(enc_data)
        assert repeating.phases[1].repeat
        assert encfile_hash(repeating) != encfile_hash(before)
