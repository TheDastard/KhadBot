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


# ---------------------------------------------------------------------------
# Floors
# ---------------------------------------------------------------------------


def _wdt(minimaps: dict[tuple[int, int], int]) -> bytes:
    import struct

    ids = [0] * (64 * 64 * 8)
    for (row, col), fdid in minimaps.items():
        ids[(row * 64 + col) * 8 + 7] = fdid
        ids[(row * 64 + col) * 8] = 999  # another texture of the tile, which must be ignored
    maid = struct.pack(f"<{len(ids)}I", *ids)
    return b"REVM" + struct.pack("<II", 4, 18) + b"DIAM" + struct.pack("<I", len(maid)) + maid


def _floor_tables(map_wdt: int = 77) -> dict[str, list[dict[str, str]]]:
    assign = {
        "UiMapID": "10", "MapID": "5", "OrderIndex": "0",
        "Region_0": "980", "Region_1": "-581.25", "Region_3": "1755", "Region_4": "581.25",
    }  # fmt: skip
    return {
        "UiMap": [{"ID": "10", "Name_lang": "The Raid"}, {"ID": "11", "Name_lang": "Elsewhere"}],
        "UiMapAssignment": [assign, {**assign, "OrderIndex": "1", "Region_0": "1"}],
        "UiMapXMapArt": [{"UiMapID": "10", "UiMapArtID": "3"}],
        "UiMapArtTile": [
            {"UiMapArtID": "3", "LayerIndex": "0", "RowIndex": str(r), "ColIndex": str(c), "FileDataID": str(100 + r * 4 + c)}
            for r in range(3) for c in range(4)
        ],
        "Map": [{"ID": "5", "WdtFileDataID": str(map_wdt)}],
    }  # fmt: skip


def test_maid_minimaps_reads_the_eighth_id() -> None:
    assert script.maid_minimaps(_wdt({(28, 31): 5, (1, 2): 6})) == {(28, 31): 5, (1, 2): 6}


def test_a_floor_has_bounds_tiles_and_the_minimaps_under_them() -> None:
    tables = _floor_tables()
    wdt = _wdt({(28, 31): 5, (5, 5): 6})  # (5, 5) lies far outside the bounds
    floors = script.floors_from(lambda t: tables[t], ["The Raid"], lambda fdid: wdt if fdid == 77 else b"")
    assert list(floors) == [10]
    floor = floors[10]
    assert floor["bounds"] == {"min_x": 980, "min_y": -581.25, "max_x": 1755, "max_y": 581.25}
    assert floor["world_map_tiles"] == list(range(100, 112)) and floor["map_id"] == 5
    assert floor["minimap_tiles"] == [{"row": 28, "col": 31, "fdid": 5}]


def test_the_floor_registry_renders_and_loads_back(tmp_path: Path) -> None:
    from khadbot.api.floors import load_floors

    tables = _floor_tables()
    wdt = _wdt({(28, 31): 5})
    floors = script.resolve_floors(["The Raid"], [lambda t: tables[t]], lambda fdid: wdt)
    path = tmp_path / "floors.yaml"
    path.write_text(script.render_floors(floors, "1.0", "2.0"), encoding="utf-8")
    loaded = load_floors(path).get(10)
    assert loaded is not None and loaded.bounds.min_x == 980 and loaded.minimap_tiles[0].fdid == 5


def test_a_raid_without_floors_is_an_error() -> None:
    import pytest

    from khadbot.errors import ConfigurationError

    tables = _floor_tables()
    with pytest.raises(ConfigurationError):
        script.resolve_floors(["No Such Raid"], [lambda t: tables[t]], lambda fdid: b"")


def test_raid_names_drop_a_ptr_suffix() -> None:
    assert script.raid_names(["The Worldcore (PTR)", "The Venomous Abyss"]) == ["The Venomous Abyss", "The Worldcore"]
