"""
tests/unit/encounter/ingest/test_fixture_ingest.py

Ingest of the recorded fixtures through WCL replay (``tests/helpers/encounter/real_fixtures.py``): which reports count
as recorded (Git LFS pointers and metadata-only reports do not), which fights have pages, and that ``ingest_recording``
runs the normal ingest on replay, per pull, with nothing sent off the machine and nothing written under the recordings.
Its result matches an offline ingest of the same pages from a raw page cache.
"""

from __future__ import annotations

import shutil

from helpers.encounter.real_fixtures import (
    SYNTHETIC_REPORTS,
    WCL_FIXTURES,
    ingest_recording,
    ingest_synth,
    is_recorded,
    recorded_fights,
    recorded_reports,
)
from helpers.encounter.synth import SYNTH_FILTERS
from helpers.wcl.replay import guard_network

from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import ParquetEventStore

POINTER = b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12\n"


def _report(root, code, body: bytes, fights=()):
    (root / code).mkdir(parents=True)
    (root / code / "report.json").write_bytes(body)
    for f in fights:
        (root / code / str(f)).mkdir()


def _files(root) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_lfs_pointers_and_missing_metadata_are_not_recorded(tmp_path):
    _report(tmp_path, "REAL", b'{"title": "x"}', fights=[3, 12])
    _report(tmp_path, "POINTER", POINTER)
    _report(tmp_path, "METAONLY", b'{"title": "listed by a search"}')
    (tmp_path / "NOMETA").mkdir()
    (tmp_path / "notes.txt").write_text("not a report")
    assert is_recorded(tmp_path, "REAL")
    assert not is_recorded(tmp_path, "POINTER")
    assert not is_recorded(tmp_path, "NOMETA")
    assert recorded_reports(tmp_path) == ["REAL"]
    assert recorded_fights(tmp_path, "REAL") == [3, 12]


def test_synthetic_reports_are_excluded_by_default(tmp_path):
    _report(tmp_path, "SYNTH01", b"{}", fights=[1])
    _report(tmp_path, "REAL", b"{}", fights=[1])
    assert SYNTHETIC_REPORTS == ("SYNTH01",)
    assert recorded_reports(tmp_path) == ["REAL"]
    assert recorded_reports(tmp_path, exclude=()) == ["REAL", "SYNTH01"]
    assert recorded_reports(tmp_path / "missing") == []


# ---------------------------------------------------------------------------
# Ingest through replay
# ---------------------------------------------------------------------------


async def test_synth_is_ingested_through_replay_like_an_offline_ingest_of_its_pages(tmp_path, monkeypatch):
    attempts = guard_network(monkeypatch)
    root = tmp_path / "recorded"
    shutil.copytree(WCL_FIXTURES / "SYNTH01", root / "SYNTH01")
    before = _files(root)

    replayed = ParquetEventStore(tmp_path / "replayed")
    result = await ingest_synth(replayed, root=root)
    assert not result.failed and sorted(result.pulls) == ["SYNTH01:1", "SYNTH01:2"]
    assert attempts == []
    assert _files(root) == before  # the recordings are only read

    offline = ParquetEventStore(tmp_path / "offline")
    direct = await ingest_report(
        "SYNTH01", store=offline, cache=RawPageCache(root), offline=True, batch=False, **SYNTH_FILTERS
    )
    assert not direct.failed
    assert {k: replayed.events_hash(k) for k in result.pulls} == {k: offline.events_hash(k) for k in direct.pulls}


async def test_the_fetched_pages_go_to_the_given_cache(tmp_path, monkeypatch):
    guard_network(monkeypatch)
    cache = RawPageCache(tmp_path / "raw")
    store = ParquetEventStore(tmp_path / "events")
    result = await ingest_synth(store, [2], cache=cache)
    assert result.pulls == ["SYNTH01:2"]
    assert cache.report_meta("SYNTH01") is not None
    assert any((tmp_path / "raw" / "SYNTH01" / "2").rglob("page_000.json"))
    assert not (tmp_path / "raw" / "SYNTH01" / "1").exists()


async def test_a_filter_nobody_recorded_fails_its_pull(tmp_path, monkeypatch):
    guard_network(monkeypatch)
    store = ParquetEventStore(tmp_path / "events")
    result = await ingest_recording(
        "SYNTH01", store, [1], filters={**SYNTH_FILTERS, "defensive_spell_ids": [1]}, root=WCL_FIXTURES
    )
    assert result.pulls == []
    assert "WCL replay has no recorded pages" in result.failed["SYNTH01:1"]
