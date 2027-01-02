"""
tests/unit/scripts/data/test_dump_journal.py

The journal dump over a tiny set of tables shaped like the game's: section tree, difficulties, icon flags, spell links
resolved, the index, names from either spell table, and the command with the game's reader replaced. No game or
network; reading the game is ``client_data.py``'s (``test_client_reader.py``).
"""

from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers.scripts import load_script

script = load_script("data", "dump_journal")


def _table(raw: Path, name: str, rows: list[dict[str, str]]) -> None:
    with (raw / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def _section(sid: str, title: str, spell: str, child: str = "0", sibling: str = "0", icons: str = "0") -> dict:
    return {
        "ID": sid, "Title_lang": title, "BodyText_lang": "", "JournalEncounterID": "10", "SpellID": spell,
        "FirstChildSectionID": child, "NextSiblingSectionID": sibling, "Type": "3", "IconFlags": icons, "Flags": "0",
    }  # fmt: skip


def _raw(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    _table(raw, "JournalInstance", [{"ID": "5", "Name_lang": "Test Raid"}, {"ID": "6", "Name_lang": "Empty"}])
    _table(raw, "JournalEncounter", [{
        "ID": "10", "Name_lang": "Big Boss", "Description_lang": "A boss.", "JournalInstanceID": "5",
        "OrderIndex": "0", "DungeonEncounterID": "3100", "FirstSectionID": "100",
    }])  # fmt: skip
    _table(raw, "JournalEncounterCreature", [{"JournalEncounterID": "10", "Name_lang": "Big Boss", "OrderIndex": "0"}])
    _table(raw, "JournalEncounterSection", [
        _section("100", "Stage One", "0", child="101"),
        _section("101", "", "900", sibling="102", icons=str(1 << 0 | 1 << 4)),  # tank, deadly
        _section("102", "Internal", "901"),
    ])  # fmt: skip
    _table(raw, "JournalSectionXDifficulty", [{"JournalEncounterSectionID": "102", "DifficultyID": "16"}])
    _table(raw, "Difficulty", [{"ID": "16", "Name_lang": "Mythic"}])
    _table(raw, "Spell", [
        {"ID": "900", "Name_lang": "Smash", "Description_lang": "Hits for $s1. See |cff71d5ff|Hspell:901|h[Burn]|h|r.",
         "AuraDescription_lang": ""},
        {"ID": "901", "Name_lang": "Burn", "Description_lang": "$bullet;Burns after $@spellname900.",
         "AuraDescription_lang": "Burning."},
    ])  # fmt: skip
    return raw


def test_render_writes_the_section_tree_with_resolved_links(tmp_path: Path) -> None:
    out = tmp_path / "out"
    index = script.render(_raw(tmp_path), out, {"5"})

    assert index == ["5\t0\t10\t3100\t3\tBig Boss\t5-00-big_boss.md"]
    text = (out / "5-00-big_boss.md").read_text(encoding="utf-8")
    assert "DungeonEncounterID 3100 (WCL encounter ID)" in text
    assert "Creatures: Big Boss" in text
    assert "## Stage One\nsection 100, type 3; difficulties: all; icon flags: - (raw 0)" in text
    assert "### Smash\nsection 101, type 3 spell 900; difficulties: all; icon flags: tank, deadly (raw 17)" in text
    assert "Hits for $s1. See Burn (901)." in text
    assert "### Burn (journal title: Internal)\nsection 102, type 3 spell 901; difficulties: Mythic" in text
    assert "- Burns after Smash (900)." in text
    assert "Aura: Burning." in text
    assert (out / "index.tsv").read_text(encoding="utf-8").startswith("instance\torder\tjournal_id\twcl_encounter_id")


def test_instances_lists_only_instances_with_encounters(tmp_path: Path) -> None:
    assert script.instances(_raw(tmp_path)) == ["5\tTest Raid"]


def _split_names(raw: Path) -> None:
    """Move the names out of ``Spell`` into ``SpellName``, as the live build keeps them."""
    with (raw / "Spell.csv").open(encoding="utf-8", newline="") as f:
        spells = list(csv.DictReader(f))
    _table(raw, "SpellName", [{"ID": r["ID"], "Name_lang": r.pop("Name_lang")} for r in spells])
    _table(raw, "Spell", spells)


def test_names_come_from_spell_name_when_spell_has_none(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    script.render(raw, tmp_path / "in_spell", {"5"})
    _split_names(raw)
    script.render(raw, tmp_path / "in_spell_name", {"5"})

    name = "5-00-big_boss.md"
    assert (tmp_path / "in_spell_name" / name).read_bytes() == (tmp_path / "in_spell" / name).read_bytes()


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------


def _game(monkeypatch: pytest.MonkeyPatch, raw: Path) -> list[tuple]:
    """Replace the reader with one that gives the tables already in ``raw``."""
    calls: list[tuple] = []

    def export_tables(names, *, product="wow", build=None):
        calls.append((list(names), product, build))
        return SimpleNamespace(build="12.2.0.2", raw=raw)

    monkeypatch.setattr(script, "export_tables", export_tables)
    return calls


def test_main_dumps_an_instance_from_one_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _game(monkeypatch, _raw(tmp_path))
    out = tmp_path / "out"

    assert script.main(["--instance", "5", "--out", str(out)]) == 0
    assert calls == [(list(script.TABLES), "wowxptr", None)]
    assert (out / "5-00-big_boss.md").exists() and not (out / "raw").exists()


def test_main_reads_spell_name_for_a_build_that_keeps_names_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _raw(tmp_path)
    _split_names(raw)
    calls = _game(monkeypatch, raw)

    assert script.main(["--product", "wow", "--list-instances", "--out", str(tmp_path / "out")]) == 0
    assert calls[1:] == [(["SpellName"], "wow", "12.2.0.2")]
    assert capsys.readouterr().out == "5\tTest Raid\n"


def test_main_lists_the_installed_builds(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    installed = {"wow": "wow 12.1.7.1", "wow_classic": "wow_classic 5.5.0.3", "wowxptr": "wowxptr 12.2.0.2"}
    monkeypatch.setattr(script, "installed_builds", lambda: installed)

    assert script.main(["--builds"]) == 0
    assert capsys.readouterr().out == "wow 12.1.7.1\nwowxptr 12.2.0.2\n"


def test_main_says_why_the_game_could_not_be_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def export_tables(names, *, product="wow", build=None):
        raise script.ClientDataError(f"{product} is not installed")

    monkeypatch.setattr(script, "export_tables", export_tables)

    assert script.main(["--instance", "5"]) == 1
    assert "wowxptr is not installed" in capsys.readouterr().err
