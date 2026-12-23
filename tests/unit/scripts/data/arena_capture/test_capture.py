"""
tests/unit/scripts/data/arena_capture/test_capture.py

The capture runner without wow.export: a background's file becomes the job the viewer runs (defaults, perspective or
orthographic, the tile size, previews), an unknown setting is refused, runs are numbered, only a
finished render that matches its file is published, the data folder is the main
checkout's, and a setup copies and patches an installation without changing it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from helpers.scripts import load_script
from PIL import Image

from khadbot.api.arenas import Arena
from khadbot.errors import ConfigurationError

patch = load_script("data/arena_capture", "wowexport_patch")
load_script("data/arena_capture", "image_steps")
capture = load_script("data/arena_capture", "capture")

BOUNDS = {"min_x": 0, "min_y": -150, "max_x": 280, "max_y": 150}
MAP = {"map_dir": "3004", "map_id": 3004, "map_name": "Raid"}


def _arena(**settings: object) -> Arena:
    return Arena.model_validate(
        {"encounter_id": 1, "uimap_id": 2, "bounds": BOUNDS, "capture": {"map": MAP, "cam_z": 505, **settings}}
    )


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def test_a_floor_height_makes_a_perspective_job():
    job = capture.build_job("a", _arena(plane_z=468, room={"outline": []}, post={}))
    assert job["open"] == MAP and job["eye_z"] == 468 + capture.EYE_HEIGHT
    assert (job["min_x"], job["max_y"], job["ppy"]) == (0, 150, 16)
    assert job["tile_px"] == 4864  # 300 yards at 16, up to the next 256
    assert not capture.RUNNER_KEYS & job.keys()  # the runner's own steps never reach the viewer


def test_without_one_the_job_is_orthographic():
    assert "eye_z" not in capture.build_job("a", _arena())


def test_a_preview_is_small_and_one_tile():
    job = capture.build_job("a", _arena(ppy=20, tile_px=4096), preview=True)
    assert job["ppy"] == capture.PREVIEW_PPY and job["tile_px"] == 1024


def test_a_tile_never_exceeds_the_viewers_drawing_surface():
    assert capture.build_job("a", _arena(ppy=19))["tile_px"] == capture.MAX_TILE  # 5,700 px; the next step is over
    with pytest.raises(ConfigurationError):
        capture.build_job("a", _arena(ppy=20))


@pytest.mark.parametrize("settings", [{"ambiant": {}}, {"cam_z": 1, "map": None}])
def test_an_unknown_or_missing_setting_is_refused(settings):
    arena = _arena(**settings)
    if settings.get("map", 1) is None:
        del arena.capture["map"]
    with pytest.raises(ConfigurationError):
        capture.build_job("a", arena)


def test_picking_backgrounds(tmp_path):
    text = f"encounter_id: 7\nuimap_id: 2\nbounds: {json.dumps(BOUNDS)}\ncapture: {{}}\n"
    (tmp_path / "zone").mkdir()
    (tmp_path / "zone" / "7-a.yaml").write_text(text)
    draft = tmp_path / "7-draft.yaml"
    draft.write_text(text)
    assert list(capture.pick(["all"], tmp_path)) == ["7-a"]
    assert list(capture.pick(["7-a", str(draft)], tmp_path)) == ["7-a", "7-draft"]
    with pytest.raises(ConfigurationError, match="known: 7-a"):
        capture.pick(["7-b"], tmp_path)


# ---------------------------------------------------------------------------
# The finished image
# ---------------------------------------------------------------------------


def _render(renders: Path, run: str, colour: int, size: tuple[int, int] = (300, 280), bounds: dict = BOUNDS) -> None:
    folder = renders / "7-a" / run
    folder.mkdir(parents=True)
    Image.new("RGB", size, (colour, 0, 0)).save(folder / "image.png")
    (folder / "arena.json").write_text(json.dumps({"bounds": bounds}))


FILE = "# a room\nencounter_id: 7\nuimap_id: 2\nbounds: {min_x: 0}\n\ncapture:\n  cam_z: 1  # the cut\n"


def test_the_newest_full_size_render_is_published(tmp_path):
    file = tmp_path / "arenas" / "season" / "7-a.yaml"
    file.parent.mkdir(parents=True)
    file.write_text(FILE)
    (tmp_path / "art" / ".git").mkdir(parents=True)
    for run, colour in (("002", 50), ("010", 200), ("011-p", 90)):
        _render(tmp_path / "r", run, colour)
    out = capture.publish(tmp_path / "r", "7-a", _arena(ppy=1), tmp_path / "art", tmp_path / "arenas")
    assert out == tmp_path / "art" / "arenas" / "season" / "7-a.webp"
    with Image.open(out) as image:
        assert image.format == "WEBP" and image.size == (300, 280)
        assert abs(image.convert("RGB").getpixel((5, 5))[0] - 200) < 5
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    assert file.read_text() == FILE.replace("\n\ncapture", f"\nimage: {digest}\n\ncapture")


def test_a_new_image_replaces_the_recorded_hash():
    first = capture.with_image(FILE, "a" * 64)
    assert capture.with_image(first, "b" * 64) == first.replace("a" * 64, "b" * 64)


def test_publishing_needs_the_art_repository(tmp_path):
    with pytest.raises(capture.CaptureError, match="KhadBot-Art"):
        capture.art_folder(tmp_path)


def test_a_render_that_does_not_match_its_file_is_refused(tmp_path):
    with pytest.raises(capture.CaptureError, match="no full-size render"):
        capture.latest_render(tmp_path, "7-a", _arena(ppy=1))
    _render(tmp_path, "001", 1, size=(16, 16))
    with pytest.raises(capture.CaptureError, match="16x16, not 300x280"):
        capture.latest_render(tmp_path, "7-a", _arena(ppy=1))
    _render(tmp_path, "002", 1, size=(16, 16), bounds={**BOUNDS, "min_x": 1})
    with pytest.raises(capture.CaptureError, match="other bounds"):
        capture.latest_render(tmp_path, "7-a", _arena(ppy=1))


def test_a_draft_is_not_published(tmp_path):
    with pytest.raises(capture.CaptureError, match="a draft"):
        capture.publish(tmp_path, "7-a", _arena(), tmp_path, tmp_path)


# ---------------------------------------------------------------------------
# Folders and the review page
# ---------------------------------------------------------------------------


def test_runs_are_numbered_across_previews(tmp_path):
    names = [capture.next_run_dir(tmp_path / "a", preview).name for preview in (True, False, True)]
    assert names == ["001-p", "002", "003-p"]


def test_an_absolute_data_folder_is_used_as_is(tmp_path, monkeypatch):
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path))
    assert capture.data_root() == tmp_path


def test_a_relative_data_folder_is_never_a_worktrees(monkeypatch):
    monkeypatch.setenv("KHADBOT_DATA_DIR", ".khadbot_data")
    root = capture.data_root()
    assert root.name == ".khadbot_data" and "worktrees" not in root.parts


def test_the_page_lists_what_changed(tmp_path):
    for run, top in (("001-p", 1), ("002-p", 2)):
        folder = tmp_path / "7-a" / run
        folder.mkdir(parents=True)
        (folder / "small.png").write_bytes(b"")
        (folder / "arena.json").write_text(json.dumps({"capture": {"depth_fade": {"top": top}}}))
        (folder / "run.json").write_text('{"seconds": 3}')
    page = capture.write_page(tmp_path).read_text(encoding="utf-8")
    assert "capture.depth_fade.top: 1 → 2" in page and "7-a/002-p/small.png" in page


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    """A stand-in for an installed wow.export: only its layout."""
    root = tmp_path / "installed"
    (root / "src" / "shaders").mkdir(parents=True)
    (root / "User Data" / "Default").mkdir(parents=True)
    (root / "wow.export.exe").write_bytes(b"exe")
    (root / "src" / "app.js").write_text("app")
    (root / "package.json").write_text(json.dumps({"version": patch.VERSION, "chromium-args": "--a"}))
    config = {"allowCacheCollection": True, "recentLocal": ["game"]}
    (root / "User Data" / "Default" / "config.json").write_text(json.dumps(config))
    return root


def test_setup_patches_a_copy_and_leaves_the_installation_alone(installed, tmp_path, monkeypatch):
    before = {p: p.read_bytes() for p in installed.rglob("*") if p.is_file()}
    monkeypatch.setattr(patch, "APP_EDITS", (patch.Edit("app", "patched app"),))
    monkeypatch.setattr(patch, "SHADER_EDITS", {})
    viewer = capture.Viewer(tmp_path / "copy")
    monkeypatch.setattr(viewer, "stop", lambda: None)
    viewer.setup(installed)
    assert (viewer.root / "src" / "app.js").read_text() == "patched app"
    assert (viewer.root / "src" / "capture.js").read_bytes() == capture.CAPTURE_JS.read_bytes()
    profile = json.loads((viewer.root / "profile" / "Default" / "config.json").read_text())
    assert profile == {"allowCacheCollection": False, "recentLocal": ["game"]}
    assert str(viewer.root / "profile") in json.loads((viewer.root / "package.json").read_text())["chromium-args"]
    assert not (viewer.root / "User Data").exists()
    assert {p: p.read_bytes() for p in installed.rglob("*") if p.is_file()} == before

    # the same patch again changes nothing; a changed one starts from the kept originals
    viewer.setup(installed)
    viewer.stamp.write_text("another version of the patch")
    viewer.setup(installed)
    assert (viewer.root / "src" / "app.js").read_text() == "patched app"


def test_setup_without_wow_export_says_so(tmp_path):
    with pytest.raises(capture.CaptureError, match="install it"):
        capture.Viewer(tmp_path / "copy").setup(tmp_path / "nowhere")
