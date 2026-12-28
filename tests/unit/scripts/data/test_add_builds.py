"""
tests/unit/scripts/data/test_add_builds.py

The script that adds players' builds to pulls stored without them (``encounter/ingest/add_builds.py`` does the work):
what it sends and writes, what it leaves alone, and the point limit. WCL is a stub client.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from helpers.encounter.synth import FIXTURES, SYNTH_FILTERS

from khadbot.encounter.ingest import fetch_report, process_pull_events
from khadbot.encounter.ingest.add_builds import BUILDS_SPEC
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.ingest.process import EventsOutcome
from khadbot.encounter.store import ParquetEventStore
from khadbot.wcl.client import WarcraftLogsAPIError

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "data" / "add_builds.py"
spec = importlib.util.spec_from_file_location("add_builds", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

SYNTH = "SYNTH01"
KEYS = [f"{SYNTH}:1", f"{SYNTH}:2"]


class Stub:
    """One player's build per fight asked for (``empty`` fights get none); every request costs ``cost`` points."""

    def __init__(self, cost: float = 3.0, *, fail: bool = False, empty: tuple[int, ...] = ()) -> None:
        self.cost, self.fail, self.empty = cost, fail, empty
        self.calls: list[dict] = []

    async def query(self, gql, variables=None, **_):
        self.calls.append(variables)
        if self.fail:
            raise WarcraftLogsAPIError("no access")
        rows = [
            {"type": "combatantinfo", "sourceID": 1, "specID": 65, "fight": f, "talentTree": [{"id": 7, "rank": 1}]}
            for f in variables["fightIDs"]
            if f not in self.empty
        ]
        return {"reportData": {"report": {"events": {"data": rows, "nextPageTimestamp": None}}}}

    async def rate_limit(self, **_) -> dict:
        return {"pointsSpentThisHour": self.cost * len(self.calls)}


@pytest.fixture
async def loaded(tmp_path, monkeypatch):
    """SYNTH01 fetched and processed as the jobs do, from a recording without ``CombatantInfo``."""
    monkeypatch.setattr("khadbot.encounter.ingest.fetch.asyncio.sleep", AsyncMock())
    shutil.copytree(FIXTURES / "wcl" / SYNTH, tmp_path / "raw" / SYNTH)
    for folder in (tmp_path / "raw" / SYNTH).rglob("CombatantInfo"):
        shutil.rmtree(folder)
    cache, store = RawPageCache(tmp_path / "raw"), ParquetEventStore(tmp_path / "events")
    out = await fetch_report(SYNTH, cache=cache, store=store, offline=True, **SYNTH_FILTERS)
    store.write_actors(SYNTH, out.actors)
    for pull in out.pulls:
        process_pull_events(store, cache, pull.pull_key)
    assert [store.builds(k) for k in KEYS] == [None, None]
    return cache, store


async def run(loaded, argv, client=None, answer="yes"):
    client, lines = client or Stub(), []
    code = await script.run(script.parse_args(argv), *loaded, client=client, ask=lambda _: answer, echo=lines.append)
    return code, client.calls, "\n".join(lines)


def others(store):
    return [(store.events_hash(k), store.positions_hash(k), store.facing_hash(k), store.truncated(k)) for k in KEYS]


async def test_a_dry_run_or_no_yes_sends_nothing(loaded):
    code, calls, out = await run(loaded, ["--dry-run"])
    assert code == 0 and calls == [] and "2 pulls, 1 requests" in out
    code, calls, _ = await run(loaded, ["--max-points", "50"], answer="y")
    assert code == 1 and calls == []


async def test_one_request_adds_every_pulls_builds_and_nothing_else(loaded):
    cache, store = loaded
    before = others(store)
    code, calls, out = await run(loaded, ["--max-points", "50"])
    assert code == 0 and [c["fightIDs"] for c in calls] == [[1, 2]] and "3 points (3 in all)" in out
    for key in KEYS:
        assert [(b.actor_id, b.spec_id, b.talents) for b in store.builds(key)] == [(1, 65, {7: 1})]
    assert others(store) == before
    # The pull's manifest names the new request, and a process job finds nothing to do.
    assert BUILDS_SPEC.key in {s.key for s in cache.manifest(SYNTH, 1).specs}
    assert [process_pull_events(store, cache, k) for k in KEYS] == [EventsOutcome.UNCHANGED] * 2
    code, calls, _ = await run(loaded, ["--max-points", "50"])
    assert code == 0 and calls == []


async def test_a_report_that_could_pass_the_limit_is_not_asked_for(loaded):
    code, calls, out = await run(loaded, ["--max-points", "9"])
    assert code == 1 and calls == [] and "left out" in out


async def test_a_failed_request_is_not_repeated_per_pull(loaded):
    code, calls, out = await run(loaded, ["--max-points", "50"], Stub(fail=True))
    assert code == 1 and all(c["fightIDs"] == [1, 2] for c in calls)
    assert "no access" in out and loaded[1].builds(KEYS[0]) is None


async def test_a_pull_the_log_names_nobody_in_stays_without_builds(loaded):
    cache, store = loaded
    code, _, out = await run(loaded, ["--max-points", "50"], Stub(empty=(2,)))
    assert code == 1 and "names no player" in out
    assert store.builds(KEYS[0]) and store.builds(KEYS[1]) is None
    assert not cache.is_complete(SYNTH, 2, BUILDS_SPEC)


async def test_cached_rows_need_no_client(loaded):
    cache, store = loaded
    row = {"type": "combatantinfo", "sourceID": 1, "specID": 65, "fight": 1}
    for fight in (1, 2):
        cache.write_page(SYNTH, fight, BUILDS_SPEC, 0, {"data": [row], "nextPageTimestamp": None})
        cache.mark_complete(SYNTH, fight, BUILDS_SPEC)
    code, calls, _ = await run(loaded, [])
    assert code == 0 and calls == [] and all(store.builds(k) for k in KEYS)
