"""
tests/unit/encounter/config_files/test_registries.py

The dispel-spell, friendly-damage and seasons registries.
"""

from __future__ import annotations

import copy

import pytest
import yaml
from helpers.encounter.synth import SYNTH_FRIENDLY_DAMAGE

from khadbot.encounter import config_files
from khadbot.encounter.config_files import (
    DEFAULT_DISPEL_SPELLS_PATH,
    DEFAULT_FRIENDLY_DAMAGE_PATH,
    friendly_damage_hash,
    load_all_encounters,
    load_dispel_spells,
    load_friendly_damage,
    parse_dispel_spells,
    parse_friendly_damage,
)
from khadbot.errors import ConfigurationError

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
