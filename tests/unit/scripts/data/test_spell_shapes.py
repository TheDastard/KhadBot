"""
tests/unit/scripts/data/test_spell_shapes.py

The spell shape report follows a logged ability to the spell that states its cone, takes names from either spell table,
and runs as a command with the game's reader replaced. No game or network.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers.scripts import load_script

script = load_script("data", "spell_shapes")

TABLES = {
    "Spell": "ID,Name_lang\n1,Cast\n2,Cone\n3,Stream\n4,Burst\n5,Marks\n",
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


# The live build's layout: Spell has no names, SpellName holds them.
SPLIT_NAMES = {**TABLES, "Spell": "ID\n1\n2\n3\n4\n5\n", "SpellName": TABLES["Spell"]}


def _write(folder: Path, ability: int, tables: dict[str, str]) -> None:
    for table, text in tables.items():
        (folder / f"{table}.csv").write_text(text, encoding="utf-8")
    (folder / "1-boss.yaml").write_text(
        f"mechanics:\n  - {{name: Sweep, ability_ids: [{ability}]}}\n", encoding="utf-8"
    )


def reported(tmp_path: Path, ability: int, names: list[str], tables: dict[str, str] = TABLES) -> list[str]:
    _write(tmp_path, ability, tables)
    return script.report(script.Spells(tmp_path), tmp_path, names)


def test_a_triggered_cone_and_a_named_line_are_reported(tmp_path: Path) -> None:
    lines = reported(tmp_path, 1, ["Stream"])
    assert lines == ["1-boss: Sweep 2 via 1: cone=60 radius=30", "Stream 3: width=8"]


def test_a_size_that_differs_by_difficulty_is_found_on_the_spell_that_triggers_the_hit(tmp_path: Path) -> None:
    assert reported(tmp_path, 4, []) == [
        "1-boss: Sweep 5 triggers 4: normal radius=6, heroic radius=6, mythic radius=8"
    ]


def test_names_come_from_spell_name_when_spell_has_none(tmp_path: Path) -> None:
    assert reported(tmp_path, 1, ["Stream"], SPLIT_NAMES)[-1] == "Stream 3: width=8"


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tables", "product", "second_read"),
    [(TABLES, "wowxptr", []), (SPLIT_NAMES, "wow", [(["SpellName"], "wow", "12.1.7.1")])],
)
def test_main_reads_the_products_tables_and_prints_the_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tables: dict[str, str],
    product: str,
    second_read: list[tuple],
) -> None:
    _write(tmp_path, 1, tables)
    calls: list[tuple] = []

    def export_tables(names, *, product="wow", build=None):
        calls.append((list(names), product, build))
        return SimpleNamespace(build="12.1.7.1", raw=tmp_path)

    monkeypatch.setattr(script, "export_tables", export_tables)

    assert script.main([str(tmp_path), "--product", product, "--name", "Stream"]) == 0
    assert calls == [(list(script.TABLES), product, None), *second_read]
    assert capsys.readouterr().out == "1-boss: Sweep 2 via 1: cone=60 radius=30\nStream 3: width=8\n"


def test_main_says_why_the_game_could_not_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def export_tables(names, *, product="wow", build=None):
        raise script.ClientDataError(f"{product} is not installed")

    monkeypatch.setattr(script, "export_tables", export_tables)

    assert script.main([str(tmp_path)]) == 1
    assert "wow is not installed" in capsys.readouterr().err
