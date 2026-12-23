"""
tests/unit/scripts/data/arena_capture/test_portraits.py

Portraits without wow.export: a recipe's overrides land on the shared camera and light, transparency is recovered from
the renders on black and white, a run picks up the rest after the viewer closes, and publishing writes the images and
their hashes.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
import yaml
from helpers.scripts import load_script
from PIL import Image

load_script("data/arena_capture", "wowexport_patch")
load_script("data/arena_capture", "image_steps")
capture = load_script("data/arena_capture", "capture")
portraits = load_script("data/arena_capture", "portraits")


def _recipe(**settings: object):
    return portraits.Recipe.model_validate({"name": "a", "npc_ids": [1], "display_id": 2, **settings})


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------


def test_a_recipe_without_overrides_uses_the_shared_camera_and_light():
    assert portraits.job_item(_recipe()) == {**portraits.DEFAULTS, "name": "a", "display": 2}


def test_overrides_replace_only_what_they_name():
    item = portraits.job_item(_recipe(zoom=1.5, light={"spec": 0.1}))
    assert item["zoom"] == 1.5 and item["shift"] == portraits.DEFAULTS["shift"]
    assert item["light"] == {**portraits.DEFAULTS["light"], "spec": 0.1}


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def _pixel(black: float, white: float) -> tuple[int, ...]:
    flat = [np.full((8, 8, 3), v) for v in (black, white)]
    return portraits.cutout(*flat, size=4).getpixel((2, 2))


def test_transparency_comes_from_the_difference_of_the_two_renders():
    assert _pixel(0.4, 0.4) == (102, 102, 102, 255)  # opaque: the same on both
    assert _pixel(0.0, 1.0)[3] == 0  # nothing there
    assert _pixel(0.5, 1.0) == (255, 255, 255, 128)  # a white glow at half strength


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


class _Viewer:
    """Draws ``per_run`` creatures, then closes if any are left."""

    def __init__(self, per_run: int) -> None:
        self.per_run, self.asked = per_run, []

    def run(self, job, run_id, tiles):
        names = [p["name"] for p in job["portraits"]]
        self.asked.append(names)
        for name in names[: self.per_run]:
            for tag in "bw":
                (tiles / f"{name}.{tag}.rgba").write_bytes(bytes(job["size"] ** 2 * 4))
        if len(names) > self.per_run:
            raise capture.CaptureError("the viewer exited")
        return {"portraits": [{"name": n} for n in names]}


def test_a_run_goes_on_after_the_viewer_closes(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(portraits, "RENDER_SIZE", 8)
    viewer = _Viewer(2)
    assert portraits.render(viewer, [{"name": n} for n in "abc"], tmp_path) == []
    assert viewer.asked == [["a", "b", "c"], ["c"]]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.png", "b.png", "c.png"]


def test_a_viewer_that_draws_nothing_stops_the_run(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(portraits, "RENDER_SIZE", 8)
    with pytest.raises(capture.CaptureError):
        portraits.render(_Viewer(0), [{"name": "a"}], tmp_path)


def test_a_creature_the_viewer_reports_is_not_tried_again(tmp_path: Path):
    class Skips:
        def run(self, job, run_id, tiles):
            return {"portraits": [{"name": "a", "skipped": "no portrait camera"}]}

    assert portraits.render(Skips(), [{"name": "a"}], tmp_path) == ["a: no portrait camera"]


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------


@pytest.fixture
def season(tmp_path: Path) -> Path:
    """A season of two creatures, rendered, beside an empty art repository."""
    text = (
        "# recipes\ncreatures:\n  - {name: a, npc_ids: [1], display_id: 2}\n  - {name: b, npc_ids: [], display_id: 3}\n"
    )
    (tmp_path / "s.yaml").write_text(text)
    (tmp_path / "art").mkdir()
    (tmp_path / "renders").mkdir()
    for name, shade in (("a", 40), ("b", 200)):
        Image.new("RGBA", (16, 16), (shade, 0, 0, 128)).save(tmp_path / "renders" / f"{name}.png")
    return tmp_path


def _publish(root: Path) -> int:
    file = portraits.load_portrait_file(root / "s.yaml")
    return portraits.publish("s", file, root / "renders", root / "art", root)


def test_publishing_writes_the_images_and_their_hashes(season: Path):
    assert _publish(season) == 2
    out = season / "art" / "portraits" / "s"
    images = yaml.safe_load((season / "s.yaml").read_text())["images"]
    assert images == {n: hashlib.sha256((out / f"{n}.webp").read_bytes()).hexdigest() for n in "ab"}
    with Image.open(out / "a.webp") as image:
        assert image.mode == "RGBA" and image.getpixel((8, 8))[3] == 128
    before = (season / "s.yaml").read_text()
    assert before.startswith("# recipes\n")
    (out / "gone.webp").write_bytes(b"x")
    assert _publish(season) == 1  # only the image no recipe makes
    assert not (out / "gone.webp").exists() and (season / "s.yaml").read_text() == before


def test_publishing_needs_every_portrait_and_the_art_repository(season: Path):
    (season / "renders" / "b.png").unlink()
    with pytest.raises(capture.CaptureError, match="not rendered: b"):
        _publish(season)
    Image.new("RGBA", (16, 16)).save(season / "renders" / "b.png")
    (season / "art").rmdir()
    with pytest.raises(capture.CaptureError, match="no art repository"):
        _publish(season)
