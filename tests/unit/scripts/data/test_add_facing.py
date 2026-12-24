"""
tests/unit/scripts/data/test_add_facing.py

scripts/data/add_facing.py on a data directory loaded before facings were kept: a dry run counts the pulls that would
change and writes nothing, a run adds their tables and nothing else, a second run finds nothing to do, and a pull that
fails or whose hashes change is reported (exit 1).
"""

from __future__ import annotations

import hashlib
import shutil

import orjson
import pytest
from helpers.encounter.synth import FIXTURES, SYNTH_FILTERS
from helpers.scripts import load_script

from khadbot.encounter.ingest import fetch_report, process_pull_events
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import ParquetEventStore
from khadbot.storage import LocalBlobStore, local_blob_store

script = load_script("data", "add_facing")

CODE = "SYNTH01"
KEYS = [f"{CODE}:1", f"{CODE}:2"]


@pytest.fixture
async def data_dir(tmp_path, monkeypatch):
    """A data directory with SYNTH01 fetched and processed, then every facing removed, as the configured store."""
    shutil.copytree(FIXTURES / "wcl" / CODE, tmp_path / "raw" / CODE)
    blobs = local_blob_store(tmp_path)
    store, cache = ParquetEventStore(blobs), RawPageCache(blobs)
    await fetch_report(CODE, store=store, cache=cache, offline=True, **SYNTH_FILTERS)
    for key in KEYS:
        process_pull_events(store, cache, key)
    path = tmp_path / "events" / CODE / "pulls.json"
    records = orjson.loads(path.read_bytes())
    for rec in records:
        del rec["facing_hash"], rec["facing_version"]
        rec["events_hash"] = "from before a change to normalize"
    path.write_bytes(orjson.dumps(records))
    shutil.rmtree(tmp_path / "events" / CODE / "facing")
    monkeypatch.setattr(script.wiring, "blob_store", lambda: blobs)
    monkeypatch.setattr(script.wiring, "event_store", lambda b: ParquetEventStore(b))
    return tmp_path


def _tree(root) -> dict[str, str]:
    """The SHA-256 of every file."""
    blobs = LocalBlobStore(root)
    return {k: hashlib.sha256(blobs.get(k)).hexdigest() for k in blobs.list("")}


def _pull_records(root) -> list[dict]:
    return orjson.loads((root / "events" / CODE / "pulls.json").read_bytes())


def test_a_dry_run_counts_and_writes_nothing(data_dir, capsys):
    before = _tree(data_dir)
    assert script.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would add facings to 2 pulls; 0 already had them, 0 have no raw pages left, 0 failed" in out
    assert "hashes changed on 0 pulls" in out
    assert _tree(data_dir) == before


def test_a_run_adds_the_tables_and_nothing_else(data_dir, capsys):
    before, old = _tree(data_dir), _pull_records(data_dir)
    assert script.main([]) == 0
    assert "added facings to 2 pulls" in capsys.readouterr().out
    after = _tree(data_dir)
    changed = {k for k in after if after[k] != before.get(k)}
    assert changed == {f"events/{CODE}/pulls.json", *(f"events/{CODE}/facing/{n}.parquet" for n in (1, 2))}
    assert [{k: v for k, v in r.items() if not k.startswith("facing_")} for r in _pull_records(data_dir)] == old

    assert script.main(["--report", CODE]) == 0
    assert "added facings to 0 pulls; 2 already had them" in capsys.readouterr().out
    assert _tree(data_dir) == after


def test_a_pull_without_raw_pages_is_counted(data_dir, capsys):
    shutil.rmtree(data_dir / "raw" / CODE / "1")
    assert script.main([]) == 0
    assert "added facings to 1 pulls; 0 already had them, 1 have no raw pages left" in capsys.readouterr().out


def test_a_failure_and_a_changed_hash_are_reported_and_the_rest_go_on(data_dir, monkeypatch, capsys):
    real = script.add_facing

    def broken(store, cache, key):
        if key == KEYS[0]:
            pull = store.pulls(CODE)[0]
            store.write_pull(pull, store.events(key), "another job's")
            raise ValueError("unreadable page")
        return real(store, cache, key)

    monkeypatch.setattr(script, "add_facing", broken)
    assert script.main([]) == 1
    captured = capsys.readouterr()
    assert f"failed: {KEYS[0]}: ValueError: unreadable page" in captured.err
    assert f"hash changed while running (another job writing this pull?): {KEYS[0]}" in captured.err
    assert "added facings to 1 pulls" in captured.out and "changed on 1 pulls" in captured.out


def test_an_unknown_report_fails(data_dir, capsys):
    assert script.main(["--report", "NOPE"]) == 1
    assert "failed: NOPE: no stored pulls" in capsys.readouterr().err
