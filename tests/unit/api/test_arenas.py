"""
tests/unit/api/test_arenas.py

The arena backgrounds: the loader reads good files and raises ``ConfigurationError`` on malformed ones, a name that
doesn't match its encounter, and two backgrounds claiming the same phase; every shipped file names a boss, a
floor and phases that exist, its settings are ones the capture tool knows, and it covers the recorded samples.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from helpers.encounter.real_fixtures import REAL_REPORTS
from helpers.scripts import load_script

from khadbot.api.arenas import load_arenas
from khadbot.api.floors import load_floors
from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.config_files import load_all_encounters
from khadbot.encounter.store import ParquetEventStore
from khadbot.errors import ConfigurationError

GOOD = """
encounter_id: 3492
uimap_id: 2610
bounds: {min_x: 0, min_y: -10, max_x: 20, max_y: 10}
capture: {cam_z: 5}
"""


def _write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def test_files_load_by_name(tmp_path):
    folder = _write(tmp_path, {"53-raid/3492-a.yaml": GOOD, "53-raid/3492-b.yaml": GOOD + "phases: [p3]\n"})
    arenas = load_arenas(folder).by_name
    assert list(arenas) == ["3492-a", "3492-b"]
    assert arenas["3492-a"].phases is None and arenas["3492-b"].phases == ["p3"]
    assert arenas["3492-a"].bounds.max_x == 20 and arenas["3492-a"].capture == {"cam_z": 5}


def test_no_folder_holds_no_backgrounds(tmp_path):
    assert load_arenas(tmp_path / "missing").by_name == {}


@pytest.mark.parametrize(
    "files",
    [
        {"z/3492-a.yaml": ": not: yaml: ["},
        {"z/3492-a.yaml": ""},
        {"z/3492-a.yaml": GOOD.replace("uimap_id: 2610", "")},
        {"z/3492-a.yaml": GOOD.replace("max_x: 20", "max_x: 0")},
        {"z/3492-a.yaml": GOOD + "ppy: 16\n"},  # a capture setting outside `capture`
        {"z/3492-a.yaml": GOOD + "phases: []\n"},
        {"z/3492-a.yaml": GOOD + "phases: [p1, p1]\n"},
        {"z/9999-a.yaml": GOOD},  # another encounter's ID
        {"z/3492-A b.yaml": GOOD},  # not fit for a URL
        {"y/3492-a.yaml": GOOD, "z/3492-a.yaml": GOOD},  # one name twice
        {"z/3492-a.yaml": GOOD, "z/3492-b.yaml": GOOD},  # both for every phase
        {"z/3492-a.yaml": GOOD + "phases: [p1, p2]\n", "z/3492-b.yaml": GOOD + "phases: [p2]\n"},
    ],
)
def test_a_malformed_or_clashing_file_raises(tmp_path, files):
    with pytest.raises(ConfigurationError):
        load_arenas(_write(tmp_path, files))


# ---------------------------------------------------------------------------
# The shipped files
# ---------------------------------------------------------------------------

SHIPPED = load_arenas().by_name
UNREGISTERED_FLOORS = {2669}  # Kith'ix's cave: the background is its only floor art


@pytest.mark.parametrize("name", SHIPPED)
def test_a_shipped_background_names_what_exists(name):
    arena = SHIPPED[name]
    encounter = load_all_encounters()[arena.encounter_id]
    assert set(arena.phases or []) <= {phase.id for phase in encounter.phases}
    floor = load_floors().get(arena.uimap_id)
    b = arena.bounds
    assert (floor is None) == (arena.uimap_id in UNREGISTERED_FLOORS)
    assert floor is None or floor.bounds.overlaps((b.min_x, b.min_y, b.max_x, b.max_y))


@pytest.mark.parametrize("name", SHIPPED)
def test_a_shipped_background_has_settings_the_tool_knows(name):
    load_script("data/arena_capture", "wowexport_patch")
    load_script("data/arena_capture", "image_steps")
    job = load_script("data/arena_capture", "capture").build_job(name, SHIPPED[name])
    assert ("eye_z" in job) == ("plane_z" in SHIPPED[name].capture)
    assert SHIPPED[name].image is not None  # published, so the upload can check it


def test_every_season_2_boss_has_a_background_for_every_phase():
    bosses = {i for i, e in load_all_encounters().items() if e.zone.id == 53}
    assert bosses == {a.encounter_id for a in SHIPPED.values() if a.phases is None}
    assert SHIPPED["3492-ulatek_stage_three"].phases == ["p3"]


@pytest.mark.skipif(not REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")
def test_backgrounds_cover_the_recorded_samples(real_events):
    store = ParquetEventStore(real_events / "events")
    checked = 0
    for code in store.reports():
        for pull in store.pulls(code):
            samples = store.positions(pull.pull_key)
            for arena in (a for a in SHIPPED.values() if a.encounter_id == pull.encounter_id):
                on_floor = samples.filter(pl.col("map_id") == arena.uimap_id).select("x", "y").rows()
                inside = sum(arena.bounds.contains(*to_world(x, y)) for x, y in on_floor)
                assert inside >= 0.99 * len(on_floor), (pull.pull_key, inside, len(on_floor))
                checked += len(on_floor)
    assert checked
