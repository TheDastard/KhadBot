"""
tests/unit/scripts/data/test_spell_shapes.py

The spell shape report follows a logged ability to the spell that states its cone.
"""

from __future__ import annotations

from pathlib import Path

from helpers.scripts import load_script

script = load_script("data", "spell_shapes")

TABLES = {
    "SpellName": "ID,Name_lang\n1,Cast\n2,Cone\n3,Stream\n4,Burst\n5,Marks\n",
    "SpellRadius": "ID,Radius\n7,30\n8,6\n9,8\n",
    "SpellTargetRestrictions": "ID,DifficultyID,ConeDegrees,Width,SpellID\n1,0,60,0,2\n2,0,0,8,3\n",
    "SpellEffect": (
        "ID,DifficultyID,EffectIndex,Effect,EffectAura,EffectTriggerSpell,EffectRadiusIndex_0,EffectRadiusIndex_1,SpellID\n"
        "1,0,0,3,0,2,0,0,1\n"
        "2,0,0,3,0,1,7,7,2\n"  # triggers its caster back: the chain must still end
        "3,0,0,2,0,0,0,0,4\n"
        "4,0,0,3,0,4,8,8,5\n"  # what triggers the logged burst states its size, larger on Mythic
        "5,16,0,3,0,4,9,9,5\n"
        "6,17,0,3,0,4,7,7,5\n"  # Raid Finder is no difficulty the files cover
    ),
}


def reported(tmp_path: Path, ability: int, names: list[str]) -> list[str]:
    for table, text in TABLES.items():
        (tmp_path / f"{table}.csv").write_text(text, encoding="utf-8")
    (tmp_path / "1-boss.yaml").write_text(
        f"mechanics:\n  - {{name: Sweep, ability_ids: [{ability}]}}\n", encoding="utf-8"
    )
    return script.report(script.Spells(tmp_path), tmp_path, names)


def test_a_triggered_cone_and_a_named_line_are_reported(tmp_path: Path) -> None:
    lines = reported(tmp_path, 1, ["Stream"])
    assert lines == ["1-boss: Sweep 2 via 1: cone=60 radius=30", "Stream 3: width=8"]


def test_a_size_that_differs_by_difficulty_is_found_on_the_spell_that_triggers_the_hit(tmp_path: Path) -> None:
    assert reported(tmp_path, 4, []) == [
        "1-boss: Sweep 5 triggers 4: normal radius=6, heroic radius=6, mythic radius=8"
    ]
