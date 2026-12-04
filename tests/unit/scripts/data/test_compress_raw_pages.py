"""
tests/unit/scripts/data/test_compress_raw_pages.py

scripts/data/compress_raw_pages.py: it replaces every plain object under ``<data-dir>/raw`` with a ``.zst`` object
that reads back the same through the local store, leaves the other stages alone, removes a plain file whose ``.zst``
twin exists, changes nothing on a dry run, and finds nothing to do the second time.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from helpers.scripts import load_script

from khadbot.storage import LocalBlobStore, local_blob_store

script = load_script("data", "compress_raw_pages")

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "encounter" / "wcl"


def _legacy_dir(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES / "SYNTH01", tmp_path / "raw" / "SYNTH01")
    (tmp_path / "records").mkdir()
    (tmp_path / "records" / "x.json").write_bytes(b"{}")
    return tmp_path


def test_compresses_in_place_and_reads_back_the_same(tmp_path):
    data_dir = _legacy_dir(tmp_path)
    plain = LocalBlobStore(data_dir)
    before = {k: plain.get(k) for k in plain.list("raw/")}
    files, size_before, size_after = script.compress_raw(data_dir)
    assert files == len(before) and size_after < size_before
    assert script.plain_files(data_dir / "raw") == []
    blobs = local_blob_store(data_dir)
    assert {k: blobs.get(k) for k in blobs.list("raw/")} == before
    assert (data_dir / "records" / "x.json").read_bytes() == b"{}"
    assert script.compress_raw(data_dir) == (0, 0, 0)


def test_dry_run_changes_nothing(tmp_path):
    data_dir = _legacy_dir(tmp_path)
    listing = sorted(p for p in (data_dir / "raw").rglob("*"))
    files, _, _ = script.compress_raw(data_dir, dry_run=True)
    assert files > 0
    assert sorted(p for p in (data_dir / "raw").rglob("*")) == listing


def test_a_plain_file_with_a_compressed_twin_is_removed(tmp_path):
    blobs = local_blob_store(tmp_path)
    blobs.put("raw/ABC/_complete", b"")
    (tmp_path / "raw" / "ABC" / "_complete").write_bytes(b"truncated")
    assert script.compress_raw(tmp_path)[0] == 1
    assert [p.name for p in (tmp_path / "raw" / "ABC").iterdir()] == ["_complete.zst"]
    assert blobs.get("raw/ABC/_complete") == b""


def test_a_data_dir_without_raw_is_a_no_op(tmp_path):
    assert script.compress_raw(tmp_path) == (0, 0, 0)
