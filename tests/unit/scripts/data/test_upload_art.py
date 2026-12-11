"""
tests/unit/scripts/data/test_upload_art.py

The art upload against a stubbed wago.tools serving small generated BLP files, with a local blob store and download
cache in a temporary folder: converted PNGs land under ``art/files/``, a rerun leaves unchanged files alone and reuses
the cache, the index names every stored file and is written after them, a failed file is reported while the rest go
on (exit 1), stale files are reported and kept, and ``--dry-run`` writes nothing. No network.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import httpx
import pytest
from helpers.scripts import load_script
from PIL import Image

from khadbot.storage import LocalBlobStore

upload = load_script("data", "upload_art")

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _blp(colour: tuple[int, int, int, int], size: tuple[int, int] = (8, 4)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, colour).convert("P").save(out, format="BLP")
    return out.getvalue()


class FakeWago:
    """wago.tools' ``/api/casc/<fdid>``: serves ``files``, answers ``statuses`` first for an ID, records requests."""

    def __init__(self, files: dict[int, bytes], statuses: dict[int, list[int]] | None = None) -> None:
        self.files = files
        self.statuses = statuses or {}
        self.requests: list[int] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "wago.tools"
        fdid = int(request.url.path.removeprefix("/api/casc/"))
        self.requests.append(fdid)
        queued = self.statuses.get(fdid)
        if queued:
            return httpx.Response(queued.pop(0))
        if fdid not in self.files:
            return httpx.Response(404)
        return httpx.Response(200, content=self.files[fdid])

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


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
def cache(tmp_path: Path) -> Path:
    return tmp_path / "cache"


def _run(wago: FakeWago, cache: Path, blobs, ids=(11, 22), **kwargs):
    with wago.client() as http:
        return upload.upload_art(ids, http, cache, blobs, sleep=lambda _s: None, **kwargs)


def _index(blobs) -> dict[str, str]:
    raw = blobs.get("art/index.json")
    assert raw is not None
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_converts_each_file_to_png_and_indexes_it_last(blobs, cache) -> None:
    wago = FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 0, 255, 255), (4, 4))})
    report = _run(wago, cache, blobs)

    assert (report.written, report.unchanged, report.failed) == ([11, 22], [], {})
    png = blobs.get("art/files/11.png")
    assert png is not None
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG" and image.mode == "RGBA" and image.size == (8, 4)
    assert image.getpixel((0, 0)) == (255, 0, 0, 255)

    assert blobs.puts == ["art/files/11.png", "art/files/22.png", "art/index.json"]
    expected = {str(i): hashlib.sha256(blobs.get(f"art/files/{i}.png")).hexdigest()[:16] for i in (11, 22)}
    assert _index(blobs) == report.index == expected
    assert report.index_written and report.bytes_stored == sum(len(blobs.get(f"art/files/{i}.png")) for i in (11, 22))


def test_rerun_reuses_the_cache_and_skips_unchanged_files(blobs, cache) -> None:
    wago = FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))})
    _run(wago, cache, blobs)
    assert sorted(wago.requests) == [11, 22]
    assert sorted(p.name for p in cache.iterdir()) == ["11.blp", "22.blp"]

    blobs.puts.clear()
    second = _run(wago, cache, blobs)
    assert sorted(wago.requests) == [11, 22]  # nothing fetched again
    assert (second.written, second.unchanged) == ([], [11, 22])
    assert blobs.puts == [] and not second.index_written

    (cache / "22.blp").write_bytes(_blp((0, 0, 0, 255)))  # a changed file is rewritten
    third = _run(wago, cache, blobs)
    assert (third.written, third.unchanged) == ([22], [11])
    assert blobs.puts == ["art/files/22.png", "art/index.json"]


def test_a_failed_file_is_reported_and_the_rest_go_on(blobs, cache) -> None:
    wago = FakeWago({11: _blp((255, 0, 0, 255)), 33: b"not an image"})
    report = _run(wago, cache, blobs, ids=(11, 22, 33))

    assert report.written == [11]
    assert report.failed[22] == "fetch failed: HTTP 404"
    assert report.failed[33].startswith("convert failed:")
    assert wago.requests.count(22) == 1  # a 404 is not retried
    assert _index(blobs).keys() == {"11"}
    assert not (cache / "22.blp").exists() and not list(cache.glob("*.tmp"))


def test_retries_429_and_5xx_then_gives_up(blobs, cache) -> None:
    wago = FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))}, {11: [429, 503], 22: [500] * 9})
    waits: list[float] = []
    with wago.client() as http:
        report = upload.upload_art((11, 22), http, cache, blobs, sleep=waits.append)

    assert report.written == [11] and report.failed == {22: "fetch failed: HTTP 500"}
    assert wago.requests.count(11) == 3 and wago.requests.count(22) == upload.ATTEMPTS
    assert len(waits) == 2 + upload.ATTEMPTS - 1


def test_a_network_error_is_retried(blobs, cache) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, content=_blp((255, 0, 0, 255)))

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        report = upload.upload_art((11,), http, cache, blobs, sleep=lambda _s: None)
    assert report.written == [11] and calls == 2


def test_a_failed_file_stored_earlier_stays_indexed(blobs, cache) -> None:
    _run(FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))}), cache, blobs)
    for path in cache.iterdir():
        path.unlink()
    report = _run(FakeWago({11: _blp((255, 0, 0, 255))}), cache, blobs)
    assert 22 in report.failed and _index(blobs).keys() == {"11", "22"}


def test_stale_files_are_reported_not_deleted(blobs, cache) -> None:
    blobs.put("art/files/99.png", b"old")
    report = _run(FakeWago({11: _blp((255, 0, 0, 255))}), cache, blobs, ids=(11,))
    assert report.stale == ["art/files/99.png"]
    assert blobs.get("art/files/99.png") == b"old" and _index(blobs).keys() == {"11"}


def test_dry_run_writes_nothing_to_the_store(blobs, cache) -> None:
    report = _run(FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))}), cache, blobs, dry_run=True)
    assert report.written == [11, 22] and report.index == {}
    assert blobs.list("art/") == [] and blobs.puts == []


def test_main_exit_codes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path / "main_data"))
    monkeypatch.setenv("KHADBOT_STORAGE", "local")
    manifest = tmp_path / "art_files.yaml"
    manifest.write_text("portraits: {1: 11}\nachievements: {2: null}\nspells: {3: 22}\n", encoding="utf-8")
    wago = FakeWago({11: _blp((255, 0, 0, 255)), 22: _blp((0, 255, 0, 255))})
    monkeypatch.setattr(upload, "client", wago.client)

    assert upload.main(["--manifest", str(manifest)]) == 0
    stored = tmp_path / "main_data" / "art"
    assert (stored / "files" / "11.png").is_file() and (stored / "index.json").is_file()
    assert (tmp_path / "main_data" / "wago" / "files" / "22.blp").is_file()
    assert "wrote 2, unchanged 0, failed 0" in capsys.readouterr().out

    manifest.write_text("portraits: {1: 11}\nachievements: {}\nspells: {3: 44}\n", encoding="utf-8")
    assert upload.main(["--manifest", str(manifest)]) == 1
    out = capsys.readouterr().out
    assert "failed 44: fetch failed: HTTP 404" in out and "art/files/22.png" in out  # 22 is now stale
    assert (
        "PARTIAL UPLOAD: the index lacks 1 of 2 manifest files (drawn as fallbacks until a rerun uploads them): 44\n"
        in out
    )

    manifest.write_text("portraits: []\n", encoding="utf-8")
    assert upload.main(["--manifest", str(manifest)]) == 2
