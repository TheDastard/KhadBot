"""
tests/unit/scripts/data/test_build_art_manifest.py

The art manifest builder over small wago-shaped tables: the portrait row, the SpellMisc row, the live-then-PTR
fallback, null for an ID no build has, and output that the API's loader reads back. No network.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from helpers.scripts import load_script

from khadbot.api.art_files import load_art_files

script = load_script("data", "build_art_manifest")


def _creature(encounter: int, fdid: int, order: int) -> dict[str, str]:
    return {"JournalEncounterID": str(encounter), "FileDataID": str(fdid), "OrderIndex": str(order)}


def _misc(spell: int, difficulty: int, icon: int) -> dict[str, str]:
    return {"SpellID": str(spell), "DifficultyID": str(difficulty), "SpellIconFileDataID": str(icon)}


def test_the_portrait_is_the_creature_row_with_a_file() -> None:
    rows = [_creature(10, 0, 1), _creature(10, 500, 0), _creature(10, 0, 2), _creature(11, 0, 0), _creature(99, 7, 0)]
    assert script.portrait_files(rows, {10, 11}) == {10: 500}


def test_spell_misc_prefers_difficulty_zero_else_the_lowest() -> None:
    rows = [
        _misc(1, 16, 900), _misc(1, 0, 100),  # difficulty 0 wins even when listed later
        _misc(2, 16, 200), _misc(2, 15, 150),  # no 0: the lowest difficulty
        _misc(3, 0, 0), _misc(3, 16, 300),  # the chosen row has no icon: none
        _misc(4, 0, 400),  # not wanted
    ]  # fmt: skip
    assert script.spell_files(rows, {1, 2, 3}) == {1: 100, 2: 150}


def test_achievements_read_the_icon_file() -> None:
    rows = [{"ID": "5", "IconFileID": "55"}, {"ID": "6", "IconFileID": "0"}, {"ID": "7", "IconFileID": "77"}]
    assert script.achievement_files(rows, {5, 6}) == {5: 55}


def test_resolve_falls_back_to_the_ptr_and_leaves_null() -> None:
    tables = {
        "live": {
            "JournalEncounterCreature": [_creature(10, 500, 0)],
            "Achievement": [{"ID": "5", "IconFileID": "55"}],
            "SpellMisc": [_misc(1, 0, 100), _misc(2, 0, 0)],
        },
        "ptr": {
            "JournalEncounterCreature": [_creature(10, 999, 0)],
            "Achievement": [],
            "SpellMisc": [_misc(1, 0, 111), _misc(2, 0, 222), _misc(3, 0, 333)],
        },
    }
    asked: list[tuple[str, str]] = []

    def source(build: str):
        def table(name: str) -> Iterable[dict[str, str]]:
            asked.append((build, name))
            return tables[build][name]

        return table

    wanted = {"portraits": {10}, "achievements": {5}, "spells": {4, 3, 2, 1}}
    manifest = script.resolve(wanted, [source("live"), source("ptr")])

    assert manifest == {"portraits": {10: 500}, "achievements": {5: 55}, "spells": {1: 100, 2: 222, 3: 333, 4: None}}
    assert list(manifest["spells"]) == [1, 2, 3, 4]
    assert ("ptr", "SpellMisc") in asked and ("ptr", "JournalEncounterCreature") not in asked
    assert script.missing(manifest) == {"portraits": [], "achievements": [], "spells": [4]}


def test_render_is_read_back_by_the_loader(tmp_path: Path) -> None:
    manifest = {"portraits": {10: 500}, "achievements": {}, "spells": {1: 100, 4: None}}
    text = script.render(manifest, "12.1.7.1", "12.2.0.2")
    path = tmp_path / "art_files.yaml"
    path.write_text(text, encoding="utf-8")

    assert "wow 12.1.7.1, then wowxptr 12.2.0.2" in text and script.REGENERATE in text
    files = load_art_files(path)
    assert dict(files.portraits) == {10: 500} and dict(files.achievements) == {}
    assert dict(files.spells) == {1: 100, 4: None}
    assert script.render(manifest, "12.1.7.1", "12.2.0.2") == text
