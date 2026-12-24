"""
tests/unit/encounter/ingest/test_facing.py

Which way enemy units faced, through normalize, the store and ingest: whose facing a row holds, rows that disagree,
thinning, and that keeping it changes nothing a cached review depends on. A stored pull gets its table from its
cached pages, or goes without when they are gone. On a recorded pull the bosses face the players they swing at
(skipped when the Git LFS pages are not pulled).
"""

from __future__ import annotations

import hashlib
import math
import statistics

import orjson
import pytest
from helpers.encounter.events import BOSS, make_actors
from helpers.encounter.real_fixtures import REAL_REPORTS

from khadbot.encounter import store as store_module
from khadbot.encounter.analysis.positions import FacingIndex, position_at, to_world
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.ingest import EventsOutcome, FacingOutcome, add_facing, ingest_report, process_pull_events
from khadbot.encounter.ingest import process as process_module
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.ingest.normalize import FACING_THIN_MS, normalize_facing
from khadbot.encounter.store import FACING_SCHEMA, FACING_VERSION, ParquetEventStore, facing_hash
from khadbot.storage import LocalBlobStore

CODE = "SYNTH01"
KEY = "SYNTH01:1"
START = 100_000
PLAYER = 1


def _row(t: int, facing: int | None, *, actor: int = BOSS, instance: int | None = None, resource: int = 1) -> dict:
    side, other = ("source", "target") if resource == 1 else ("target", "source")
    row = {"timestamp": START + t, f"{side}ID": actor, f"{other}ID": PLAYER, "resourceActor": resource, "x": 0, "y": 0}
    if instance is not None:
        row[f"{side}Instance"] = instance
    return row if facing is None else {**row, "facing": facing}


def _facing(*rows: dict) -> list[tuple]:
    """``(actor_id, instance, t_ms, facing)`` of the table made from ``rows``, each on a page of its own."""
    table = normalize_facing({"Casts-Enemies": [{"data": [r]} for r in rows]}, make_actors(), START)
    assert dict(table.schema) == FACING_SCHEMA
    return table.select("actor_id", "instance", "t_ms", "facing").rows()


# ===========================================================================
# normalize_facing
# ===========================================================================


def test_the_facing_is_the_resource_actors_and_only_enemies_are_kept():
    assert _facing(
        _row(0, -200),
        _row(10, -300, resource=2, instance=3),
        _row(20, -400, actor=PLAYER),  # a player's own cast
        _row(30, None),
        {**_row(40, -500), "resourceActor": 0},
    ) == [(BOSS, 1, 0, -200), (BOSS, 3, 10, -300)]


def test_rows_that_disagree_at_one_moment_leave_it_unknown():
    same = _row(500, -200)
    assert _facing(same, same) == [(BOSS, 1, 500, -200)]
    assert _facing(same, _row(500, -210), same) == [(BOSS, 1, 500, None)]
    # A missing instance and instance 1 are one unit; instance 2 is another.
    assert _facing(same, _row(500, -210, instance=1)) == [(BOSS, 1, 500, None)]
    assert _facing(same, _row(500, -210, instance=2)) == [(BOSS, 1, 500, -200), (BOSS, 2, 500, -210)]


def test_every_change_is_kept_and_an_unchanged_facing_at_most_every_250_ms():
    rows = [_row(t, -200) for t in range(0, 600, 50)] + [_row(610, -201), _row(620, -200)]
    assert [(t, f) for _, _, t, f in _facing(*rows)] == [
        (0, -200),
        (FACING_THIN_MS, -200),
        (2 * FACING_THIN_MS, -200),
        (610, -201),
        (620, -200),
    ]


def test_no_facing_gives_an_empty_table():
    assert _facing() == [] and _facing(_row(0, None)) == []


# ===========================================================================
# Stored pulls
# ===========================================================================


@pytest.fixture
def facing_cache(synth_cache) -> RawPageCache:
    """SYNTH01's cached pages with a facing on every row that carries a position."""
    root = synth_cache.blobs.root
    for path in root.rglob("page_*.json"):
        page = orjson.loads(path.read_bytes())
        for e in page.get("data") or []:
            if "x" in e:
                e["facing"] = -158 - e["timestamp"] // 1_000 % 628
        path.write_bytes(orjson.dumps(page))
    return synth_cache


@pytest.fixture
async def stored(facing_cache, synth_ingest_kwargs, synth_store) -> ParquetEventStore:
    """SYNTH01 ingested from ``facing_cache``, with the fetch manifests a job leaves."""
    from khadbot.encounter.ingest import fetch_report

    options = {k: v for k, v in synth_ingest_kwargs.items() if k != "offline"}
    await fetch_report(CODE, **options, offline=True)
    result = await ingest_report(CODE, **synth_ingest_kwargs)
    assert not result.failed and facing_cache.manifest(CODE, 1) is not None
    return synth_store


def _edit_records(store: ParquetEventStore, **changes: object) -> None:
    """Set fields on every ``pulls.json`` record of SYNTH01; ``...`` removes the field."""
    key = store._pulls_key(CODE)
    records = orjson.loads(store.blobs.get(key))
    for rec in records:
        for name, value in changes.items():
            rec.pop(name, None)
            if value is not ...:
                rec[name] = value
    store.blobs.put(key, orjson.dumps(records))


def _forget_facing(store: ParquetEventStore) -> None:
    """Leave the store as it was before facings were kept."""
    _edit_records(store, facing_hash=..., facing_version=...)
    for fight in (1, 2):
        store.blobs.delete(store._facing_key(f"{CODE}:{fight}"))


def _files(store: ParquetEventStore) -> dict[str, str]:
    """The SHA-256 of every stored object but the facing tables and ``pulls.json``."""
    keys = [k for k in store.blobs.list("") if "/facing/" not in k and not k.endswith("/pulls.json")]
    return {k: hashlib.sha256(store.blobs.get(k)).hexdigest() for k in keys}


def _records(store: ParquetEventStore) -> list[dict]:
    """The ``pulls.json`` records without their facing fields."""
    records = orjson.loads(store.blobs.get(store._pulls_key(CODE)))
    return [{k: v for k, v in r.items() if not k.startswith("facing_")} for r in records]


async def test_ingest_stores_the_table_and_its_hash(stored):
    table = stored.facing(KEY)
    record = stored.stored_pull(KEY)
    assert not table.is_empty() and dict(table.schema) == FACING_SCHEMA
    assert stored.facing_hash(KEY) == record.facing_hash == facing_hash(table)
    assert record.facing_version == FACING_VERSION


async def test_a_record_from_before_facings_loads_and_has_none(stored):
    _forget_facing(stored)
    record = stored.stored_pull(KEY)
    assert (record.facing_hash, record.facing_version) == (None, None)
    assert stored.stored_pulls(CODE)[1] == record
    assert stored.facing_hash(KEY) is None and stored.facing(KEY).is_empty()
    assert dict(stored.facing(KEY).schema) == FACING_SCHEMA


async def test_a_process_job_adds_only_the_facing(stored, facing_cache, monkeypatch):
    table = stored.facing(KEY)
    _forget_facing(stored)
    files, records = _files(stored), _records(stored)

    def forbidden(*args, **kwargs):
        raise AssertionError("adding the facing must not normalize the events")

    with monkeypatch.context() as m:
        m.setattr(process_module, "normalize_pull_with_positions", forbidden)
        assert process_pull_events(stored, facing_cache, KEY) is EventsOutcome.UNCHANGED
        assert stored.facing(KEY).equals(table)
        assert (_files(stored), _records(stored)) == (files, records)
        # Now that it is stored, no page is read.
        m.setattr(RawPageCache, "pages", forbidden)
        assert process_pull_events(stored, facing_cache, KEY) is EventsOutcome.UNCHANGED


async def test_a_pull_normalized_again_to_the_same_events_adds_only_the_facing(stored, facing_cache):
    table, fingerprint = stored.facing(KEY), stored.input_fingerprint(KEY)
    _forget_facing(stored)
    files, records = _files(stored), _records(stored)
    _edit_records(stored, input_fingerprint=None)
    assert process_pull_events(stored, facing_cache, KEY) is EventsOutcome.UNCHANGED
    assert stored.facing(KEY).equals(table) and stored.input_fingerprint(KEY) == fingerprint
    assert _files(stored) == files and _records(stored)[0] == records[0]


async def test_the_facing_changes_no_records_and_none_of_their_inputs(stored, facing_cache, synth_enc_root):
    """What a cached review and the read models are made from is the same without it and with it."""
    _forget_facing(stored)
    before = EncounterData(stored, enc_root=synth_enc_root).records(KEY)
    assert add_facing(stored, facing_cache, KEY) is FacingOutcome.WRITTEN
    after = EncounterData(stored, enc_root=synth_enc_root).records(KEY)
    assert after is not before
    assert after.digest.produced_from == before.digest.produced_from
    assert after.digest.model_dump_json() == before.digest.model_dump_json()


async def test_add_facing_leaves_a_pull_alone_that_a_process_job_would_rewrite(stored, facing_cache):
    """Stored before a change to normalize: its hashes no longer match what its pages give, and stay."""
    _forget_facing(stored)
    _edit_records(stored, events_hash="old", positions_hash="old", builds_hash="old", input_fingerprint="old")
    files, records = _files(stored), _records(stored)
    assert add_facing(stored, facing_cache, KEY) is FacingOutcome.WRITTEN
    assert not stored.facing(KEY).is_empty()
    assert (_files(stored), _records(stored)) == (files, records)
    assert add_facing(stored, facing_cache, KEY) is FacingOutcome.CURRENT
    assert stored.facing_hash(f"{CODE}:2") is None  # the report's other pull is not touched


async def test_a_new_facing_version_works_the_table_out_again(stored, facing_cache, monkeypatch):
    for module in (store_module, process_module):
        monkeypatch.setattr(module, "FACING_VERSION", FACING_VERSION + 1)
    records = _records(stored)
    assert add_facing(stored, facing_cache, KEY) is FacingOutcome.WRITTEN
    assert stored.stored_pull(KEY).facing_version == FACING_VERSION + 1 and _records(stored) == records


@pytest.mark.parametrize("had_facing", [True, False])
@pytest.mark.parametrize("gone", ["everything", "pages"])
async def test_without_raw_pages_a_pull_keeps_what_it_has(stored, facing_cache, had_facing, gone):
    if not had_facing:
        _forget_facing(stored)
    else:
        _edit_records(stored, facing_version=0)  # out of date, but there is nothing to redo it from
    table = stored.facing(KEY)
    for path in [p for p in (facing_cache.blobs.root / CODE / "1").rglob("*") if p.is_file()]:
        if gone == "everything" or path.name.startswith("page_"):
            path.unlink()
    assert add_facing(stored, facing_cache, KEY) is FacingOutcome.NO_PAGES
    if gone == "everything":
        assert process_pull_events(stored, facing_cache, KEY) is EventsOutcome.KEPT
    assert stored.facing(KEY).equals(table) and table.is_empty() is not had_facing
    assert not stored.events(KEY).is_empty() and not stored.positions(KEY).is_empty()


def test_a_pull_that_is_not_stored(synth_store, synth_cache):
    with pytest.raises(KeyError):
        add_facing(synth_store, synth_cache, KEY)
    with pytest.raises(KeyError):
        synth_store.set_facing(KEY, store_module.empty_facing())
    assert synth_store.blobs.list("") == []


async def test_writing_a_pull_without_facing_removes_a_stale_table(stored):
    pull = stored.pulls(CODE)[0]
    stored.write_pull(pull, stored.events(KEY), stored.events_hash(KEY))
    assert stored.facing_hash(KEY) is None and not stored.blobs.exists(stored._facing_key(KEY))


# ===========================================================================
# A recorded pull
# ===========================================================================

REAL_KEY = "H7z1fqDXjRTFnbtg:10"


@pytest.mark.skipif("H7z1fqDXjRTFnbtg" not in REAL_REPORTS, reason="real WCL fixtures not pulled from Git LFS")
def test_recorded_bosses_face_the_player_they_swing_at(real_events):
    store = ParquetEventStore(LocalBlobStore(real_events))
    positions, facings = store.positions(REAL_KEY), FacingIndex(store.facing(REAL_KEY))
    actors = {a.actor_id: a.kind for a in store.actors(REAL_KEY.partition(":")[0])}
    swings = store.events(REAL_KEY).filter(data_type="Threat", type="cast").to_dicts()
    off: list[float] = []
    for e in swings:
        t, boss = e["t_ms"], e["source_id"]
        if actors.get(boss) not in ("boss", "npc") or actors.get(e["target_id"]) != "player":
            continue
        facing = facings.at(boss, e["source_instance"], t, max_age_ms=FACING_THIN_MS)
        here = position_at(positions, [boss], t, instance=e["source_instance"], max_age_ms=0)
        there = position_at(positions, [e["target_id"]], t, max_age_ms=300)
        if facing is None or here is None or there is None:
            continue
        x, y = to_world(there.x - here.x, there.y - here.y)
        turn = (facing.heading - math.atan2(y, x) + math.pi) % (2 * math.pi) - math.pi
        off.append(abs(math.degrees(turn)))
    assert len(off) >= 10
    assert statistics.median(off) < 3
