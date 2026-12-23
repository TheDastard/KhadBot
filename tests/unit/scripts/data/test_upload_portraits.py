"""
tests/unit/scripts/data/test_upload_portraits.py

The NPC portrait upload, from a stand-in art repository: an image whose hash its season's file names is stored and
indexed by display ID, and one without an image or a hash is refused. The checks it shares with the arena backgrounds
are in ``test_upload_arenas.py``.
"""

from __future__ import annotations

import hashlib
import json

from helpers.scripts import load_script

from khadbot.api.art_files import NPCS_INDEX_KEY, npc_key
from khadbot.api.portraits import Portrait, Portraits
from khadbot.storage import LocalBlobStore

load_script("data/arena_capture", "wowexport_patch")
load_script("data/arena_capture", "image_steps")
load_script("data/arena_capture", "capture")
load_script("data", "upload_arenas")
upload = load_script("data", "upload_portraits")


def test_portraits_are_stored_and_indexed_by_display(tmp_path):
    folder = tmp_path / "art" / "portraits" / "s"
    folder.mkdir(parents=True)
    (folder / "a.webp").write_bytes(b"webp")
    digest = hashlib.sha256(b"webp").hexdigest()
    found = Portraits(
        by_display={
            2: Portrait("s", "a", (1,), digest),
            3: Portrait("s", "b", (), digest),
            4: Portrait("s", "c", (), None),
        }
    )
    blobs = LocalBlobStore(tmp_path / "store")
    report = upload.upload_portraits(found, tmp_path / "art", blobs)
    assert report.written == {"2": 4}
    assert "pull it" in report.refused["3"] and "publish" in report.refused["4"]
    assert blobs.get(npc_key("2")) == b"webp"
    assert json.loads(blobs.get(NPCS_INDEX_KEY)) == {"2": digest[:16]}
