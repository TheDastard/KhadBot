"""
tests/unit/scripts/data/test_spell_shapes.py

The spell shape report follows a logged ability to the spell that states its cone.
"""

from __future__ import annotations

from pathlib import Path

from helpers.scripts import load_script

script = load_script("data", "spell_shapes")

TABLES = {
    "SpellName": "ID,Name_lang\n1,Cast\n2,Cone\n3,Stream\n",
    "SpellRadius": "ID,Radius\n7,30\n",
    "SpellTargetRestrictions": "ID,ConeDegrees,Width,SpellID\n1,60,0,2\n2,0,8,3\n",
    "SpellEffect": (
        "ID,Effect,EffectAura,EffectTriggerSpell,EffectRadiusIndex_0,EffectRadiusIndex_1,SpellID\n"
        "1,3,0,2,0,0,1\n"
        "2,3,0,1,7,7,2\n"  # triggers its caster back: the chain must still end
    ),
}


def test_a_triggered_cone_and_a_named_line_are_reported(tmp_path: Path) -> None:
    for table, text in TABLES.items():
        (tmp_path / f"{table}.csv").write_text(text, encoding="utf-8")
    (tmp_path / "1-boss.yaml").write_text("mechanics:\n  - {name: Sweep, ability_ids: [1]}\n", encoding="utf-8")

    lines = script.report(script.Spells(tmp_path), tmp_path, ["Stream"])

    assert lines == ["1-boss: Sweep 2 via 1: cone=60 radius=30", "Stream 3: width=8"]
