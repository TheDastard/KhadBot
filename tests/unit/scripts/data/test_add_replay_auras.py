"""
tests/unit/scripts/data/test_add_replay_auras.py

The script that adds the replay's aura tables to loaded pulls: it lists and estimates before anything is sent, sends
nothing on a dry run or without a typed ``yes``, and adds the tables once confirmed. WCL is a stub client.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest
from helpers.encounter.synth import FIXTURES, SYNTH_FILTERS

from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import ParquetEventStore

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "data" / "add_replay_auras.py"
spec = importlib.util.spec_from_file_location("add_replay_auras", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


class Stub:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def query(self, gql, variables=None, **_):
        self.calls.append(variables)
        return {"reportData": {"report": {"events": {"data": [], "nextPageTimestamp": None}}}}

    async def rate_limit(self, **_) -> dict:
        return {"pointsSpentThisHour": 0.0}


@pytest.fixture
async def loaded(tmp_path):
    shutil.copytree(FIXTURES / "wcl" / "SYNTH01", tmp_path / "raw" / "SYNTH01")
    cache = RawPageCache(tmp_path / "raw")
    store = ParquetEventStore(tmp_path / "events")
    await ingest_report("SYNTH01", cache=cache, store=store, offline=True, **SYNTH_FILTERS)
    return cache, store


async def run(loaded, argv, answer="yes"):
    client, lines = Stub(), []
    code = await script.run(
        script.parse_args(["--report", "SYNTH01", *argv]),
        *loaded,
        client=client,
        ask=lambda _: answer,
        echo=lines.append,
    )
    return code, client.calls, "\n".join(lines)


async def test_a_dry_run_lists_and_estimates_and_sends_nothing(loaded):
    code, calls, out = await run(loaded, ["--dry-run"])
    assert code == 0 and calls == []
    assert "2 loaded pulls" in out and "fight 1: control, movement" in out and "about 8 WCL points" in out


async def test_anything_but_yes_sends_nothing(loaded):
    code, calls, out = await run(loaded, [], answer="y")
    assert code == 1 and calls == [] and "Stopped." in out


async def test_yes_adds_the_tables(loaded):
    code, calls, out = await run(loaded, [])
    assert code == 0 and len(calls) == 2 and "Added to 2 pulls" in out
    assert loaded[1].replay_auras("SYNTH01:1", "control") is not None
    code, calls, out = await run(loaded, [])
    assert code == 0 and calls == [] and "no loaded pull lacks" in out


async def test_one_fight_can_be_named(loaded):
    code, calls, _ = await run(loaded, ["--fights", "2", "--yes"])
    assert code == 0 and [c["fightIDs"] for c in calls] == [[2], [2]]
