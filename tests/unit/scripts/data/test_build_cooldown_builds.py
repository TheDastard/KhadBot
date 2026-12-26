"""
tests/unit/scripts/data/test_build_cooldown_builds.py

The cooldown-builds generator over small SimC tables: base values, the talents that teach a spell or replace it,
baseline specs, modifiers from a cast variant, how far spells reach and what changes it, sorted output that the loader
reads back, and the headers. No network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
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

from khadbot.encounter.config_files import (
    ReplayUtility,
    load_cooldown_builds,
    load_cooldown_specs,
    load_spell_reach,
    parse_cooldowns,
    parse_replay_utility,
    parse_spell_reach,
    reach_values,
)
from khadbot.errors import ConfigurationError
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


# ---------------------------------------------------------------------------
# Reach
# ---------------------------------------------------------------------------

LINK, FIRST, SECOND, LEAP = 900011, 900012, 900013, 900014


def _utility(**more) -> ReplayUtility:
    link = {"spell_id": LINK, "name": "Link", "class": "Shaman", "find": "caster", "source": "made up"}
    link |= {"radii_yd": [13.2, 11.5, 10], "stands_s": [8, 6], **more}
    return parse_replay_utility({"placed": [link], "grips": [{"spell_id": LEAP, "name": "Leap", "moves": "ally"}]})


def _reach(root: Path) -> dict:
    root = _tables(root)  # rewritten below
    flags = (8, 0, 0, 0)

    def talent(effect: int, spell: int, aura: int, what: int, base: float) -> str:
        return effect_row(effect, spell, effect, codes.E_APPLY_AURA, aura, base=base, misc=what, class_flags=flags)

    spells = [
        spell_row("Link", LINK, duration=6000, range_yd=40, family=11, class_flags=flags, class_mask="0x40"),
        spell_row("First", FIRST, family=11),
        spell_row("Second", SECOND, family=11),
        spell_row("Leap", LEAP, range_yd=30, class_mask="0x40"),
        spell_row("Wall", WALL, duration=8000, class_mask="0x1"),
    ]
    effects = [
        effect_row(1, LINK, 0, codes.E_APPLY_AURA, codes.A_DUMMY, radius=(10, 10)),
        talent(2, FIRST, codes.A_ADD_PCT_MODIFIER, codes.P_RADIUS, 15),
        talent(3, SECOND, codes.A_ADD_PCT_MODIFIER, codes.P_RADIUS, 15),
        talent(4, SECOND, codes.A_ADD_FLAT_MODIFIER, codes.P_DURATION, 2000),
    ]
    (root / "sc_spell_data.inc").write_text(spell_data(spells, effects))
    (root / "trait_data.inc").write_text(
        traits(
            [
                trait_row(7, LINK, node_entry=1),
                trait_row(7, FIRST, node_entry=2),
                trait_row(7, SECOND, 264, node_entry=3),
                trait_row(7, LEAP, 262, node_entry=4),
            ]
        )
    )
    (root / "class_spells.inc").write_text(class_spells([]))
    (root / "item_set_bonus.inc").write_text(set_bonuses([]))
    return script.build_reach(load_client_data(root), _utility(), _registries()[0], COMMIT)


def test_reach_file_has_each_size_and_time_talents_give(tmp_path: Path) -> None:
    file = _reach(tmp_path / "simc")
    # The replay's own spells and the raid and external defensives, but no personal one.
    assert [s["spell_id"] for s in file["spells"]] == [WALL, LINK, LEAP]
    link = parse_spell_reach(file, _utility()).get(LINK)
    assert link is not None
    assert (link.range_yd, link.duration_ms, link.radius_yd, link.area_spell_id) == (40, 6000, 10, LINK)
    assert [(m.node_entry, m.kind, m.value) for m in link.modifiers] == [
        (2, "radius_pct", 15),
        (3, "duration_flat_ms", 2000),
        (3, "radius_pct", 15),
    ]
    assert reach_values(link, "radius") == [10, 11.5, 13.2]
    assert reach_values(link, "duration") == [6000, 8000]


def test_reach_file_says_which_spells_tell_a_spec(tmp_path: Path) -> None:
    # Only for the class whose placed spell a spec's talent changes.
    assert _reach(tmp_path / "simc")["spec_spells"] == [
        {"class": "Shaman", "spec_ids": [262], "spell_ids": [LEAP]},
        {"class": "Shaman", "spec_ids": [264], "spell_ids": [SECOND]},
    ]


def test_reach_file_loads_back_and_must_match_the_replays_list(tmp_path: Path) -> None:
    file = _reach(tmp_path / "simc")
    out = tmp_path / "spell_reach.yaml"
    out.write_text(script.reach_header(COMMIT, "12.1.7.71401") + yaml.safe_dump(file, sort_keys=False))
    assert [s.spell_id for s in load_spell_reach(out, _utility()).spells] == [WALL, LINK, LEAP]
    with pytest.raises(ConfigurationError, match="as its radius"):
        parse_spell_reach(file, _utility(radii_yd=[10]))
    with pytest.raises(ConfigurationError, match="as its duration"):
        parse_spell_reach(file, _utility(stands_s=[6]))
    with pytest.raises(ConfigurationError, match="is missing; regenerate it"):
        parse_spell_reach({**file, "spells": []}, _utility())
