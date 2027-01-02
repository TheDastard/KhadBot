"""
tests/unit/encounter/config_files/test_cooldowns.py

Cooldown files and the cooldown-builds and specs files: loading, validation and hashing.
Every validation rule has a failing case.
"""

from __future__ import annotations

import copy
from typing import Any, ClassVar

import pytest
import yaml
from helpers.encounter.synth import (
    SYNTH_DEFENSIVE_COOLDOWNS_FILE,
    SYNTH_OFFENSIVE_COOLDOWNS_FILE,
    SYNTH_UTILITY_COOLDOWNS_FILE,
    _cooldown_file,
)

from khadbot.encounter.config_files import (
    DEFAULT_DEFENSIVE_COOLDOWNS_PATH,
    check_cooldown_ids,
    cooldown_builds_hash,
    cooldowns_hash,
    load_cooldown_builds,
    load_cooldown_specs,
    load_cooldowns,
    parse_cooldown_builds,
    parse_cooldown_specs,
    parse_cooldowns,
)
from khadbot.errors import ConfigurationError

# ===========================================================================
# Registry
# ===========================================================================


class TestUtilityRegistry:
    def test_default_file_loads(self):
        reg = load_cooldowns("utility")
        assert reg.category == "utility"
        assert len(reg.cooldowns) == 59
        assert all(c.role is not None for c in reg.cooldowns)
        assert not any(c.verified for c in reg.cooldowns)
        keys = [(c.class_name, c.name, c.spell_id) for c in reg.cooldowns]
        assert keys == sorted(keys)

    def test_default_file_covers_both_sides(self):
        reg = load_cooldowns("utility")
        assert reg.get(106898).target == "raid"  # Stampeding Roar
        assert reg.get(192058).role == "stun"  # Capacitor Totem
        assert (reg.get(29166).target, reg.get(29166).role) == ("external", "mana")  # Innervate
        assert set(reg.spell_ids(["enemy", "enemies"])) & set(reg.spell_ids(["raid", "external", "personal"])) == set()
        assert {c.role for c in reg.cooldowns} >= {"movement", "mana", "freedom", "reposition", "stun", "grip", "slow"}

    def test_hand_set_roles(self):
        """SimC drops the effect that decides these; the file names the role a person set."""
        reg = load_cooldowns("utility")
        assert {s: reg.get(s).role for s in (2094, 5246, 108199)} == {
            2094: "incapacitate",
            5246: "incapacitate",
            108199: "grip",
        }

    def test_synth_file(self):
        reg = load_cooldowns("utility", SYNTH_UTILITY_COOLDOWNS_FILE)
        assert {c.spell_id: (c.target, c.role) for c in reg.cooldowns} == {
            903001: ("enemy", "stun"),
            903002: ("personal", "movement"),
            903003: ("raid", "movement"),
        }

    def test_enemy_target_and_role(self):
        reg = parse_cooldowns(_cooldown_file("utility", target="enemies", role="knockback"), "utility")
        assert (reg.cooldowns[0].target, reg.cooldowns[0].role) == ("enemies", "knockback")

    def test_utility_entry_needs_a_role(self):
        with pytest.raises(ConfigurationError, match="utility cooldown 900401 has no role"):
            parse_cooldowns(_cooldown_file("utility"), "utility")

    def test_unknown_role_is_rejected(self):
        with pytest.raises(ConfigurationError, match="role"):
            parse_cooldowns(_cooldown_file("utility", role="taunt"), "utility")

    @pytest.mark.parametrize("category", ["defensive", "offensive"])
    def test_role_only_on_utility_entries(self, category):
        with pytest.raises(ConfigurationError, match="has a role; only utility ones do"):
            parse_cooldowns(_cooldown_file(category, role="stun"), category)

    @pytest.mark.parametrize("category", ["defensive", "offensive"])
    def test_enemy_targets_only_on_utility_entries(self, category):
        with pytest.raises(ConfigurationError, match="targets enemies; only utility ones can"):
            parse_cooldowns(_cooldown_file(category, target="enemy"), category)

    def test_unset_role_stays_out_of_the_dump(self):
        """The content hash dumps the model, so an unset role must not appear in it: the defensive and offensive
        files keep the hashes the digest goldens record."""
        plain = parse_cooldowns(_cooldown_file("defensive"), "defensive")
        assert "role" not in plain.model_dump()["cooldowns"][0]
        with_role = parse_cooldowns(_cooldown_file("utility", role="stun"), "utility")
        assert with_role.model_dump()["cooldowns"][0]["role"] == "stun"

    def test_empty_cast_ids_stay_out_of_the_dump(self):
        """Like an unset role: files without cast IDs keep the hashes stored records are keyed by."""
        plain = parse_cooldowns(_cooldown_file("defensive"), "defensive")
        assert "cast_spell_ids" not in plain.model_dump()["cooldowns"][0]
        with_casts = parse_cooldowns(_cooldown_file("defensive", cast_spell_ids=[900402]), "defensive")
        assert with_casts.model_dump()["cooldowns"][0]["cast_spell_ids"] == [900402]
        assert cooldowns_hash(plain) != cooldowns_hash(with_casts)

    def test_cast_ids_replace_the_spell_id_in_casts_and_buffs(self):
        reg = parse_cooldowns(
            _cooldown_file("defensive", cast_spell_ids=[900402, 900403], aura_spell_ids=[900404]), "defensive"
        )
        entry = reg.cooldowns[0]
        assert entry.logged_cast_ids == [900402, 900403]
        assert reg.cast_ids() == {900402: entry, 900403: entry}
        assert reg.aura_ids() == {900402: 900401, 900403: 900401, 900404: 900401}
        assert reg.all_ids() == {900401, 900402, 900403, 900404}
        assert reg.spell_ids() == [900401]

    @pytest.mark.parametrize("cast", [900401, 900404])
    def test_cast_id_that_names_another_id_is_rejected(self, cast):
        # The entry's own spell ID, or an ID its aura already uses.
        data = _cooldown_file("defensive", cast_spell_ids=[cast], aura_spell_ids=[900404])
        if cast == 900404:
            data["cooldowns"][0]["aura_spell_ids"] = []  # type: ignore[index]
            data["cooldowns"].insert(  # type: ignore[attr-defined]
                0, {"spell_id": 900405, "name": "Y", "class": "Mage", "target": "raid", "aura_spell_ids": [900404]}
            )
        with pytest.raises(ConfigurationError, match=f"cast_spell_id {cast} .* already used"):
            parse_cooldowns(data, "defensive")

    def test_cast_id_in_another_file_is_rejected(self):
        defensive = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        offensive = parse_cooldowns(_cooldown_file("offensive", cast_spell_ids=[900301]), "offensive")
        with pytest.raises(ConfigurationError, match="spell 900301 is in both the defensive and the offensive"):
            check_cooldown_ids(defensive, offensive)

    def test_id_in_utility_and_another_file_is_rejected(self):
        defensive = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        utility = parse_cooldowns(_cooldown_file("utility", spell_id=900301, role="stun"), "utility")
        with pytest.raises(ConfigurationError, match="spell 900301 is in both the defensive and the utility"):
            check_cooldown_ids(defensive, utility)


class TestOffensiveRegistry:
    def test_default_file_loads(self):
        assert load_cooldowns("offensive").category == "offensive"

    def test_default_values_come_from_game_data(self):
        reg = load_cooldowns("offensive")
        assert len(reg.cooldowns) == 41
        # Bloodlust, Heroism, Time Warp, Fury of the Aspects, and the hunter's two: Harrier's Cry and the pet's Primal Rage
        lust = {2825, 32182, 80353, 390386, 466904, 264667}
        assert set(reg.spell_ids(["raid"])) == lust
        assert reg.spell_ids(["external"]) == [10060]  # Power Infusion
        assert all(c.cooldown_s is not None for c in reg.cooldowns)
        # Summon Infernal's spell lasts only for the cast, so the data has no duration for the infernal.
        assert [c.spell_id for c in reg.cooldowns if c.duration_s is None] == [1122]
        # Recorded logs show Havoc's Metamorphosis cast as 200166, never its player spell 191427: the entry is
        # the player spell, its casts are matched under 200166, and its Buffs filter has 200166, not 191427.
        meta = reg.get(191427)
        assert meta is not None and meta.cast_spell_ids == [200166] and reg.get(200166) is None
        assert reg.cast_ids()[200166] is meta and 191427 not in reg.cast_ids()
        assert reg.aura_ids()[200166] == reg.aura_ids()[162264] == 191427 and 191427 not in reg.aura_ids()
        assert not any(c.verified for c in reg.cooldowns)
        keys = [(c.class_name, c.name, c.spell_id) for c in reg.cooldowns]
        assert keys == sorted(keys)

    def test_synth_file(self):
        reg = load_cooldowns("offensive", SYNTH_OFFENSIVE_COOLDOWNS_FILE)
        assert reg.aura_ids() == {902001: 902001, 902011: 902001, 902002: 902002}

    def test_wrong_category_is_rejected(self):
        with pytest.raises(ConfigurationError, match="is a defensive cooldown file, expected offensive"):
            load_cooldowns("offensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)

    def test_default_files_share_no_ids(self):
        check_cooldown_ids(load_cooldowns("defensive"), load_cooldowns("offensive"), load_cooldowns("utility"))

    @pytest.mark.parametrize("spell", [900301, 900311])
    def test_id_in_both_files_is_rejected(self, spell):
        defensive = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        offensive = parse_cooldowns(
            {
                "category": "offensive",
                "cooldowns": [{"spell_id": spell, "name": "X", "class": "Mage", "target": "raid"}],
            },
            "offensive",
        )
        with pytest.raises(ConfigurationError, match=f"spell {spell} is in both"):
            check_cooldown_ids(defensive, offensive)


class TestRegistry:
    def test_default_registry_leaves_out_ids_that_moved_or_left_the_game(self):
        reg = load_cooldowns("defensive")
        assert DEFAULT_DEFENSIVE_COOLDOWNS_PATH.exists()
        # Ancestral Protection Totem is gone from the game data; Tiger's Lust and Innervate are utility.
        dropped = {207399, 116841, 29166}
        assert not dropped & set(reg.spell_ids())
        # Ported names corrected from the game data.
        assert [reg.get(i).name for i in (357170, 374227, 97462)] == ["Time Dilation", "Zephyr", "Rallying Cry"]

    def test_default_registry_values_come_from_game_data(self):
        reg = load_cooldowns("defensive")
        assert len(reg.cooldowns) == 73
        # Offensive cooldowns stay out: Power Infusion, and the three the SimC heuristic once misread.
        assert not {10060, 19574, 107574, 191427} & set(reg.spell_ids())
        assert 29166 not in reg.spell_ids()  # Innervate is in the utility file
        assert all(c.cooldown_s is not None for c in reg.cooldowns)
        # The short cooldowns, which the digest leaves out; every one is the caster's own.
        assert {c.name for c in reg.cooldowns if c.short} == {
            "Frenzied Regeneration",
            "Blazing Barrier",
            "Ice Barrier",
            "Prismatic Barrier",
            "Crimson Vial",
            "Feint",
            "Demoralizing Shout",
            "Spell Reflection",
        }
        assert reg.short_ids() <= set(reg.spell_ids(["personal"]))
        assert not any(c.verified for c in reg.cooldowns)
        # Instant heals have no duration; everything else lasts.
        no_duration = {c.name for c in reg.cooldowns if c.duration_s is None}
        assert no_duration == {"Exhilaration", "Holy Word: Sanctify", "Lay on Hands", "Restoral", "Revival"}
        keys = [(c.class_name, c.name, c.spell_id) for c in reg.cooldowns]
        assert keys == sorted(keys)

    def test_synth_registry(self):
        reg = load_cooldowns("defensive", SYNTH_DEFENSIVE_COOLDOWNS_FILE)
        assert reg.spell_ids() == [900301, 900302]
        assert reg.spell_ids(["raid"]) == [900301]
        assert reg.aura_ids() == {900301: 900301, 900311: 900301, 900302: 900302}
        assert reg.aura_ids(["external"]) == {900302: 900302}
        # Each aura ID takes its entry's duration, the cast ID logged as an aura too; no duration, no entry.
        assert reg.aura_durations_ms() == {900301: 8_000, 900311: 8_000}
        assert reg.aura_durations_ms(["external"]) == {}
        assert reg.get(900301).class_name == "Shaman"
        assert reg.get(1) is None

    def test_default_registry_aura_ids(self):
        auras = load_cooldowns("defensive").aura_ids(["raid"])
        assert auras[97463] == 97462  # Rallying Cry
        assert auras[145629] == 51052  # Anti-Magic Zone
        assert auras[98007] == 98008  # Spirit Link Totem
        assert auras[108280] == 108280  # Healing Tide Totem, a raid cooldown with no aura of its own
        assert auras[81782] == 62618  # Power Word: Barrier

    @pytest.mark.parametrize("aura", [900302, 900301, 900311])
    def test_aura_id_used_twice(self, reg_data, aura):
        # Another entry's cast ID, the entry's own cast ID, or another entry's aura ID.
        reg_data["cooldowns"][1]["aura_spell_ids"] = [aura]
        if aura == 900302:
            reg_data["cooldowns"][0]["aura_spell_ids"] = [aura]
        with pytest.raises(ConfigurationError, match=f"aura_spell_id {aura} .* already used"):
            parse_cooldowns(reg_data, "defensive")

    def test_duplicate_spell_id(self, reg_data):
        reg_data["cooldowns"].append(copy.deepcopy(reg_data["cooldowns"][0]))
        with pytest.raises(ConfigurationError, match="duplicate spell_id 900301"):
            parse_cooldowns(reg_data, "defensive")

    def test_bad_target(self, reg_data):
        reg_data["cooldowns"][0]["target"] = "tank"
        with pytest.raises(ConfigurationError):
            parse_cooldowns(reg_data, "defensive")

    def test_old_kind_key_is_rejected(self, reg_data):
        entry = reg_data["cooldowns"][0]
        entry["kind"] = entry.pop("target")
        with pytest.raises(ConfigurationError, match="kind"):
            parse_cooldowns(reg_data, "defensive")

    def test_category_is_required(self, reg_data):
        del reg_data["category"]
        with pytest.raises(ConfigurationError, match="category"):
            parse_cooldowns(reg_data, "defensive")

    def test_unknown_key(self, reg_data):
        reg_data["cooldowns"][0]["duration"] = 8
        with pytest.raises(ConfigurationError):
            parse_cooldowns(reg_data, "defensive")

    def test_yaml_error(self, tmp_path):
        bad = tmp_path / "cooldowns.yaml"
        bad.write_text("cooldowns: [\n", encoding="utf-8")
        with pytest.raises(ConfigurationError, match="YAML parse error"):
            load_cooldowns("defensive", bad)

    def test_hash_changes_with_content(self, reg_data):
        a = parse_cooldowns(reg_data, "defensive")
        reg_data["cooldowns"][1]["cooldown_s"] = 120
        b = parse_cooldowns(reg_data, "defensive")
        assert cooldowns_hash(a) == cooldowns_hash(
            parse_cooldowns(yaml.safe_load(SYNTH_DEFENSIVE_COOLDOWNS_FILE.read_text()), "defensive")
        )
        assert cooldowns_hash(a) != cooldowns_hash(b)
        assert len(cooldowns_hash(a)) == 12


# ===========================================================================
# Cooldown builds
# ===========================================================================


def _builds(**entry: object) -> dict[str, object]:
    modifier = {
        "spell_id": 900402,
        "name": "Shorter",
        "source": "talent",
        "node_entry": 1001,
        "via": "family",
        "kind": "cooldown_flat_ms",
        "value": -60000,
        "proc": False,
    }
    row = {
        "spell_id": 900401,
        "name": "X",
        "category": "defensive",
        "class": "Mage",
        "cooldown_ms": 180000,
        "charge_cooldown_ms": 0,
        "charges": 1,
        "hasted": False,
        "talents": [1000],
        "modifiers": [modifier],
        **entry,
    }
    return {"simc_commit": "c" * 40, "wow_build": "12.1.7.71401", "spells": [row]}


class TestCooldownSpecs:
    ENTRY: ClassVar[dict[str, Any]] = {"spell_id": 1, "name": "Wall", "class": "Warrior", "spec_ids": [73]}

    @pytest.fixture
    def defensive(self):
        wall = {"spell_id": 1, "name": "Wall", "class": "Warrior", "target": "raid"}
        own = {"spell_id": 2, "name": "Own", "class": "Warrior", "target": "personal"}
        return parse_cooldowns({"category": "defensive", "cooldowns": [wall, own]}, "defensive")

    def _file(self, *spells):
        return {"simc_commit": "c" * 40, "wow_build": "12.1.7.71401", "spells": list(spells)}

    def test_default_file_comes_from_the_same_data_as_the_builds(self):
        specs, builds = load_cooldown_specs(), load_cooldown_builds()
        assert (specs.simc_commit, specs.wow_build) == (builds.simc_commit, builds.wow_build)

    def test_specs_by_spell(self, defensive):
        assert parse_cooldown_specs(self._file(self.ENTRY), defensive).by_spell() == {1: [73]}

    @pytest.mark.parametrize("ids", [[], [1, 1], [1, 2], [3]])
    def test_the_file_lists_each_raid_and_external_defensive_once(self, defensive, ids):
        with pytest.raises(ConfigurationError, match="must list each raid and external defensive once"):
            parse_cooldown_specs(self._file(*({**self.ENTRY, "spell_id": i} for i in ids)), defensive)

    def test_a_bad_entry_fails(self, defensive):
        with pytest.raises(ConfigurationError, match="Schema validation failed"):
            parse_cooldown_specs(self._file({"spell_id": 1}), defensive)


class TestCooldownBuilds:
    @pytest.fixture
    def registries(self):
        return [parse_cooldowns(_cooldown_file("defensive"), "defensive")]

    def test_default_file_loads_against_the_cooldown_files(self):
        builds = load_cooldown_builds()
        assert builds.wow_build == "12.1.7.71401"
        ids = {c.spell_id for cat in ("defensive", "offensive", "utility") for c in load_cooldowns(cat).cooldowns}
        assert {s.spell_id for s in builds.spells} == ids
        assert [s.spell_id for s in builds.spells] == sorted(ids)

    def test_rallying_cry_is_taught_by_its_talent(self):
        """Hand-checked against SimC's trait_data.inc: node entry 112188 teaches Rallying Cry (97462)."""
        rally = load_cooldown_builds().get(97462)
        assert rally is not None
        assert (rally.name, rally.category, rally.class_name) == ("Rallying Cry", "defensive", "Warrior")
        assert (rally.cooldown_ms, rally.charges, rally.base_recovery_ms) == (180000, 1, 180000)
        assert rally.talents == [112188]
        assert rally.baseline_spec_ids is None

    def test_shield_wall_modifiers_are_hand_checked(self):
        """Defender's Aegis: one more charge and 60 s off; Anger Management's reduction is scripted."""
        wall = load_cooldown_builds().get(871)
        assert wall is not None
        by_source = {(m.spell_id, m.kind): m for m in wall.modifiers}
        aegis = by_source[(397103, "charges")]
        assert (aegis.source, aegis.node_entry, aegis.value, aegis.proc) == ("talent", 112174, 1, False)
        assert by_source[(397103, "charge_cooldown_flat_ms")].value == -60000
        anger = by_source[(152278, "other")]
        assert (anger.via, anger.proc) == ("description", True)

    def test_parse_checks_against_the_registries(self, registries):
        builds = parse_cooldown_builds(_builds(), registries)
        entry = builds.spells[0]
        assert entry.modifiers[0].value == -60000
        assert cooldown_builds_hash(builds) == cooldown_builds_hash(parse_cooldown_builds(_builds(), registries))

    def test_a_spell_in_no_cooldown_file_fails(self, registries):
        with pytest.raises(ConfigurationError, match="spell 900499 .* is in no cooldown file"):
            parse_cooldown_builds(_builds(spell_id=900499), registries)

    def test_a_spell_under_the_wrong_category_fails(self, registries):
        with pytest.raises(ConfigurationError, match="offensive here and in the defensive file"):
            parse_cooldown_builds(_builds(category="offensive"), registries)

    def test_duplicate_spells_fail(self, registries):
        data = _builds()
        data["spells"] = [*data["spells"], *data["spells"]]  # type: ignore[misc]
        with pytest.raises(ConfigurationError, match="duplicate spell_id 900401"):
            parse_cooldown_builds(data, registries)

    @pytest.mark.parametrize(
        ("change", "match"),
        [
            ({"node_entry": None}, "a talent names node_entry"),
            ({"source": "set"}, "a talent names node_entry, a set set_id and pieces"),
            ({"value": None}, "cooldown_flat_ms needs a value"),
            ({"kind": "other", "value": None}, "a other modifier is always a proc"),
            ({"via": "rumour"}, "via"),
        ],
        ids=["talent without node", "set without set", "exact without value", "other not proc", "unknown via"],
    )
    def test_bad_modifiers_fail(self, registries, change, match):
        data = _builds()
        data["spells"][0]["modifiers"][0].update(change)  # type: ignore[index]
        with pytest.raises(ConfigurationError, match=match):
            parse_cooldown_builds(data, registries)

    def test_load_reads_a_path(self, tmp_path, registries):
        path = tmp_path / "cooldown_builds.yaml"
        path.write_text(yaml.safe_dump(_builds()), encoding="utf-8")
        assert load_cooldown_builds(path, registries).spells[0].spell_id == 900401

    def test_base_recovery_follows_charges(self, registries):
        charged = parse_cooldown_builds(_builds(cooldown_ms=1500, charge_cooldown_ms=90000, charges=2), registries)
        assert charged.spells[0].base_recovery_ms == 90000
        missing = parse_cooldown_builds(
            _builds(cooldown_ms=None, charge_cooldown_ms=None, charges=None, hasted=None), registries
        )
        assert missing.spells[0].base_recovery_ms is None
