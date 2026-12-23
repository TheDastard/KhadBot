"""
tests/unit/scripts/data/test_build_cooldown_builds.py

The cooldown-builds generator over small SimC tables: base values, the talents that teach a spell or replace it,
baseline specs, modifiers from a cast variant, sorted output that the loader reads back, and the header. No
network.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from helpers.scripts import load_script
from helpers.simc.tables import (
    class_spells,
    effect_row,
    set_bonuses,
    spec_spells,
    spell_data,
    spell_row,
    trait_row,
    traits,
    write_tables,
)

from khadbot.encounter.config_files import load_cooldown_builds, load_cooldown_specs, parse_cooldowns
from khadbot.simc import codes
from khadbot.simc.client_data import load_client_data

script = load_script("data", "build_cooldown_builds")

WALL, CAST, SHORTER, SET_SPELL, OTHER, REPLACER = 900001, 900002, 900003, 900004, 900005, 900006
COMMIT = "c" * 40


def _registries() -> list:
    wall = {"spell_id": WALL, "name": "Wall", "class": "Warrior", "target": "raid", "cast_spell_ids": [CAST]}
    other = {"spell_id": OTHER, "name": "Other", "class": "Warrior", "target": "personal"}
    return [
        parse_cooldowns({"category": "defensive", "cooldowns": [wall, other]}, "defensive"),
        parse_cooldowns({"category": "offensive", "cooldowns": []}, "offensive"),
        parse_cooldowns({"category": "utility", "cooldowns": []}, "utility"),
    ]


def _tables(root: Path) -> Path:
    flags = (8, 0, 0, 0)
    spells = [
        spell_row("Wall", WALL, cooldown=180000, family=4, class_flags=flags, class_mask="0x1"),
        spell_row("Wall", CAST, family=4, class_flags=(16, 0, 0, 0), class_mask="0x1"),
        spell_row("Shorter", SHORTER, family=4),
        spell_row("Set Bonus", SET_SPELL, family=4),
        spell_row("Other", OTHER, charges=2, charge_cd=30000, cooldown=1000, class_mask="0x1"),
        spell_row("Replacer", REPLACER, class_mask="0x1"),
    ]
    cd = codes.P_COOLDOWN
    effects = [
        effect_row(
            1, SHORTER, 0, codes.E_APPLY_AURA, codes.A_ADD_FLAT_MODIFIER, base=-60000, misc=cd, class_flags=flags
        ),
        # The set bonus touches only the cast variant.
        effect_row(
            2, SET_SPELL, 0, codes.E_APPLY_AURA, codes.A_ADD_PCT_MODIFIER, base=-10, misc=cd, class_flags=(16, 0, 0, 0)
        ),
        # The cast variant's own effect: an entry's own IDs are never its modifiers.
        effect_row(3, CAST, 0, codes.E_DUMMY, 0, class_flags=flags),
    ]
    write_tables(root, [], build="12.1.7.71401")
    (root / "sc_spell_data.inc").write_text(spell_data(spells, effects))
    (root / "trait_data.inc").write_text(
        traits(
            [
                trait_row(1, WALL, node_entry=112188),
                trait_row(1, SHORTER, 73, node_entry=1001),
                trait_row(1, REPLACER, node_entry=1002, replaces=OTHER),
            ]
        )
    )
    (root / "class_spells.inc").write_text(class_spells([(1, 0, OTHER)]))
    (root / "specialization_spells.inc").write_text(spec_spells())
    (root / "item_set_bonus.inc").write_text(set_bonuses([(1879, 4, 1, 73, SET_SPELL)]))
    return root


def test_file_rows(tmp_path: Path) -> None:
    data = load_client_data(_tables(tmp_path / "simc"))
    file = script.build_file(data, _registries(), COMMIT)
    assert (file["simc_commit"], file["wow_build"]) == (COMMIT, "12.1.7.71401")
    wall, other = file["spells"]
    assert {k: wall[k] for k in ("spell_id", "category", "class", "cooldown_ms", "charge_cooldown_ms", "charges")} == {
        "spell_id": WALL,
        "category": "defensive",
        "class": "Warrior",
        "cooldown_ms": 180000,
        "charge_cooldown_ms": 0,
        "charges": 1,
    }
    assert (wall["hasted"], wall["talents"], wall["replaced_by"], wall["baseline_spec_ids"]) == (
        False,
        [112188],
        [],
        None,
    )
    assert wall["modifiers"] == [
        {
            "spell_id": SHORTER,
            "name": "Shorter",
            "source": "talent",
            "node_entry": 1001,
            "spec_ids": [73],
            "via": "family",
            "kind": "cooldown_flat_ms",
            "value": -60000,
            "proc": False,
        },
        {
            "spell_id": SET_SPELL,
            "name": "Set Bonus",
            "source": "set",
            "set_id": 1879,
            "pieces": 4,
            "spec_ids": [73],
            "via": "family",
            "kind": "cooldown_pct",
            "value": -10,
            "proc": False,
        },
    ]
    assert (other["charges"], other["charge_cooldown_ms"], other["baseline_spec_ids"]) == (2, 30000, [])
    assert other["replaced_by"] == [1002]


def test_written_file_loads_back(tmp_path: Path) -> None:
    data = load_client_data(_tables(tmp_path / "simc"))
    file = script.build_file(data, _registries(), COMMIT)
    out = tmp_path / "cooldown_builds.yaml"
    out.write_text(script.header(COMMIT, data.build) + yaml.safe_dump(file, sort_keys=False), encoding="utf-8")
    builds = load_cooldown_builds(out, _registries())
    assert [s.spell_id for s in builds.spells] == [WALL, OTHER]
    assert out.read_text(encoding="utf-8").splitlines()[1].endswith(f"--fetch {COMMIT}")


def test_summary_counts(tmp_path: Path) -> None:
    data = load_client_data(_tables(tmp_path / "simc"))
    file = script.build_file(data, _registries(), COMMIT)
    assert script.summary(file) == "2 spells (0 not in the data), 2 modifiers: 2 static, 0 proc"


def test_specs_file_lists_who_can_have_each_raid_and_external_defensive(tmp_path: Path) -> None:
    data = load_client_data(_tables(tmp_path / "simc"))
    entry = {"class": "Warrior", "target": "raid"}
    defensive = parse_cooldowns(
        {
            "category": "defensive",
            "cooldowns": [
                {**entry, "spell_id": SHORTER, "name": "One Spec"},
                {**entry, "spell_id": WALL, "name": "Every Spec"},
                {**entry, "spell_id": SET_SPELL, "name": "Not A Player Spell"},
                {**entry, "spell_id": REPLACER, "name": "Another Class", "class": "Mage"},
                {**entry, "spell_id": OTHER, "name": "Variant Missing", "cast_spell_ids": [CAST]},
                {**entry, "spell_id": 900099, "name": "Personal", "target": "personal"},
            ],
        },
        "defensive",
    )
    file = script.build_specs(data, defensive, COMMIT)
    assert {s["name"]: s["spec_ids"] for s in file["spells"]} == {
        "One Spec": [73],
        "Every Spec": [],
        "Not A Player Spell": None,
        "Another Class": None,
        "Variant Missing": None,
    }
    out = tmp_path / "cooldown_specs.yaml"
    out.write_text(script.specs_header(COMMIT, data.build) + yaml.safe_dump(file, sort_keys=False), encoding="utf-8")
    assert load_cooldown_specs(out, defensive).by_spell()[SHORTER] == [73]
