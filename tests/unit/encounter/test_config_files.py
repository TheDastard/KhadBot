"""
tests/unit/encounter/test_config_files.py

Cooldown registry, friendly-damage registry and encounter file loading, validation and hashing.
Every validation rule has a failing case.
"""

from __future__ import annotations

import copy
import os
from typing import Any, ClassVar

import pytest
import yaml
from helpers.encounter.synth import (
    SYNTH_DEFENSIVE_COOLDOWNS_FILE,
    SYNTH_ENCOUNTER_FILE,
    SYNTH_ENCOUNTER_ID,
    SYNTH_ENCOUNTER_RELPATH,
    SYNTH_FRIENDLY_DAMAGE,
    SYNTH_OFFENSIVE_COOLDOWNS_FILE,
    SYNTH_UTILITY_COOLDOWNS_FILE,
    install_synth_encounter,
)

from khadbot.encounter import config_files
from khadbot.encounter.config_files import (
    DEFAULT_DEFENSIVE_COOLDOWNS_PATH,
    DEFAULT_DISPEL_SPELLS_PATH,
    DEFAULT_ENCOUNTER_ROOT,
    DEFAULT_FRIENDLY_DAMAGE_PATH,
    MECHANIC_FIX_MAX_CHARS,
    EncounterFile,
    check_cooldown_ids,
    clear_config_cache,
    cooldown_builds_hash,
    cooldowns_hash,
    encfile_hash,
    encounter_relpath,
    fetch_filter_inputs,
    friendly_damage_hash,
    load_all_encounters,
    load_cooldown_builds,
    load_cooldown_specs,
    load_cooldowns,
    load_dispel_spells,
    load_encounter,
    load_encounter_file,
    load_encounter_view,
    load_friendly_damage,
    parse_cooldown_builds,
    parse_cooldown_specs,
    parse_cooldowns,
    parse_dispel_spells,
    parse_encounter,
    parse_friendly_damage,
    slugify,
)
from khadbot.errors import ConfigurationError


@pytest.fixture
def enc_data() -> dict:
    return yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def reg_data() -> dict:
    return yaml.safe_load(SYNTH_DEFENSIVE_COOLDOWNS_FILE.read_text(encoding="utf-8"))


# ===========================================================================
# Registry
# ===========================================================================


def _cooldown_file(category: str, **entry: object) -> dict[str, object]:
    return {
        "category": category,
        "cooldowns": [{"spell_id": 900401, "name": "X", "class": "Mage", "target": "raid", **entry}],
    }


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
# Dispel spells
# ===========================================================================


class TestDispelSpells:
    def test_default_list_loads(self):
        spells = load_dispel_spells()
        assert DEFAULT_DISPEL_SPELLS_PATH.exists()
        # The spells the recorded nights' Dispels rows name are verified; client-data proposals are not yet.
        assert {s.spell_id for s in spells.spells if s.verified} == {2782, 5487, 213644, 360823, 383015}
        assert {527, 4987, 77130} <= set(spells.spell_ids())  # Purify, Cleanse, Purify Spirit
        assert {768, 783, 5487, 24858, 197625} <= set(spells.spell_ids())  # the druid forms

    def test_verified_defaults_to_false(self):
        spells = parse_dispel_spells({"spells": [{"spell_id": 1, "name": "X"}]})
        assert spells.spells[0].verified is False
        assert spells.spell_ids() == [1]

    def test_duplicate_spell_id(self):
        data = {"spells": [{"spell_id": 1, "name": "X"}, {"spell_id": 1, "name": "Y"}]}
        with pytest.raises(ConfigurationError, match="duplicate spell_id 1"):
            parse_dispel_spells(data)

    @pytest.mark.parametrize(
        "entry",
        [
            {"spell_id": "x", "name": "X"},
            {"name": "X"},
            {"spell_id": 1},
            {"spell_id": 1, "name": "X", "class": "Priest"},  # unknown key
        ],
    )
    def test_invalid_entry(self, entry):
        with pytest.raises(ConfigurationError, match="dispel spell list"):
            parse_dispel_spells({"spells": [entry]})

    def test_yaml_error(self, tmp_path):
        bad = tmp_path / "dispel_spells.yaml"
        bad.write_text("spells: [\n", encoding="utf-8")
        with pytest.raises(ConfigurationError, match="YAML parse error"):
            load_dispel_spells(bad)


# ===========================================================================
# Friendly-damage registry
# ===========================================================================


class TestFriendlyDamageRegistry:
    def test_default_registry_loads(self):
        reg = load_friendly_damage()
        assert DEFAULT_FRIENDLY_DAMAGE_PATH.exists()
        assert reg.get(98021).class_name == "redistribution"  # Spirit Link
        assert reg.get(32409).class_name == "self_inflicted"  # Shadow Word: Death
        assert reg.get(1292299).class_name == "involuntary"  # Seriously Sharp Seashell, a trinket proc
        assert reg.get(1309786).class_name == "delayed_boss"  # Refraction
        assert [reg.get(i).origin for i in (361029, 1287955, 1292299)] == ["class", "borrowed_power", "item"]
        # Entries from the recorded nights are verified; those proposed from game data are not yet.
        from_data = {124255, 324393, 67481, 87023}  # Stagger x2, Roar of Sacrifice, Cauterize
        assert {e.ability_id for e in reg.abilities if not e.verified} == from_data
        assert [reg.get(i).class_name for i in sorted(from_data)] == [
            "redistribution", "delayed_boss", "delayed_boss", "delayed_boss"
        ]  # fmt: skip
        assert reg.get(1) is None

    def test_synth_registry(self):
        reg = parse_friendly_damage(SYNTH_FRIENDLY_DAMAGE)
        assert reg.ability_ids() == [901001, 901002]
        assert reg.ability_ids(["self_inflicted"]) == [901001]
        assert reg.ability_ids(["delayed_boss"]) == []
        assert not reg.get(901002).verified

    def test_verified_defaults_to_false(self):
        reg = parse_friendly_damage({"abilities": [{"ability_id": 1, "name": "X", "class": "redistribution"}]})
        assert reg.abilities[0].verified is False
        assert reg.abilities[0].origin is None

    def test_duplicate_ability_id(self):
        data = copy.deepcopy(SYNTH_FRIENDLY_DAMAGE)
        data["abilities"].append({**data["abilities"][0], "class": "delayed_boss"})
        with pytest.raises(ConfigurationError, match="duplicate ability_id 901001"):
            parse_friendly_damage(data)

    @pytest.mark.parametrize(
        "change",
        [
            {"class": "boss"},  # not a class
            {"class": None},
            {"origin": "season"},  # not an origin
            {"kind": "self_inflicted"},  # unknown key
        ],
    )
    def test_invalid_entry(self, change):
        data = copy.deepcopy(SYNTH_FRIENDLY_DAMAGE)
        data["abilities"][0].update(change)
        with pytest.raises(ConfigurationError, match="friendly-damage registry"):
            parse_friendly_damage(data)

    def test_missing_class(self):
        data = copy.deepcopy(SYNTH_FRIENDLY_DAMAGE)
        del data["abilities"][0]["class"]
        with pytest.raises(ConfigurationError):
            parse_friendly_damage(data)

    def test_yaml_error(self, tmp_path):
        bad = tmp_path / "friendly_damage.yaml"
        bad.write_text("abilities: [\n", encoding="utf-8")
        with pytest.raises(ConfigurationError, match="YAML parse error"):
            load_friendly_damage(bad)

    def test_hash_changes_with_content(self):
        a = parse_friendly_damage(SYNTH_FRIENDLY_DAMAGE)
        data = copy.deepcopy(SYNTH_FRIENDLY_DAMAGE)
        data["abilities"][1]["verified"] = True
        assert friendly_damage_hash(a) == friendly_damage_hash(parse_friendly_damage(SYNTH_FRIENDLY_DAMAGE))
        assert friendly_damage_hash(a) != friendly_damage_hash(parse_friendly_damage(data))
        assert len(friendly_damage_hash(a)) == 12

    def test_no_encounter_file_ignores_a_registry_ability(self):
        # Player damage is classified in one place: the registry, not encounter files' ignored_abilities.
        reg_ids = set(load_friendly_damage().ability_ids())
        for enc in load_all_encounters().values():
            assert not reg_ids & {a.ability_id for a in enc.ignored_abilities}, enc.name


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


# ===========================================================================
# Load cache
# ===========================================================================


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


class TestLoadCache:
    @pytest.fixture(autouse=True)
    def _fresh_cache(self):
        clear_config_cache()
        yield
        clear_config_cache()

    @staticmethod
    def _write(path, data) -> None:
        path.write_text(yaml.safe_dump(data), encoding="utf-8")

    @staticmethod
    def _count_reads(monkeypatch) -> list[int]:
        calls: list[int] = []
        real = config_files._read_yaml

        def counting(path):
            calls.append(1)
            return real(path)

        monkeypatch.setattr(config_files, "_read_yaml", counting)
        return calls

    def test_unchanged_file_is_parsed_once_and_shared(self, tmp_path, reg_data, monkeypatch):
        calls = self._count_reads(monkeypatch)
        path = tmp_path / "defensive.yaml"
        self._write(path, reg_data)
        first = load_cooldowns("defensive", path)
        assert load_cooldowns("defensive", path) is first
        assert len(calls) == 1

    def test_each_loader_caches(self, tmp_path, monkeypatch):
        calls = self._count_reads(monkeypatch)
        friendly = tmp_path / "friendly.yaml"
        self._write(friendly, SYNTH_FRIENDLY_DAMAGE)
        enc_path = install_synth_encounter(tmp_path)
        assert load_friendly_damage(friendly) is load_friendly_damage(friendly)
        assert load_encounter_file(enc_path) is load_encounter_file(enc_path)
        assert load_encounter(SYNTH_ENCOUNTER_ID, tmp_path) is load_encounter(SYNTH_ENCOUNTER_ID, tmp_path)
        assert len(calls) == 2

    def test_edit_with_a_new_size_is_seen(self, tmp_path, reg_data):
        path = tmp_path / "defensive.yaml"
        self._write(path, reg_data)
        before = load_cooldowns("defensive", path)
        edited = copy.deepcopy(reg_data)
        edited["cooldowns"].append({"spell_id": 987654, "name": "Added", "class": "Priest", "target": "raid"})
        self._write(path, edited)
        after = load_cooldowns("defensive", path)
        assert after is not before
        assert after.get(987654) is not None and before.get(987654) is None

    def test_edit_with_the_same_size_is_seen_through_the_mtime(self, tmp_path, reg_data):
        path = tmp_path / "defensive.yaml"
        reg_data["cooldowns"][0]["name"] = "Aaaa"
        self._write(path, reg_data)
        before = load_cooldowns("defensive", path)
        stat = path.stat()
        reg_data["cooldowns"][0]["name"] = "Bbbb"
        self._write(path, reg_data)
        assert path.stat().st_size == stat.st_size
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        assert load_cooldowns("defensive", path).cooldowns[0].name == "Bbbb"
        assert before.cooldowns[0].name == "Aaaa"

    def test_an_invalid_version_is_not_cached(self, tmp_path, reg_data):
        path = tmp_path / "defensive.yaml"
        self._write(path, reg_data)
        good = load_cooldowns("defensive", path)
        path.write_text("category: defensive\ncooldowns: [unclosed", encoding="utf-8")
        with pytest.raises(ConfigurationError, match="YAML parse error"):
            load_cooldowns("defensive", path)
        bad = copy.deepcopy(reg_data)
        bad["cooldowns"][0]["bogus"] = 1
        self._write(path, bad)
        with pytest.raises(ConfigurationError, match="Schema validation failed"):
            load_cooldowns("defensive", path)
        with pytest.raises(ConfigurationError, match="Schema validation failed"):
            load_cooldowns("defensive", path)  # still raising, not served from the cache
        self._write(path, reg_data)
        os.utime(path, ns=(0, path.stat().st_mtime_ns + 7_000_000_000))
        fixed = load_cooldowns("defensive", path)
        assert fixed == good

    def test_a_missing_file_raises_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_cooldowns("defensive", tmp_path / "missing.yaml")
        with pytest.raises(FileNotFoundError):
            load_friendly_damage(tmp_path / "missing.yaml")
        with pytest.raises(FileNotFoundError):
            load_encounter_file(tmp_path / "missing.yaml")

    def test_clear_config_cache_forces_a_reparse(self, tmp_path, reg_data, monkeypatch):
        calls = self._count_reads(monkeypatch)
        path = tmp_path / "defensive.yaml"
        self._write(path, reg_data)
        first = load_cooldowns("defensive", path)
        clear_config_cache()
        second = load_cooldowns("defensive", path)
        assert second is not first and second == first
        assert len(calls) == 2

    def test_the_category_is_still_checked_after_a_good_load(self, tmp_path, reg_data):
        path = tmp_path / "defensive.yaml"
        self._write(path, reg_data)
        load_cooldowns("defensive", path)
        with pytest.raises(ConfigurationError, match="is a defensive cooldown file, expected offensive"):
            load_cooldowns("offensive", path)
        assert load_cooldowns("defensive", path).category == "defensive"

    @pytest.mark.skipif(not yaml.__with_libyaml__, reason="PyYAML was built without libyaml")
    def test_the_c_loader_is_used_when_available(self):
        assert config_files._SAFE_LOADER is yaml.CSafeLoader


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


# ---------------------------------------------------------------------------
# Seasons registry
# ---------------------------------------------------------------------------

_SEASON = {
    "expansion": "Testland",
    "name": "Season 9",
    "zone_id": 12,
    "raids": [{"name": "The Lair", "kind": "lair", "encounters": [31]}],
}


def test_the_committed_seasons_registry_loads_and_the_encounter_loader_skips_it():
    seasons = config_files.load_seasons()
    assert seasons.seasons and all(s.raids for s in seasons.seasons)
    assert config_files.load_all_encounters()  # seasons.yaml sits at the root, where no encounter file may


def test_a_root_without_a_seasons_file_has_no_seasons(tmp_path):
    assert config_files.load_seasons(tmp_path).seasons == []


def test_seasons_of_different_expansions_may_share_a_name():
    other = {**_SEASON, "expansion": "Nextland", "zone_id": 13, "raids": [{"name": "Main", "encounters": [41]}]}
    seasons = config_files.parse_seasons({"seasons": [_SEASON, other]}).seasons
    assert [(s.expansion, s.name) for s in seasons] == [("Testland", "Season 9"), ("Nextland", "Season 9")]


def test_a_raid_kind_defaults_to_raid():
    raid = {"name": "Main", "encounters": [1]}
    season = config_files.parse_seasons({"seasons": [{**_SEASON, "raids": [raid]}]}).seasons[0]
    assert season.raids[0].kind == "raid"


@pytest.mark.parametrize(
    ("seasons", "problem"),
    [
        ([_SEASON, {**_SEASON, "name": "Season 10"}], "zone_id listed more than once: 12"),
        ([_SEASON, {**_SEASON, "zone_id": 13}], "season listed more than once: Testland: Season 9"),
        (
            [{**_SEASON, "raids": [*_SEASON["raids"], {"name": "Main", "encounters": [31]}]}],
            "encounter listed more than once: 31",
        ),
        ([{**_SEASON, "raids": [{"name": "Main", "encounters": []}]}], "at least 1 item"),
        ([{**_SEASON, "raids": [{"name": "Main", "kind": "dungeon", "encounters": [1]}]}], "'raid' or 'lair'"),
        ([{**_SEASON, "extra": 1}], "Extra inputs are not permitted"),
        ([{k: v for k, v in _SEASON.items() if k != "expansion"}], "expansion"),
    ],
)
def test_a_bad_seasons_registry_fails_at_load(tmp_path, seasons, problem):
    (tmp_path / "seasons.yaml").write_text(yaml.safe_dump({"seasons": seasons}), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=problem):
        config_files.load_seasons(tmp_path)
