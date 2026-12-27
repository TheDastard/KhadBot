"""
tests/unit/scripts/data/test_record_wcl_fixture.py

The fixture recorder against a fake WCL built from SYNTH01's pages: it records every spec per pull and, with
batching, one stream per batched spec kept under ``batch/``; a rerun requests nothing; WCL replay serves an ingest of
the recording in production's shape (batched across the pulls), and the batched ingest gives the same events as the
per-pull pages and as SYNTH01 itself. No network: the fake is an ``httpx`` transport.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import httpx
import pytest
from helpers.scripts import load_script
from helpers.wcl.replay import SYNTH_FILTERS, WCL_FIXTURES, guard_network, replay_client

from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import BATCHED_SPEC_KEYS, RawPageCache, filter_hash
from khadbot.encounter.ingest.pipeline import _report_meta
from khadbot.encounter.store import ParquetEventStore
from khadbot.wcl.client import GRAPHQL_CLIENT_URL, TOKEN_URL
from khadbot.wcl.replay import ReplayTransport, fights_hash

script = load_script("data", "record_wcl_fixture")

CODE = "SYNTH01"
SOURCE = WCL_FIXTURES / CODE
PAGE_ROWS = 4  # small pages, so per-pull specs and batch streams both paginate
_IDS = re.compile(r"^ability\.id IN \(([\d,]+)\)$")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = guard_network(monkeypatch)
    yield
    assert attempts == []


# ---------------------------------------------------------------------------
# A fake WCL: SYNTH01's rows, filtered and paged per request
# ---------------------------------------------------------------------------


@cache  # every page of every request asks again; callers only read the rows
def _rows(fight: int, dir_name: str) -> list[dict]:
    """
    Every recorded row of one fight's data type, whichever filter recorded it, once each. SYNTH01's rows have no
    ``fight``; WCL's rows always do (``docs/wcl/probes.md``, cross-fight batching), so the fake adds it.
    """
    seen: dict[str, dict] = {}
    for page in sorted((SOURCE / str(fight) / dir_name).glob("*/page_*.json")):
        for row in json.loads(page.read_bytes())["data"]:
            row = {**row, "fight": fight}
            seen.setdefault(json.dumps(row, sort_keys=True), row)
    return list(seen.values())


class FakeWcl(httpx.AsyncBaseTransport):
    """Answers the token request, report metadata and events pages; records every events request's fights."""

    def __init__(self) -> None:
        self.meta = json.loads((SOURCE / "report.json").read_bytes())
        self.events_requests: list[list[int]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        url = str(request.url.copy_with(query=None))
        if url == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "fake", "token_type": "Bearer", "expires_in": 3600})
        assert url == GRAPHQL_CLIENT_URL
        body = json.loads(request.content)
        variables = body["variables"]
        if "GetReportMeta" in body["query"]:
            return httpx.Response(200, json={"data": {"reportData": {"report": self.meta}}})
        assert "GetEventsPage" in body["query"]
        return httpx.Response(200, json={"data": {"reportData": {"report": {"events": self._events(variables)}}}})

    def _events(self, v: dict[str, Any]) -> dict:
        fights = sorted(v["fightIDs"])
        self.events_requests.append(fights)
        dir_name = v["dataType"] if v["hostility"] == "Friendlies" else f"{v['dataType']}-{v['hostility']}"
        rows = [r for f in fights for r in _rows(f, dir_name)]
        if v.get("filter"):
            match = _IDS.match(v["filter"])
            assert match, v["filter"]
            ids = {int(i) for i in match.group(1).split(",")}
            rows = [r for r in rows if r.get("abilityGameID") in ids]
        rows = sorted(
            (r for r in rows if v["startTime"] <= r["timestamp"] <= v["endTime"]), key=lambda r: r["timestamp"]
        )
        end = min(PAGE_ROWS, len(rows))
        while end < len(rows) and rows[end]["timestamp"] == rows[end - 1]["timestamp"]:
            end += 1  # never split one millisecond across pages
        nxt = rows[end]["timestamp"] if end < len(rows) else None
        return {"data": rows[:end], "nextPageTimestamp": nxt}


async def _record(out: Path, fake: FakeWcl, *, batch: bool):
    cache = script.RecordingCache(out)
    async with replay_client(fake) as client:  # type: ignore[arg-type]
        meta = await _report_meta(client, cache, CODE, offline=False)
        plan = script.plan_recording(cache, CODE, meta, None, SYNTH_FILTERS, batch=batch, max_fights=25)
        await script.record(client, cache, plan, echo=lambda _line: None)
    return cache, meta, plan


def _hashes(store: ParquetEventStore) -> dict[str, str | None]:
    return {p.pull_key: store.events_hash(p.pull_key) for p in store.pulls(CODE)}


# ---------------------------------------------------------------------------
# Plan and recording
# ---------------------------------------------------------------------------


async def test_records_every_spec_per_pull_and_keeps_the_batch_streams(tmp_path):
    fake = FakeWcl()
    cache, meta, plan = await _record(tmp_path, fake, batch=True)

    batched = {s.key for specs in plan.specs.values() for s in specs if s.key in BATCHED_SPEC_KEYS}
    assert {s.spec.key for s in plan.streams} == batched
    assert all(s.fights == [1, 2] for s in plan.streams)
    for stream in plan.streams:
        directory = tmp_path / CODE / "batch" / stream.spec.dir_name / filter_hash(stream.spec.filter_expression)
        assert sorted((directory / fights_hash([1, 2])).glob("page_*.json"))
    for fight, specs in plan.specs.items():
        for spec in specs:
            assert cache.is_complete(CODE, fight, spec), (fight, spec.key)
    # Per pull first, then one request (or more pages) per stream; no pull's own entry came from a stream.
    singles = [r for r in fake.events_requests if len(r) == 1]
    assert fake.events_requests[: len(singles)] == singles
    assert len(fake.events_requests) - len(singles) >= len(plan.streams)

    again = script.plan_recording(cache, CODE, meta, None, SYNTH_FILTERS, batch=True, max_fights=25)
    assert again.requests == 0 and not again.missing_streams


async def test_a_recording_beside_older_pages_requests_only_what_is_missing(tmp_path):
    fake = FakeWcl()
    await _record(tmp_path, fake, batch=False)
    first = len(fake.events_requests)

    wider = {**SYNTH_FILTERS, "defensive_spell_ids": [*SYNTH_FILTERS["defensive_spell_ids"], 900312]}
    cache = script.RecordingCache(tmp_path)
    plan = script.plan_recording(cache, CODE, cache.report_meta(CODE), [1], wider, batch=False, max_fights=25)

    assert first > 0
    assert [s.key for s in plan.missing[1]] == ["Buffs"] and plan.requests == 1


def test_an_unknown_fight_is_refused(tmp_path):
    meta = json.loads((SOURCE / "report.json").read_bytes())
    with pytest.raises(ValueError, match="no encounter pull 9"):
        script.plan_recording(RawPageCache(tmp_path), CODE, meta, [1, 9], SYNTH_FILTERS, batch=True, max_fights=25)


def test_a_single_pull_has_no_batch_stream(tmp_path):
    meta = json.loads((SOURCE / "report.json").read_bytes())
    plan = script.plan_recording(RawPageCache(tmp_path), CODE, meta, [2], SYNTH_FILTERS, batch=True, max_fights=25)
    assert plan.streams == [] and plan.requests == len(plan.specs[2])


def test_encounter_ids_replace_every_encounters_filter(monkeypatch):
    monkeypatch.setattr(script, "configured_filters", lambda: {"enemy_cast_ids": {1: [5]}})
    args = script.argparse.Namespace(defensive_ids="7,8", offensive_ids=None, encounter_ids="3")
    filters = script.filters_from_args(args)
    assert filters["defensive_spell_ids"] == [7, 8]
    assert filters["enemy_cast_ids"].get(90001) == [3] and filters["enemy_cast_ids"].get(1) == [3]


# ---------------------------------------------------------------------------
# Replay of a production-shape recording
# ---------------------------------------------------------------------------


class CountingReplay(ReplayTransport):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.events_fights: list[list[int]] = []

    def _events(self, code: str, meta: dict, variables: dict[str, Any]) -> bytes:
        self.events_fights.append(sorted(variables["fightIDs"]))
        return super()._events(code, meta, variables)


async def test_replay_serves_a_batched_ingest_with_the_per_pull_events(tmp_path):
    await _record(tmp_path / "rec", FakeWcl(), batch=True)

    transport = CountingReplay(tmp_path / "rec")
    batched = ParquetEventStore(tmp_path / "batched")
    async with replay_client(transport) as client:
        result = await ingest_report(
            CODE, store=batched, cache=RawPageCache(tmp_path / "job"), client=client, **SYNTH_FILTERS
        )
    assert not result.failed
    multi = [f for f in transport.events_fights if len(f) > 1]
    assert multi and all(f == [1, 2] for f in multi)
    assert not list((tmp_path / "job").rglob("batch/**/page_*.json"))  # ingest split and deleted its streams

    per_pull = ParquetEventStore(tmp_path / "per_pull")
    await ingest_report(CODE, store=per_pull, cache=RawPageCache(tmp_path / "rec"), offline=True, **SYNTH_FILTERS)
    original = ParquetEventStore(tmp_path / "original")
    await ingest_report(CODE, store=original, cache=RawPageCache(WCL_FIXTURES), offline=True, **SYNTH_FILTERS)

    assert _hashes(batched) == _hashes(per_pull) == _hashes(original)
    assert len(_hashes(batched)) == 2 and all(_hashes(batched).values())


async def test_a_batched_ingest_of_pulls_with_no_recorded_stream_falls_back_per_pull(tmp_path):
    await _record(tmp_path / "rec", FakeWcl(), batch=False)

    transport = CountingReplay(tmp_path / "rec")
    store = ParquetEventStore(tmp_path / "events")
    async with replay_client(transport) as client:
        result = await ingest_report(
            CODE, store=store, cache=RawPageCache(tmp_path / "job"), client=client, **SYNTH_FILTERS
        )
    original = ParquetEventStore(tmp_path / "original")
    await ingest_report(CODE, store=original, cache=RawPageCache(WCL_FIXTURES), offline=True, **SYNTH_FILTERS)

    assert not result.failed
    assert any(len(f) > 1 for f in transport.events_fights)  # asked batched, refused, then per pull
    assert _hashes(store) == _hashes(original)


def test_points_line_subtracts_the_reads_own_point():
    assert script.points_line(10, 27) == "points spent: 16 (counter 10 -> 27; a reset in between voids this)"
    assert "unknown" in script.points_line(None, 27)
