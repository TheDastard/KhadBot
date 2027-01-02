"""
tests/unit/scripts/data/test_upload_art.py

The art upload against a stand-in for the game reader (``export_files``) that writes small generated BLP files, with a
local blob store in a temporary folder: converted PNGs land under ``art/files/``, a rerun reads afresh and leaves
unchanged files alone, the index names every stored file and is written after them, a file that is unreadable, absent or
not convertible is reported while the rest go on (exit 1), a game that can't be read stops the run (exit 2), stale files
are reported and kept, and ``--dry-run`` writes nothing. No game, Node or network.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

import pytest
from helpers.scripts import load_script
from PIL import Image

from khadbot.storage import LocalBlobStore

upload = load_script("data", "upload_art")
client_data = sys.modules["client_data"]  # the module upload_art imported its errors from

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _blp(colour: tuple[int, int, int, int], size: tuple[int, int] = (8, 4)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, colour).convert("P").save(out, format="BLP")
    return out.getvalue()


class FakeGame:
    """
    ``export_files`` over ``files``: writes what it has, and says the rest are absent or, if in ``unreadable``,
    raises ``FilesUnreadable`` after writing every other file. Records each call's IDs and folder.
    """

    def __init__(
        self,
        files: dict[int, bytes],
        unreadable: dict[int, str] | None = None,
        skipped: list[str] | None = None,
    ) -> None:
        self.files = files
        self.unreadable = unreadable or {}
        self.skipped = skipped or []
        self.calls: list[list[int]] = []
        self.folders: list[Path] = []

    def export_files(self, fdids, out: Path):
        ids = list(fdids)
        self.calls.append(ids)
        self.folders.append(out)
        read = {}
        for fdid in ids:
            if fdid in self.files and fdid not in self.unreadable:
                read[fdid] = out / f"{fdid}.blp"
                read[fdid].write_bytes(self.files[fdid])
        absent = [fdid for fdid in ids if fdid not in self.files and fdid not in self.unreadable]
        found = client_data.Files(read, absent, self.skipped)
        if self.unreadable:
            raise client_data.FilesUnreadable(self.unreadable, found, "advice")
        return found


class RecordingStore(LocalBlobStore):
    """A local store that records the order of its writes."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.puts: list[str] = []

    def put(self, key: str, data: bytes) -> None:
        self.puts.append(key)
        super().put(key, data)


@pytest.fixture
def blobs(tmp_path: Path) -> RecordingStore:
    return RecordingStore(tmp_path / "data")


@pytest.fixture
def run(monkeypatch, blobs):
    """Upload ``ids`` from a stand-in game."""

    def _run(game: FakeGame, ids=(11, 22), **kwargs):
        monkeypatch.setattr(upload, "export_files", game.export_files)
        return upload.upload_art(ids, blobs, **kwargs)

    return _run


def _index(blobs) -> dict[str, str]:
    raw = blobs.get("art/index.json")
    assert raw is not None
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_converts_each_file_to_png_and_indexes_it_last(blobs, run) -> None:
    game = FakeGame({11: _blp((255, 0, 0, 255)), 22: _blp((0, 0, 255, 255), (4, 4))})
    report = run(game, ids=(22, 11, 22))

    assert (report.written, report.unchanged, report.failed) == ([11, 22], [], {})
    assert game.calls == [[11, 22]]  # one read for everything
    assert not game.folders[0].exists()  # the read files are removed afterwards
    png = blobs.get("art/files/11.png")
    assert png is not None
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG" and image.mode == "RGBA" and image.size == (8, 4)
    assert image.getpixel((0, 0)) == (255, 0, 0, 255)

    assert blobs.puts == ["art/files/11.png", "art/files/22.png", "art/index.json"]
    expected = {str(i): hashlib.sha256(blobs.get(f"art/files/{i}.png")).hexdigest()[:16] for i in (11, 22)}
    assert _index(blobs) == report.index == expected
    assert report.index_written and report.bytes_stored == sum(len(blobs.get(f"art/files/{i}.png")) for i in (11, 22))


def test_rerun_reads_afresh_and_skips_unchanged_files(blobs, run) -> None:
    game = FakeGame({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))})
    run(game)

    blobs.puts.clear()
    second = run(game)
    assert game.calls == [[11, 22], [11, 22]]
    assert (second.written, second.unchanged) == ([], [11, 22])
    assert blobs.puts == [] and not second.index_written

    game.files[22] = _blp((0, 0, 0, 255))  # a changed file is rewritten
    third = run(game)
    assert (third.written, third.unchanged) == ([22], [11])
    assert blobs.puts == ["art/files/22.png", "art/index.json"]


def test_a_failed_file_is_reported_and_the_rest_go_on(blobs, run) -> None:
    game = FakeGame(
        {11: _blp((255, 0, 0, 255)), 33: b"not an image"}, unreadable={44: "not on this disk in wow 1.0 (x)"}
    )
    report = run(game, ids=(11, 22, 33, 44))

    assert report.written == [11]
    assert report.failed[22] == "read failed: in no installed build"
    assert report.failed[33].startswith("convert failed:")
    assert report.failed[44] == "read failed: not on this disk in wow 1.0 (x)"
    assert _index(blobs).keys() == {"11"}


def test_an_absent_file_says_when_the_ptr_was_not_looked_at(run) -> None:
    game = FakeGame({11: _blp((255, 0, 0, 255))}, skipped=["wowxptr"])
    report = run(game)
    assert report.failed == {
        22: "read failed: in no installed build that was looked at (wowxptr is not installed, so it may be there)"
    }

    game.unreadable = {11: "damaged"}  # the same, when the reader also raises
    assert "wowxptr is not installed" in run(game).failed[22]


def test_a_game_that_cannot_be_read_stores_nothing(blobs, monkeypatch) -> None:
    def broken(fdids, out):
        raise client_data.ClientDataError("World of Warcraft was not found.")

    monkeypatch.setattr(upload, "export_files", broken)
    with pytest.raises(client_data.ClientDataError):
        upload.upload_art((11,), blobs)
    assert blobs.puts == []


def test_a_failed_file_stored_earlier_stays_indexed(blobs, run) -> None:
    run(FakeGame({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))}))
    report = run(FakeGame({11: _blp((255, 0, 0, 255))}))
    assert 22 in report.failed and _index(blobs).keys() == {"11", "22"}


def test_stale_files_are_reported_not_deleted(blobs, run) -> None:
    blobs.put("art/files/99.png", b"old")
    report = run(FakeGame({11: _blp((255, 0, 0, 255))}), ids=(11,))
    assert report.stale == ["art/files/99.png"]
    assert blobs.get("art/files/99.png") == b"old" and _index(blobs).keys() == {"11"}


def test_dry_run_writes_nothing_to_the_store(blobs, run) -> None:
    report = run(FakeGame({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))}), dry_run=True)
    assert report.written == [11, 22] and report.index == {}
    assert blobs.list("art/") == [] and blobs.puts == []


def test_main_exit_codes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path / "main_data"))
    monkeypatch.setenv("KHADBOT_STORAGE", "local")
    manifest = tmp_path / "art_files.yaml"
    manifest.write_text("portraits: {1: 11}\nachievements: {2: null}\nspells: {3: 22}\n", encoding="utf-8")
    game = FakeGame({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))})
    monkeypatch.setattr(upload, "export_files", game.export_files)

    assert upload.main(["--manifest", str(manifest)]) == 0
    stored = tmp_path / "main_data" / "art"
    assert (stored / "files" / "11.png").is_file() and (stored / "index.json").is_file()
    assert "wrote 2, unchanged 0, failed 0" in capsys.readouterr().out

    manifest.write_text("portraits: {1: 11}\nachievements: {}\nspells: {3: 44}\n", encoding="utf-8")
    assert upload.main(["--manifest", str(manifest)]) == 1
    out = capsys.readouterr().out
    assert "failed 44: read failed: in no installed build" in out and "art/files/22.png" in out  # 22 is now stale
    assert (
        "PARTIAL UPLOAD: the index lacks 1 of 2 manifest files (drawn as fallbacks until a rerun uploads them): 44\n"
        in out
    )

    def broken(fdids, out):
        raise upload.ClientDataError("there is no copy of wow.export")

    monkeypatch.setattr(upload, "export_files", broken)
    index = (stored / "index.json").read_bytes()
    assert upload.main(["--manifest", str(manifest)]) == 2
    assert "no copy of wow.export" in capsys.readouterr().err
    assert (stored / "index.json").read_bytes() == index

    manifest.write_text("portraits: []\n", encoding="utf-8")
    assert upload.main(["--manifest", str(manifest)]) == 2
