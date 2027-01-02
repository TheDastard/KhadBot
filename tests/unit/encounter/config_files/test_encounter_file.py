"""
tests/unit/encounter/config_files/test_encounter_file.py

Encounter file loading, validation and views, and burn windows. Every validation rule has a failing case.
"""

from __future__ import annotations

import copy

import pytest
import yaml
from helpers.encounter.synth import (
    SYNTH_ENCOUNTER_FILE,
    SYNTH_ENCOUNTER_ID,
    SYNTH_ENCOUNTER_RELPATH,
    install_synth_encounter,
)

from khadbot.encounter.config_files import (
    DEFAULT_ENCOUNTER_ROOT,
    MECHANIC_FIX_MAX_CHARS,
    encfile_hash,
    encounter_relpath,
    load_all_encounters,
    load_encounter,
    load_encounter_file,
    load_encounter_view,
    parse_encounter,
    slugify,
)
from khadbot.errors import ConfigurationError

# ===========================================================================
# Encounter file
# ===========================================================================


class TestEncounterFile:
    def test_synth_loads(self):
        enc = load_encounter_file(SYNTH_ENCOUNTER_FILE)
        assert enc.encounter_id == SYNTH_ENCOUNTER_ID
        assert [p.id for p in enc.phases] == ["p1", "p2"]
        assert enc.ability_ids() == [900101, 900201, 900401, 900501, 900601]
        assert 900010 in enc.registered_ability_ids()
        assert 900102 not in enc.registered_ability_ids()

    def test_load_by_id(self, tmp_path):
        path = install_synth_encounter(tmp_path)
        assert path.relative_to(tmp_path).as_posix() == SYNTH_ENCOUNTER_RELPATH
        assert load_encounter(SYNTH_ENCOUNTER_ID, tmp_path).name == "Synthetic Boss"
        assert load_encounter(12345, tmp_path) is None
        assert set(load_all_encounters(tmp_path)) == {SYNTH_ENCOUNTER_ID}
        assert load_all_encounters(tmp_path / "missing") == {}

    def test_relpath_from_zone_and_name(self, enc_data):
        enc_data.update(name="Ula'tek", zone={"id": 53, "name": "The Venomous Abyss"})
        assert encounter_relpath(parse_encounter(enc_data)) == "53-the_venomous_abyss/90001-ulatek.yaml"
        assert slugify("Nek'zali the Soulcoiler") == "nekzali_the_soulcoiler"
        assert slugify("Ula’tek") == "ulatek"

    @pytest.mark.parametrize(
        "relpath",
        [
            "9000-synthetic_citadel/90001-wrong_name.yaml",
            "9001-synthetic_citadel/90001-synthetic_boss.yaml",
            "90001-synthetic_boss.yaml",
            "9000-synthetic_citadel/extra/90001-synthetic_boss.yaml",
        ],
    )
    def test_misplaced_file_raises(self, tmp_path, relpath):
        path = tmp_path / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(SYNTH_ENCOUNTER_FILE.read_bytes())
        with pytest.raises(ConfigurationError, match="must live at"):
            load_all_encounters(tmp_path)

    def test_misplaced_file_raises_on_lookup(self, tmp_path):
        path = tmp_path / "9000-synthetic_citadel" / "90001-old_name.yaml"
        path.parent.mkdir(parents=True)
        path.write_bytes(SYNTH_ENCOUNTER_FILE.read_bytes())
        with pytest.raises(ConfigurationError, match="must live at"):
            load_encounter(SYNTH_ENCOUNTER_ID, tmp_path)

    def test_two_files_for_one_encounter_raise(self, tmp_path):
        install_synth_encounter(tmp_path)
        (tmp_path / "9000-synthetic_citadel" / "90001-copy.yaml").write_bytes(SYNTH_ENCOUNTER_FILE.read_bytes())
        with pytest.raises(ConfigurationError, match="several files"):
            load_encounter(SYNTH_ENCOUNTER_ID, tmp_path)

    def test_default_root_files_are_well_formed(self):
        encounters = load_all_encounters()  # raises on an invalid or misplaced file
        assert 3492 in encounters
        assert encounters[3492].difficulties() == ["normal", "heroic", "mythic"]

    @pytest.mark.parametrize(
        ("mutate", "match"),
        [
            (lambda d: d["phases"].append(dict(d["phases"][1])), "duplicate phase"),
            (lambda d: d["mechanics"].append({**d["mechanics"][0], "ability_ids": [1]}), "duplicate mechanic"),
            (lambda d: d["damage_windows"].append(dict(d["damage_windows"][0])), "duplicate damage window"),
            # Renamed to expected_defensive_cooldowns: an old file fails instead of falling back to the default.
            (lambda d: d["damage_windows"][0].update(expected_cooldowns=2), "expected_cooldowns"),
            (lambda d: d["mechanics"][1]["ability_ids"].append(900101), "ability 900101 is in mechanics"),
            (lambda d: d["phases"].reverse(), "must use trigger: pull"),
            (lambda d: d["phases"][1].update(start={"trigger": "pull"}), "only the first phase"),
            (lambda d: d["phases"][1].update(start={"trigger": "explode"}), "trigger"),
            (lambda d: d["phases"][1].update(start={"trigger": "boss_cast"}), "requires 'ability_id'"),
            (lambda d: d["phases"][1].update(start={"trigger": "boss_aura_applied"}), "requires 'ability_id'"),
            (lambda d: d["phases"][1].update(start={"trigger": "boss_hp_below"}), "requires 'pct'"),
            (lambda d: d["phases"][1].update(start={"trigger": "time"}), "requires 't_ms'"),
            (lambda d: d["phases"][1].update(start={"trigger": "wcl_phase"}), "requires 'phase'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "sometimes"}), "rule"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hits_per_cluster_gt"}), "requires 'value'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "soak_count_lt"}), "requires 'value'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "debuff_duration_gt"}), "requires 'ms'"),
            (lambda d: d["mechanics"][0].update(kind="fun"), "kind"),
            (lambda d: d["mechanics"][0].update(severity="extreme"), "severity"),
            (lambda d: d["mechanics"][0].update(ability_ids=[]), "ability_ids"),
            (lambda d: d.update(phases=[]), "phases"),
            (lambda d: d.update(bosses=[]), "bosses"),
            (lambda d: d.pop("zone"), "zone"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "per_cluster"}), "'blame' is required"),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "any_hit", "blame": {"by": "cast_target", "ability_id": 1}}
                ),
                "'blame' is required",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "per_cluster", "blame": {"by": "cast_target"}}),
                "requires 'ability_id'",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "per_cluster", "blame": {"by": "aggro_holder"}}),
                "requires 'npc_game_id'",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 1, "ms": 0}}
                ),
                "greater than 0",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "per_cluster", "blame": {"by": "tank"}}),
                "by",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 1, "reach_yd": 0}}
                ),
                "greater than 0",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "per_cluster", "blame": {"by": "cast_target", "ability_id": 1, "reach_yd": -3}}
                ),
                "greater than 0",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hit_amount_gt"}), "requires 'value'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hits_on_non_tank"}), "requires 'ms'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "debuff_stacks_gt"}), "requires 'value'"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "debuff_stacks_gt", "value": -1}),
                "'value' >= 0",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hit_while_aura"}), "requires 'aura_ids'"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "hit_while_aura", "aura_ids": []}),
                "aura_ids",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "aura_ids": [1]}),
                "'aura_ids' is required",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "aura_removed_by"}), "requires 'ability_ids'"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "aura_removed_by", "ability_ids": []}),
                "ability_ids",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "ability_ids": [1]}),
                "'ability_ids' is required",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "aura_removed_by", "ability_ids": [1], "followed_by_ids": []}
                ),
                "followed_by_ids",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "followed_by_ids": [1]}),
                "'followed_by_ids' and 'on_death' are allowed",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "on_death": True}),
                "'followed_by_ids' and 'on_death' are allowed",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={
                        "rule": "aura_removed_by",
                        "ability_ids": [1],
                        "blame": {"by": "cast_target", "ability_id": 1},
                    }
                ),
                "'blame' is required",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "debuff_stacks_gt", "value": 2, "blame": {"by": "cast_target", "ability_id": 1}}
                ),
                "'blame' is required",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={
                        "rule": "hit_while_aura",
                        "aura_ids": [1],
                        "blame": {"by": "cast_target", "ability_id": 1},
                    }
                ),
                "'blame' is required",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hit_without_aura"}), "requires 'aura_ids'"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "hit_without_aura", "aura_ids": []}),
                "aura_ids",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={
                        "rule": "hit_without_aura",
                        "aura_ids": [1],
                        "blame": {"by": "cast_target", "ability_id": 1},
                    }
                ),
                "'blame' is required",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "hits_on_non_target"}), "requires 'ms'"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "hits_on_non_target", "ms": 0}),
                "'ms' > 0",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "enemy_aura_applied", "ms": 0}),
                "'enemy_aura_applied' takes 'ms' > 0",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "hits_on_non_target", "ms": 5_000, "aura_ids": [1]}
                ),
                "'aura_ids' is required",
            ),
            (lambda d: d["mechanics"][0].update(failure={"blame": {"by": "nobody"}, "rule": "any_hit"}), "'blame'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "debuff_duration_lt"}), "requires 'ms'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "debuff_duration_lt", "ms": 0}), "'ms' > 0"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "aura_applied_within"}), "requires 'ms'"),
            (lambda d: d["mechanics"][0].update(failure={"rule": "aura_applied_within", "ms": -1}), "'ms' > 0"),
            *(
                (
                    lambda d, extra=extra: d["mechanics"][0].update(failure={"rule": "any_hit", **extra}),
                    "'grace_ms' and 'min_age_ms' are allowed",
                )
                for extra in ({"grace_ms": 50}, {"min_age_ms": 1})
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "hit_without_aura", "aura_ids": [1], "grace_ms": -1}
                ),
                "greater than or equal to 0",
            ),
            (
                lambda d: d["mechanics"][0].update(
                    failure={"rule": "hit_while_aura", "aura_ids": [1], "min_age_ms": -1}
                ),
                "greater than or equal to 0",
            ),
            (lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "phases": []}), "phases"),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "phases": ["p1", "p1"]}),
                "duplicate phase",
            ),
            (
                lambda d: d["mechanics"][0].update(failure={"rule": "any_hit", "phases": ["p1", "nope"]}),
                r"mechanic 'swirl' limits its failures to phase\(s\) nope",
            ),
            (lambda d: d["mechanics"][0].update(cluster_per_source=[1]), "cluster_per_source"),
            *(
                (
                    lambda d, extra=extra: d["mechanics"][0].update(
                        failure={"rule": "per_cluster", "blame": {"by": "nobody", **extra}}
                    ),
                    rf"blame 'nobody' takes no other key \(got {next(iter(extra))}\)",
                )
                for extra in ({"ability_id": 1}, {"npc_game_id": 1}, {"ms": 5_000}, {"reach_yd": 10})
            ),
            (lambda d: d["phases"][1].update(repeat=True) or d["phases"][0].update(repeat=True), "first phase"),
            (
                lambda d: (
                    d["phases"][1].update(repeat=True)
                    or d["phases"].append({**d["phases"][1], "id": "p3", "repeat": False})
                    or d["phases"].append({**d["phases"][1], "id": "p4", "repeat": True})
                ),
                "repeating phases must be one run; 'p4' repeats after 'p3', which doesn't",
            ),
            (
                lambda d: d["phases"][1].update(start={"trigger": "npc_aura_applied", "npc_game_id": 1}),
                "requires 'ability_id'",
            ),
            (
                lambda d: d["phases"][1].update(start={"trigger": "npc_aura_applied", "ability_id": 1}),
                "requires 'npc_game_id'",
            ),
            (
                lambda d: d["phases"][1].update(start={"trigger": "boss_cast", "ability_id": 1, "npc_game_id": 2}),
                "takes no 'npc_game_id'",
            ),
            *(
                (
                    lambda d, trigger=trigger: d["phases"][1].update(repeat=True, start=trigger),
                    "repeating phase 'p2' uses trigger",
                )
                for trigger in ({"trigger": "time", "t_ms": 1_000}, {"trigger": "boss_hp_below", "pct": 50})
            ),
            (lambda d: d["phases"][1].update(repeat="often"), "repeat"),
            (lambda d: d["phases"][0].pop("difficulties"), "difficulties"),
            (lambda d: d["mechanics"][0].update(difficulties=[]), "difficulties"),
            (lambda d: d["mechanics"][0].update(difficulties=["mythic", "mythic"]), "duplicate difficulty"),
            (lambda d: d["mechanics"][0].update(difficulties=["hard"]), "difficulties"),
            (lambda d: d["mechanics"][0].update(difficulties=["heroic"]), "heroic: entries apply to it but no phase"),
            (lambda d: d.update(ignore_ability_ids=[1]), "ignore_ability_ids"),
        ],
    )
    def test_validation_failures(self, enc_data, mutate, match):
        mutate(enc_data)
        with pytest.raises(ConfigurationError, match=match):
            parse_encounter(enc_data)

    @pytest.mark.parametrize(
        ("mutate", "match"),
        [
            (lambda d: d["mechanics"][0].pop("description"), "mechanic 'swirl' has a failure rule and needs"),
            (lambda d: d["mechanics"][0].update(description=None), "mechanic 'swirl' has a failure rule and needs"),
            (lambda d: d["mechanics"][0].update(description=""), "description"),
            (lambda d: d["mechanics"][0].update(description="x" * 301), "300 characters"),
            (lambda d: d["mechanics"][0].update(description="Two\nlines."), "one line of plain text"),
            (lambda d: d["mechanics"][0].update(description=" Padded."), "one line of plain text"),
            (lambda d: d["damage_windows"][0].update(description="A window."), "description"),
        ],
    )
    def test_description_validation(self, enc_data, mutate, match):
        mutate(enc_data)
        with pytest.raises(ConfigurationError, match=match):
            parse_encounter(enc_data)

    def test_description_is_optional_without_a_failure_rule(self, enc_data):
        enc_data["mechanics"][0].pop("failure")
        enc_data["mechanics"][0].pop("description")
        assert parse_encounter(enc_data).mechanics[0].description is None
        enc_data["mechanics"][0]["description"] = "x" * 300
        assert parse_encounter(enc_data).mechanics[0].description == "x" * 300

    def test_description_is_hashed_and_an_unset_one_stays_out_of_the_dump(self, enc_data):
        enc_data["mechanics"][0].pop("failure")
        enc_data["mechanics"][0].pop("description")
        bare = parse_encounter(enc_data)
        assert "description" not in bare.mechanics[0].model_dump()
        enc_data["mechanics"][0]["description"] = "A swirl."
        described = parse_encounter(enc_data)
        assert encfile_hash(described) != encfile_hash(bare)
        enc_data["mechanics"][0]["description"] = "A different swirl."
        assert encfile_hash(parse_encounter(enc_data)) != encfile_hash(described)

    def test_verified_defaults_false_and_stays_out_of_the_hash(self, enc_data):
        enc_data["mechanics"][0].pop("verified", None)
        unset = parse_encounter(enc_data)
        assert unset.mechanics[0].verified is False
        enc_data["mechanics"][0]["verified"] = True
        reviewed = parse_encounter(enc_data)
        assert reviewed.mechanics[0].verified is True
        assert encfile_hash(reviewed) == encfile_hash(unset)
        assert encfile_hash(reviewed.for_difficulty("heroic")) == encfile_hash(unset.for_difficulty("heroic"))

    def test_fix_is_optional_and_stays_out_of_the_hash(self, enc_data):
        enc_data["mechanics"][0].pop("fix", None)
        unset = parse_encounter(enc_data)
        assert unset.mechanics[0].fix is None
        assert "fix" not in unset.mechanics[0].model_dump()
        for text in ("Step out of the swirl.", "Stay out of every swirl."):
            enc_data["mechanics"][0]["fix"] = text
            fixed = parse_encounter(enc_data)
            assert fixed.mechanics[0].fix == text
            assert encfile_hash(fixed) == encfile_hash(unset)
            difficulty = fixed.mechanics[0].difficulties[0]
            view = fixed.for_difficulty(difficulty)
            assert view.mechanics[0].fix == text
            assert encfile_hash(view) == encfile_hash(unset.for_difficulty(difficulty))

    def test_ends_with_adds_is_optional_and_stays_out_of_the_hash(self, enc_data):
        difficulty = enc_data["mechanics"][0]["difficulties"][0]
        window = {
            "id": "adds",
            "name": "Adds",
            "difficulties": [difficulty],
            "stakes": "optimal",
            "ability_ids": [900101],
        }
        enc_data["burn_windows"] = [{**window, "cluster_window_ms": 5000}]
        unset = parse_encounter(enc_data)
        assert unset.burn_windows[0].ends_with_adds is False
        assert "ends_with_adds" not in unset.burn_windows[0].model_dump()
        enc_data["burn_windows"][0]["ends_with_adds"] = True
        marked = parse_encounter(enc_data)
        assert marked.burn_windows[0].ends_with_adds is True
        assert encfile_hash(marked) == encfile_hash(unset)
        view = marked.for_difficulty(difficulty)
        assert view.burn_windows[0].ends_with_adds is True
        assert encfile_hash(view) == encfile_hash(unset.for_difficulty(difficulty))

    @pytest.mark.parametrize(("marked", "ability"), [(False, 900101), (True, 900999)])
    def test_opens_with_needs_a_window_that_ends_with_its_adds_and_its_own_ability(self, enc_data, marked, ability):
        difficulty = enc_data["mechanics"][0]["difficulties"][0]
        window = {"id": "adds", "name": "Adds", "difficulties": [difficulty], "stakes": "optimal"}
        enc_data["burn_windows"] = [{**window, "ability_ids": [900101], "cluster_window_ms": 5000}]
        enc_data["burn_windows"][0] |= {"ends_with_adds": marked, "opens_with": ability}
        with pytest.raises(ConfigurationError, match="opens_with"):
            parse_encounter(enc_data)

    def test_marking_vashniks_venoms_moves_no_hash(self):
        path = next(DEFAULT_ENCOUNTER_ROOT.glob("53-*/3455-*.yaml"))
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        [venoms] = [w for w in data["burn_windows"] if w["id"] == "living_venoms"]
        marked = parse_encounter(data)
        assert (venoms.pop("ends_with_adds"), venoms.pop("opens_with")) == (True, 1284663)
        unmarked = parse_encounter(data)
        for difficulty in ("normal", "heroic", "mythic"):
            assert encfile_hash(marked.for_difficulty(difficulty)) == encfile_hash(unmarked.for_difficulty(difficulty))
        assert encfile_hash(marked) == encfile_hash(unmarked)

    def test_fix_has_a_length_limit(self, enc_data):
        enc_data["mechanics"][0]["fix"] = "x" * MECHANIC_FIX_MAX_CHARS
        assert parse_encounter(enc_data).mechanics[0].fix
        enc_data["mechanics"][0]["fix"] += "x"
        with pytest.raises(ConfigurationError, match="fix"):
            parse_encounter(enc_data)

    @pytest.mark.parametrize("text", ["", "Move.\nThen wait.", "Move.\n", "Move.\r", "Move.\u2028Wait.", " Move."])
    def test_fix_must_be_one_line(self, enc_data, text):
        enc_data["mechanics"][0]["fix"] = text
        with pytest.raises(ConfigurationError, match="fix"):
            parse_encounter(enc_data)

    def test_icon_ability_defaults_to_the_first_ability(self, enc_data):
        mech = parse_encounter(enc_data).mechanics[0]
        assert mech.icon_ability_id is None
        assert mech.icon_id == mech.ability_ids[0]

    def test_icon_ability_must_be_one_of_the_mechanics_abilities(self, enc_data):
        enc_data["mechanics"][0]["ability_ids"] = [900101, 900199]
        enc_data["mechanics"][0]["icon_ability_id"] = 900199
        assert parse_encounter(enc_data).mechanics[0].icon_id == 900199
        enc_data["mechanics"][0]["icon_ability_id"] = 900198
        with pytest.raises(ConfigurationError, match="'icon_ability_id' must be one of its 'ability_ids'"):
            parse_encounter(enc_data)

    def test_icon_ability_is_hashed_and_an_unset_one_stays_out_of_the_dump(self, enc_data):
        enc_data["mechanics"][0]["ability_ids"] = [900101, 900199]
        bare = parse_encounter(enc_data)
        assert "icon_ability_id" not in bare.mechanics[0].model_dump()
        enc_data["mechanics"][0]["icon_ability_id"] = 900199
        assert encfile_hash(parse_encounter(enc_data)) != encfile_hash(bare)

    def test_repeat_is_checked_per_difficulty(self, enc_data):
        # On heroic the repeating phase ends the list; the mythic-only phase after it doesn't break that.
        enc_data["phases"] = [{**p, "difficulties": ["heroic", "mythic"]} for p in enc_data["phases"]]
        enc_data["phases"][1]["repeat"] = True
        enc_data["phases"].append({**enc_data["phases"][1], "id": "p3", "repeat": True, "difficulties": ["mythic"]})
        assert parse_encounter(enc_data).for_difficulty("heroic").phases[-1].id == "p2"

    def test_same_id_on_disjoint_difficulties(self, enc_data):
        enc_data["phases"] += [{**p, "difficulties": ["heroic"]} for p in enc_data["phases"]]
        enc_data["mechanics"].append({**enc_data["mechanics"][0], "difficulties": ["heroic"], "severity": "high"})
        enc = parse_encounter(enc_data)
        assert enc.difficulties() == ["heroic", "mythic"]
        assert [m.severity for m in enc.for_difficulty("heroic").mechanics if m.id == "swirl"] == ["high"]
        assert [m.severity for m in enc.for_difficulty(5).mechanics if m.id == "swirl"] == ["medium"]

    def test_same_id_on_overlapping_difficulties_raises(self, enc_data):
        enc_data["phases"] = [{**p, "difficulties": ["heroic", "mythic"]} for p in enc_data["phases"]]
        enc_data["mechanics"].append({**enc_data["mechanics"][0], "difficulties": ["heroic", "mythic"]})
        with pytest.raises(ConfigurationError, match="duplicate mechanic id"):
            parse_encounter(enc_data)

    def test_ability_shared_across_disjoint_difficulties(self, enc_data):
        enc_data["phases"] += [{**p, "difficulties": ["heroic"]} for p in enc_data["phases"]]
        enc_data["mechanics"].append({**enc_data["mechanics"][0], "id": "swirl_hc", "difficulties": ["heroic"]})
        parse_encounter(enc_data)  # 900101 is in one mechanic per difficulty

    def test_for_difficulty_filters_entries(self, enc_data):
        enc_data["phases"] = [{**p, "difficulties": ["heroic", "mythic"]} for p in enc_data["phases"]]
        enc_data["mechanics"][0]["difficulties"] = ["heroic"]
        enc = parse_encounter(enc_data)
        heroic = enc.for_difficulty(4)
        assert [m.id for m in heroic.mechanics] == ["swirl"]
        assert heroic.damage_windows == [] and heroic.ignored_abilities == []
        assert all(e.difficulties == ["heroic"] for e in [*heroic.phases, *heroic.mechanics])
        assert [m.id for m in enc.for_difficulty("mythic").mechanics] == ["shadow_bolt", "curse"]

    @pytest.mark.parametrize("difficulty", [3, 4, 2, None, "normal"])
    def test_for_difficulty_uncovered_is_none(self, difficulty):
        assert load_encounter_file(SYNTH_ENCOUNTER_FILE).for_difficulty(difficulty) is None

    def test_load_view(self, tmp_path):
        install_synth_encounter(tmp_path)
        assert load_encounter_view(SYNTH_ENCOUNTER_ID, 5, tmp_path).name == "Synthetic Boss"
        assert load_encounter_view(SYNTH_ENCOUNTER_ID, 4, tmp_path) is None
        assert load_encounter_view(SYNTH_ENCOUNTER_ID, None, tmp_path) is None
        assert load_encounter_view(12345, 5, tmp_path) is None


class TestBurnWindows:
    BURN = {
        "id": "onslaught",
        "name": "Onslaught",
        "stakes": "optimal",
        "difficulties": ["mythic"],
        "ability_ids": [900201],
        "cluster_window_ms": 5000,
    }

    def with_burns(self, enc_data, *burns):
        enc_data["burn_windows"] = [copy.deepcopy(b) for b in burns]
        return enc_data

    def test_parses_and_joins_ability_ids_and_views(self, enc_data):
        enc = parse_encounter(self.with_burns(enc_data, {**self.BURN, "ability_ids": [900777], "phases": ["p2"]}))
        burn = enc.burn_windows[0]
        assert (burn.id, burn.stakes, burn.cluster_window_ms, burn.phases) == ("onslaught", "optimal", 5000, ["p2"])
        assert 900777 in enc.ability_ids()
        assert enc.for_difficulty("mythic").burn_windows == [burn]

    def test_for_difficulty_drops_other_difficulties(self, enc_data):
        enc_data["phases"] = [{**p, "difficulties": ["heroic", "mythic"]} for p in enc_data["phases"]]
        enc = parse_encounter(self.with_burns(enc_data, self.BURN))
        assert enc.for_difficulty("heroic").burn_windows == []
        assert enc.difficulties() == ["heroic", "mythic"]

    def test_no_burn_windows_keeps_the_hash(self, enc_data):
        before = parse_encounter(copy.deepcopy(enc_data))
        assert "burn_windows" not in before.model_dump()
        assert encfile_hash(parse_encounter(self.with_burns(enc_data))) == encfile_hash(before)
        assert encfile_hash(parse_encounter(self.with_burns(enc_data, self.BURN))) != encfile_hash(before)

    def test_unset_phases_stay_out_of_the_dump(self, enc_data):
        assert "phases" not in parse_encounter(self.with_burns(enc_data, self.BURN)).burn_windows[0].model_dump()

    @pytest.mark.parametrize(
        ("change", "match"),
        [
            ({"ability_ids": []}, "ability_ids"),
            ({"cluster_window_ms": 0}, "cluster_window_ms"),
            ({"cluster_window_ms": None}, "cluster_window_ms"),
            ({"phases": []}, "phases"),
            ({"phases": ["p2", "p2"]}, "duplicate phase"),
            ({"phases": ["p9"]}, "burn window 'onslaught' limits its markers to phase"),
            ({"window_ms": 5000}, "window_ms"),
            ({"stakes": None}, "stakes"),
            ({"stakes": "nice_to_have"}, "stakes"),
        ],
    )
    def test_entry_validation(self, enc_data, change, match):
        burn = {k: v for k, v in {**self.BURN, **change}.items() if v is not None}
        with pytest.raises(ConfigurationError, match=match):
            parse_encounter(self.with_burns(enc_data, burn))

    def test_cluster_window_is_required(self, enc_data):
        burn = {k: v for k, v in self.BURN.items() if k != "cluster_window_ms"}
        with pytest.raises(ConfigurationError, match="cluster_window_ms"):
            parse_encounter(self.with_burns(enc_data, burn))

    def test_duplicate_id_raises(self, enc_data):
        with pytest.raises(ConfigurationError, match="duplicate burn window id"):
            parse_encounter(self.with_burns(enc_data, self.BURN, {**self.BURN, "ability_ids": [900202]}))

    def test_ability_in_two_burn_windows_raises(self, enc_data):
        with pytest.raises(ConfigurationError, match="ability 900201 is in burn windows 'onslaught' and 'other'"):
            parse_encounter(self.with_burns(enc_data, self.BURN, {**self.BURN, "id": "other"}))

    def test_aura_window_parses_without_ability_ids(self, enc_data):
        aura = {**self.BURN, "ability_ids": None, "aura_ids": [900711], "npc_game_id": 900900}
        enc = parse_encounter(self.with_burns(enc_data, {k: v for k, v in aura.items() if v is not None}))
        burn = enc.burn_windows[0]
        assert (burn.ability_ids, burn.aura_ids, burn.npc_game_id) == ([], [900711], 900900)
        # Aura IDs are no enemy casts to fetch and no damage to register.
        assert 900711 not in enc.ability_ids()

    def test_unset_aura_fields_stay_out_of_the_dump(self, enc_data):
        dumped = parse_encounter(self.with_burns(enc_data, self.BURN)).burn_windows[0].model_dump()
        assert "aura_ids" not in dumped
        assert "npc_game_id" not in dumped

    @pytest.mark.parametrize(
        ("change", "match"),
        [
            ({"ability_ids": [], "aura_ids": []}, "needs 'ability_ids' or 'aura_ids'"),
            ({"npc_game_id": 900900}, "'npc_game_id' limits aura holders and needs 'aura_ids'"),
            ({"aura_ids": [900711, 900711]}, "duplicate ID in 'aura_ids'"),
            ({"ability_ids": [900201, 900201]}, "duplicate ID in 'ability_ids'"),
        ],
    )
    def test_aura_field_validation(self, enc_data, change, match):
        with pytest.raises(ConfigurationError, match=match):
            parse_encounter(self.with_burns(enc_data, {**self.BURN, **change}))

    def test_aura_in_two_burn_windows_raises(self, enc_data):
        one = {**self.BURN, "aura_ids": [900711]}
        two = {**self.BURN, "id": "other", "ability_ids": [900202], "aura_ids": [900711]}
        with pytest.raises(ConfigurationError, match="aura 900711 is in burn windows 'onslaught' and 'other'"):
            parse_encounter(self.with_burns(enc_data, one, two))

    def test_ability_may_also_be_in_a_damage_window(self, enc_data):
        # 900201 is the synthetic file's damage window too: the two kinds tag it apart.
        assert parse_encounter(self.with_burns(enc_data, self.BURN)).damage_windows[0].ability_ids == [900201]
