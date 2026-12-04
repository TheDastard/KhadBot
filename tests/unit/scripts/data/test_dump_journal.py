"""
tests/unit/scripts/data/test_dump_journal.py

The journal dump over a tiny set of wago-shaped tables: section tree, difficulties, icon flags, spell links resolved,
the index, and the build list read from a stubbed wago.tools. No network.
"""

from __future__ import annotations

import csv
from pathlib import Path

import httpx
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


def test_builds_reads_the_products_versions() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/builds"
        return httpx.Response(200, json={"wowxptr": [{"version": "12.2.0.2"}, {"version": "12.2.0.1"}], "wow": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert script.builds(client, "wowxptr") == ["12.2.0.2", "12.2.0.1"]
        assert script.builds(client, "wowt") == []


def test_download_skips_tables_already_there(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    for table in script.TABLES[1:]:
        (raw / f"{table}.csv").write_text("ID\n", encoding="utf-8")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.path}?{request.url.query.decode()}")
        return httpx.Response(200, content=b"ID,Name_lang\n")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        script.download(client, "12.2.0.1", raw)

    assert seen == [f"/db2/{script.TABLES[0]}/csv?build=12.2.0.1"]
    assert (raw / f"{script.TABLES[0]}.csv").read_bytes() == b"ID,Name_lang\n"
