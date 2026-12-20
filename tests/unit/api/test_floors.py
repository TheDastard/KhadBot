"""
tests/unit/api/test_floors.py

The floor registry: the loader reads a good file and raises ``ConfigurationError`` on a malformed one (not YAML, no
bounds, not 12 world map tiles, a minimap tile outside the bounds, a bad ID); the shipped registry lists every floor of
the raids with encounter files (and the grotto Nymrissa Wavecaller is fought in); and every position sample on a recorded fixture pull lies inside its floor's bounds.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.real_fixtures import REAL_REPORTS

from khadbot.api.floors import DEFAULT_FLOORS_PATH, load_floors, tile_span
from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.config_files import load_all_encounters
from khadbot.encounter.store import ParquetEventStore
from khadbot.errors import ConfigurationError

TILES = "[" + ", ".join(str(7000 + i) for i in range(12)) + "]"


def _floor(
    bounds: str = "{min_x: 980, min_y: -581.25, max_x: 1755, max_y: 581.25}",
    tiles: str = TILES,
    mini: str = "[{row: 28, col: 31, fdid: 5}]",
) -> str:
    lines = ["2610:", "  name: The Venomous Abyss", "  map_id: 3004"]
    if bounds:
        lines.append(f"  bounds: {bounds}")
    lines += [f"  world_map_tiles: {tiles}", f"  minimap_tiles: {mini}"]
    return "\n".join(lines) + "\n"


def _write(tmp_path, text: str):
    path = tmp_path / "floors.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_good_file_loads(tmp_path):
    floors = load_floors(_write(tmp_path, _floor()))
    floor = floors.get(2610)
    assert floor is not None and floor.map_id == 3004 and len(floor.world_map_tiles) == 12
    assert floor.bounds.max_x == 1755 and floor.minimap_tiles[0].fdid == 5
    assert floors.get(0) is None


@pytest.mark.parametrize(
    "text",
    [
        ": not: yaml: [",
        "",
        "[]\n",
        "abc:\n  name: x\n",
        _floor(bounds=""),  # no bounds
        _floor(bounds="{min_x: 5, min_y: 0, max_x: 5, max_y: 1}"),  # empty rectangle
        _floor(bounds="{min_x: 980, min_y: -581.25, max_x: 1755}"),  # a bound missing
        _floor(tiles="[1, 2, 3]"),  # not 12 tiles
        _floor(tiles=TILES.replace("7000", "0")),  # a tile that is not a file ID
        _floor(mini="[{row: 5, col: 5, fdid: 9}]"),  # a tile far outside the bounds
        _floor(mini="[{row: 64, col: 5, fdid: 9}]"),  # off the 64 x 64 grid
        _floor(mini="[{row: 28, col: 31, fdid: 5}, {row: 28, col: 31, fdid: 6}]"),  # twice
    ],
)
def test_a_malformed_registry_raises_configuration_error(tmp_path, text):
    with pytest.raises(ConfigurationError):
        load_floors(_write(tmp_path, text))


def test_a_missing_file_raises_configuration_error(tmp_path):
    with pytest.raises(ConfigurationError):
        load_floors(tmp_path / "nope.yaml")


def test_tile_span_and_world_conversion():
    assert tile_span(28, 31) == pytest.approx((1600, 0, 2133.3333, 533.3333), rel=1e-6)
    assert to_world(5000, 120000) == (1200.0, -50.0)


# ---------------------------------------------------------------------------
# The shipped registry
# ---------------------------------------------------------------------------

EXPECTED = {
    "The Venomous Abyss": {2606, 2607, 2608, 2609, 2610},
    "The Tidebound Grotto": {2632},  # Nymrissa Wavecaller's floor, named differently from the raid
    "The Worldcore": {2705, 2706, 2707, 2708, 2709, 2710, 2711, 2713},
}


def test_the_shipped_registry_lists_every_floor_of_both_raids():
    floors = load_floors(DEFAULT_FLOORS_PATH)
    zones = {e.zone.name.removesuffix(" (PTR)") for e in load_all_encounters().values()}
    assert zones == {"The Venomous Abyss", "The Worldcore"}
    assert set(floors.by_id) == set().union(*EXPECTED.values())
    for name, ids in EXPECTED.items():
        assert {i for i, f in floors.by_id.items() if f.name == name} == ids
    for floor in floors.by_id.values():
        assert len(floor.world_map_tiles) == 12 and len(set(floor.world_map_tiles)) == 12
        assert floor.minimap_tiles


# ---------------------------------------------------------------------------
# Recorded samples
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")
def test_every_recorded_position_sample_is_inside_its_floor(real_events):
    floors = load_floors(DEFAULT_FLOORS_PATH)
    store = ParquetEventStore(real_events / "events")
    seen: dict[int, int] = {}
    outside: list[tuple[str, int, float, float]] = []
    for code in store.reports():
        for pull in store.pulls(code):
            pos = store.positions(pull.pull_key).filter(pl.col("map_id") != 0)
            for map_id, x, y in pos.select("map_id", "x", "y").iter_rows():
                floor = floors.get(map_id)
                world = to_world(x, y)
                if floor is None or not floor.bounds.contains(*world):
                    outside.append((pull.pull_key, map_id, *world))
                seen[map_id] = seen.get(map_id, 0) + 1
    assert not outside, outside[:5]
    # The recordings hold samples on two floors only (2610 for Ula'tek, 2632 for Nymrissa Wavecaller).
    assert set(seen) <= set(floors.by_id) and seen
