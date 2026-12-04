"""
tests/unit/storage/test_windows.py

The file calls ``LocalBlobStore`` reads and overwrites with: a rename lands while a reader holds the old file open,
the reader still gets the whole old object, and errors match the ones ``open`` and ``os.replace`` raise.
"""

from __future__ import annotations

import os
import sys

import pytest

from khadbot.storage import windows

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing modes")


# ---------------------------------------------------------------------------
# read_bytes
# ---------------------------------------------------------------------------


def test_read_bytes_reads_the_whole_file(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"x" * 100_000)
    assert windows.read_bytes(path) == b"x" * 100_000


def test_read_bytes_of_a_missing_file_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        windows.read_bytes(tmp_path / "missing")


@windows_only
def test_read_bytes_of_a_directory_raises_permission_error_like_open(tmp_path):
    with pytest.raises(PermissionError):
        windows.read_bytes(tmp_path)


# ---------------------------------------------------------------------------
# replace
# ---------------------------------------------------------------------------


def test_replace_moves_the_new_file_onto_the_old(tmp_path):
    src, dst = tmp_path / "new.tmp", tmp_path / "f.bin"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    windows.replace(src, dst)
    assert dst.read_bytes() == b"new"
    assert not src.exists()


@windows_only
def test_replace_lands_while_a_reader_has_the_old_file_open(tmp_path):
    src, dst = tmp_path / "new.tmp", tmp_path / "f.bin"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    import msvcrt

    handle = windows._open_handle(dst, windows._GENERIC_READ)
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as reader:
        windows.replace(src, dst)  # os.replace would raise PermissionError here
        assert reader.read() == b"old"
    assert dst.read_bytes() == b"new"


@windows_only
def test_replace_still_conflicts_with_a_plain_open_reader(tmp_path):
    # Other code opening the file with ``open`` shares no delete access; the store retries these.
    src, dst = tmp_path / "new.tmp", tmp_path / "f.bin"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    with open(dst, "rb"), pytest.raises(PermissionError):
        windows.replace(src, dst)
    assert dst.read_bytes() == b"old"


@windows_only
def test_replace_falls_back_to_os_replace_without_posix_renames(tmp_path, monkeypatch):
    # An information class the file system rejects stands in for one without POSIX renames (ERROR_INVALID_PARAMETER).
    monkeypatch.setattr(windows, "_FILE_RENAME_INFO_EX", 9999)
    calls = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda s, d: (calls.append((s, d)), real_replace(s, d)))
    src, dst = tmp_path / "new.tmp", tmp_path / "f.bin"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    windows.replace(src, dst)
    assert calls == [(src, dst)]
    assert dst.read_bytes() == b"new"


def test_replace_of_a_missing_source_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        windows.replace(tmp_path / "missing", tmp_path / "f.bin")
