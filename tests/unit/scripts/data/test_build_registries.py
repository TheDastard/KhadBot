"""
tests/unit/scripts/data/test_build_registries.py

The registry review script's dispel-spell report over a small SimC spell table: candidates marked as in the list or
not, and each list entry's status against the game data (matched, name_differs, not_a_candidate, not_in_game_data).
No network.
"""

from __future__ import annotations

from helpers.scripts import load_script
from helpers.simc.tables import effect_row, spell_data, spell_row

from khadbot.simc import codes
from khadbot.simc.client_data import ClientData, parse_spells

script = load_script("data", "build_registries")

CLEANSE, PURIFY, SHIFT, RENAMED = 900071, 900072, 900073, 900074
ALLY = 21


def _data() -> ClientData:
    spells = [
        spell_row("Cleanse", CLEANSE, class_mask="0x00000002"),  # Paladin
        spell_row("Purify", PURIFY, class_mask="0x00000010"),  # Priest
        spell_row("Shift", SHIFT, class_mask="0x00000400"),  # Druid: no dispel effect
        spell_row("New Name", RENAMED, class_mask="0x00000010"),
    ]
    effects = [
        effect_row(1, CLEANSE, 0, codes.E_DISPEL, 0, misc=1, target_1=ALLY),
        effect_row(2, PURIFY, 0, codes.E_DISPEL, 0, misc=1, target_1=ALLY),
        effect_row(3, RENAMED, 0, codes.E_DISPEL, 0, misc=1, target_1=ALLY),
    ]
    spells_by_id, effects_by_spell = parse_spells(spell_data(spells, effects))
    return ClientData(build="12.0.0.1", spells=spells_by_id, effects=effects_by_spell, player_spells={})


def test_dispel_report_marks_candidates_and_checks_the_list(tmp_path):
    path = tmp_path / "dispel_spells.yaml"
    path.write_text(
        "spells:\n"
        f"  - {{spell_id: {CLEANSE}, name: Cleanse, verified: true}}\n"
        f"  - {{spell_id: {SHIFT}, name: Shift, verified: true}}\n"
        f"  - {{spell_id: {RENAMED}, name: Old Name}}\n"
        "  - {spell_id: 900099, name: Gone}\n",
        encoding="utf-8",
    )
    report = script.build_dispel_report(_data(), path, "c" * 40)
    assert report["source"]["wow_build"] == "12.0.0.1"
    assert {c["spell_id"]: c["in_registry"] for c in report["candidates"]} == {
        CLEANSE: True,
        PURIFY: False,
        RENAMED: True,
    }
    assert report["candidates"][0]["evidence"] == [f"{CLEANSE}#0 E_DISPEL T_UNIT_TARGET_ALLY"]
    assert [(r["spell_id"], r["status"]) for r in report["registry_check"]] == [
        (CLEANSE, "matched"),
        (SHIFT, "not_a_candidate"),
        (RENAMED, "name_differs"),
        (900099, "not_in_game_data"),
    ]
    assert report["registry_check"][2]["game_name"] == "New Name"
    summary = script._dispel_summary(report)
    assert summary.splitlines()[0] == "dispel spells: 3 candidates, 1 not in the list"
    assert f"{SHIFT} Shift: not_a_candidate" in summary
