"""
tests/unit/scripts/data/test_upload_arenas.py

The arena background upload, from a stand-in art repository to a local blob store: an image whose hash is the one its
background's file names is stored and indexed, a rerun changes nothing, any other image is refused while what was stored
stays, and ``dry_run`` writes nothing.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from helpers.scripts import load_script

from khadbot.api.arenas import Arena
from khadbot.api.art_files import ARENAS_INDEX_KEY, arena_key
from khadbot.storage import LocalBlobStore

load_script("data/arena_capture", "wowexport_patch")
load_script("data/arena_capture", "image_steps")
load_script("data/arena_capture", "capture")
upload = load_script("data", "upload_arenas")

DIGEST = hashlib.sha256(b"webp").hexdigest()


def _arenas(image: str | None = DIGEST) -> dict[str, Arena]:
    bounds = {"min_x": 0, "min_y": 0, "max_x": 10, "max_y": 20}
    return {
        "7-a": Arena.model_validate({"encounter_id": 7, "uimap_id": 1, "bounds": bounds, "image": image, "capture": {}})
    }


@pytest.fixture
def art(tmp_path: Path) -> Path:
    (tmp_path / "art" / "season").mkdir(parents=True)
    (tmp_path / "art" / "season" / "7-a.webp").write_bytes(b"webp")
    return tmp_path / "art"


def test_the_named_image_is_stored_and_indexed(tmp_path, art):
    blobs = LocalBlobStore(tmp_path / "store")
    assert upload.upload_arenas(_arenas(), art, blobs).written == {"7-a": 4}
    assert blobs.get(arena_key("7-a")) == b"webp"
    assert json.loads(blobs.get(ARENAS_INDEX_KEY)) == {"7-a": DIGEST[:16]}
    again = upload.upload_arenas(_arenas(), art, blobs)
    assert again.unchanged == ["7-a"] and not again.written


def test_any_other_image_is_refused_and_the_stored_one_kept(tmp_path, art):
    blobs = LocalBlobStore(tmp_path / "store")
    upload.upload_arenas(_arenas(), art, blobs)
    (art / "season" / "7-a.webp").write_bytes(b"another")
    assert "another image" in upload.upload_arenas(_arenas(), art, blobs).refused["7-a"]
    assert "publish" in upload.upload_arenas(_arenas(image=None), art, blobs).refused["7-a"]
    (art / "season" / "7-a.webp").unlink()
    report = upload.upload_arenas(_arenas(), art, blobs)
    assert "pull it" in report.refused["7-a"] and report.index == {"7-a": DIGEST[:16]}
    assert blobs.get(arena_key("7-a")) == b"webp"


def test_a_dry_run_writes_nothing(tmp_path, art):
    blobs = LocalBlobStore(tmp_path / "store")
    assert upload.upload_arenas(_arenas(), art, blobs, dry_run=True).written
    assert list(blobs.list("")) == []
