"""
tests/unit/storage/test_compressed_local.py

The local data directory's store (``local_blob_store``): ``raw/`` is written compressed, and a data directory written
before that keeps working. Its uncompressed raw objects stay readable and listed with their stored sizes, so the
ingest input fingerprints of already-ingested pulls still match and a second ingest skips them; rewriting or deleting
a key replaces or removes the plain copy too.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest
import zstandard
from helpers.encounter.synth import SYNTH_DEFENSIVE_COOLDOWN_IDS, SYNTH_ENEMY_CAST_IDS, SYNTH_OFFENSIVE_COOLDOWN_IDS

from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest import process as process_module
from khadbot.encounter.ingest.fetch import RawPageCache, input_fingerprint, specs_for
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.store import ParquetEventStore
from khadbot.storage import CompressedBlobStore, LocalBlobStore, local_blob_store

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "encounter" / "wcl"
CODE = "SYNTH01"


@pytest.fixture
def legacy_dir(tmp_path) -> Path:
    """A data directory whose raw pages were written uncompressed (SYNTH01's recorded pages, copied as they are)."""
    shutil.copytree(FIXTURES / CODE, tmp_path / "raw" / CODE)
    return tmp_path


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def test_new_raw_objects_are_compressed_and_the_rest_are_not(tmp_path):
    blobs = local_blob_store(tmp_path)
    assert isinstance(blobs, CompressedBlobStore) and blobs.read_plain
    page = b'{"data": [' + b'{"type": "damage", "amount": 1000},' * 500 + b"{}]}"
    blobs.put("raw/ABC/1/Deaths/none/page_000.json", page)
    blobs.put("records/ABC/1.json", b"{}")
    stored = tmp_path / "raw" / "ABC" / "1" / "Deaths" / "none" / "page_000.json.zst"
    assert zstandard.ZstdDecompressor().decompress(stored.read_bytes()) == page
    assert stored.stat().st_size < len(page) / 10
    assert (tmp_path / "records" / "ABC" / "1.json").read_bytes() == b"{}"
    assert blobs.get("raw/ABC/1/Deaths/none/page_000.json") == page


def test_plain_raw_objects_are_read_listed_and_sized_as_stored(legacy_dir):
    plain = LocalBlobStore(legacy_dir)
    blobs = local_blob_store(legacy_dir)
    keys = plain.list("raw/")
    assert keys and blobs.list("raw/") == keys
    assert blobs.list_info("raw/") == plain.list_info("raw/")
    assert all(blobs.exists(k) and blobs.get(k) == plain.get(k) for k in keys)


def test_put_replaces_a_plain_copy_and_delete_removes_both(legacy_dir):
    blobs = local_blob_store(legacy_dir)
    key = f"raw/{CODE}/report.json"
    path = legacy_dir / "raw" / CODE / "report.json"
    assert path.exists()
    blobs.put(key, b'{"new": true}')
    assert not path.exists() and path.with_name("report.json.zst").exists()
    assert blobs.get(key) == b'{"new": true}'
    assert blobs.list(f"raw/{CODE}/report.json") == [key]
    blobs.delete(key)
    assert not blobs.exists(key) and blobs.get(key) is None


def test_a_left_over_plain_twin_is_hidden_behind_the_compressed_object(tmp_path):
    blobs = local_blob_store(tmp_path)
    blobs.put("raw/ABC/_complete", b"")
    LocalBlobStore(tmp_path).put("raw/ABC/_complete", b"truncated")  # a rewrite that stopped half way
    assert blobs.get("raw/ABC/_complete") == b""
    assert blobs.list("raw/") == ["raw/ABC/_complete"]
    [info] = blobs.list_info("raw/")
    assert info.size == (tmp_path / "raw" / "ABC" / "_complete.zst").stat().st_size
    blobs.delete("raw/ABC/_complete")
    assert list((tmp_path / "raw" / "ABC").iterdir()) == []


# ---------------------------------------------------------------------------
# Ingest over an existing data directory
# ---------------------------------------------------------------------------


def _parts(cache: RawPageCache):
    pulls, actors = parse_report_meta(CODE, cache.report_meta(CODE))
    pull = next(p for p in pulls if p.fight_id == 1)
    specs = specs_for(
        SYNTH_DEFENSIVE_COOLDOWN_IDS, SYNTH_ENEMY_CAST_IDS[pull.encounter_id], SYNTH_OFFENSIVE_COOLDOWN_IDS
    )
    return pull, specs, actors


def test_input_fingerprints_do_not_change(legacy_dir):
    before = RawPageCache(LocalBlobStore(legacy_dir))
    after = RawPageCache(local_blob_store(legacy_dir))
    pull, specs, actors = _parts(before)
    fingerprint = input_fingerprint(before, pull, specs, actors)
    assert fingerprint is not None
    assert input_fingerprint(after, pull, specs, actors) == fingerprint


def test_pulls_ingested_before_are_skipped_after(legacy_dir, monkeypatch):
    def ingest(blobs) -> None:
        cache = RawPageCache(blobs)
        pulls, _ = parse_report_meta(CODE, cache.report_meta(CODE))
        result = asyncio.run(
            ingest_report(
                CODE,
                [p.fight_id for p in pulls],
                store=ParquetEventStore(blobs),
                cache=cache,
                offline=True,
                defensive_spell_ids=SYNTH_DEFENSIVE_COOLDOWN_IDS,
                enemy_cast_ids=SYNTH_ENEMY_CAST_IDS,
                offensive_spell_ids=SYNTH_OFFENSIVE_COOLDOWN_IDS,
            )
        )
        assert not result.failed, result.failed

    ingest(LocalBlobStore(legacy_dir))
    calls: list[int] = []
    real = process_module.normalize_pull_with_positions
    monkeypatch.setattr(
        process_module, "normalize_pull_with_positions", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    ingest(local_blob_store(legacy_dir))
    assert calls == []
