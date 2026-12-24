"""
tests/unit/encounter/ingest/test_replay_auras.py

The two requests only the replay reads (crowd control on enemies, movement buffs on players): their specs and ID
list, what they add to a load, the tables their rows become, pulls already loaded (never asked again, except by
``add_replay_auras``), and failures that must leave the review data alone. WCL is a stub client or WCL replay; the
measured responses of one recorded pull are in ``tests/fixtures/encounter/replay_auras/``.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from unittest.mock import AsyncMock

import polars as pl
import pytest
from helpers.encounter.real_fixtures import REAL_REPORTS, WCL_FIXTURES
from helpers.encounter.synth import FIXTURES, SYNTH_FILTERS

from khadbot.encounter.config_files import load_replay_auras, parse_replay_auras
from khadbot.encounter.ingest import (
    FacingOutcome,
    add_facing,
    add_replay_auras,
    fetch_report,
    ingest_report,
    process_pull_events,
    replay_aura_gaps,
)
from khadbot.encounter.ingest.fetch import (
    BATCHED_SPEC_KEYS,
    OFFLINE_OPTIONAL_SPEC_KEYS,
    RawPageCache,
    replay_specs,
)
from khadbot.encounter.ingest.normalize import normalize_facing, parse_report_meta
from khadbot.encounter.ingest.replay_auras import REPLAY_SPEC_KEYS, replay_aura_table
from khadbot.encounter.store import REPLAY_AURA_SCHEMA, ParquetEventStore
from khadbot.errors import ConfigurationError
from khadbot.wcl.client import WarcraftLogsAPIError, WarcraftLogsClient
from khadbot.wcl.replay import ReplayTransport

SYNTH = "SYNTH01"
CONTROL_IDS = [900901]
MOVEMENT_IDS = [900911]
REPLAY = {"control_spell_ids": CONTROL_IDS, "movement_spell_ids": MOVEMENT_IDS}
CONTROL_KEY, MOVEMENT_KEY = "Debuffs-Enemies:control", "Buffs:movement"
CONTROL_FILTER, MOVEMENT_FILTER = (s.filter_expression for s in replay_specs(CONTROL_IDS, MOVEMENT_IDS))
MEASURED = FIXTURES / "replay_auras"
REAL = "H7z1fqDXjRTFnbtg"


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("khadbot.encounter.ingest.fetch.asyncio.sleep", AsyncMock())


def aura_rows(spell: int, kind: str, fight: int, start: int) -> list[dict]:
    """An apply and a remove of ``spell`` on one target, one and three seconds into the pull."""
    base = {"abilityGameID": spell, "sourceID": 3, "targetID": 4, "targetInstance": 2, "fight": fight}
    return [
        {**base, "timestamp": start + 1000, "type": f"apply{kind}"},
        {**base, "timestamp": start + 3000, "type": f"remove{kind}"},
    ]


class Stub:
    """Empty pages for every review request; an apply and a remove per fight for the two replay requests."""

    def __init__(self, fail: Callable[[dict], Exception | None] | None = None, stall: str | None = None) -> None:
        self.fail = fail
        self.stall = stall  # a replay filter whose stream never advances
        self.calls: list[dict] = []

    async def query(self, gql: str, variables: dict | None = None, **_):
        assert variables is not None
        self.calls.append(variables)
        if self.fail and (exc := self.fail(variables)):
            raise exc
        rows: list[dict] = []
        kind = {CONTROL_FILTER: (900901, "debuff"), MOVEMENT_FILTER: (900911, "buff")}.get(variables["filter"])
        if kind:
            meta = RawPageCache(WCL_FIXTURES).report_meta(SYNTH)
            for pull in parse_report_meta(SYNTH, meta)[0]:
                if pull.fight_id in variables["fightIDs"]:
                    rows += aura_rows(*kind, pull.fight_id, pull.start_ms)
        nxt = variables["startTime"] if variables["filter"] == self.stall else None
        return {"reportData": {"report": {"events": {"data": rows, "nextPageTimestamp": nxt}}}}

    async def rate_limit(self, **_) -> dict:
        return {"pointsSpentThisHour": 0.0}

    def replay_calls(self) -> list[dict]:
        return [c for c in self.calls if c["filter"] in (CONTROL_FILTER, MOVEMENT_FILTER)]


def synth_cache_copy(root) -> RawPageCache:
    """SYNTH01's recorded review pages, copied where a test may write."""
    shutil.copytree(FIXTURES / "wcl" / SYNTH, root / SYNTH)
    return RawPageCache(root)


@pytest.fixture
def env(tmp_path):
    cache = synth_cache_copy(tmp_path / "raw")
    store = ParquetEventStore(tmp_path / "events")
    return {"cache": cache, "store": store, **SYNTH_FILTERS}


def pulls_of(cache: RawPageCache):
    return parse_report_meta(SYNTH, cache.report_meta(SYNTH))[0]


def keys_of(cache: RawPageCache, fight: int) -> set[str]:
    return {s.key for s in cache.manifest(SYNTH, fight).specs}


def stored_state(store: ParquetEventStore, fight: int) -> tuple:
    key = f"{SYNTH}:{fight}"
    return (
        store.events_hash(key),
        store.positions_hash(key),
        store.builds_hash(key),
        store.input_fingerprint(key),
        store.truncated(key),
    )


def files(root) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


async def load(env, client, **kwargs):
    """Fetch every pull as an ingest job does, then run each pull's process step."""
    out = await fetch_report(SYNTH, client=client, **env, **kwargs)
    assert out.failed == {}
    for pull in out.pulls:
        process_pull_events(env["store"], env["cache"], pull.pull_key)
    return out


# ---------------------------------------------------------------------------
# Specs and the ID list
# ---------------------------------------------------------------------------


class TestSpecs:
    def test_two_filtered_specs_batched_and_optional(self):
        control, movement = replay_specs([2, 1], [3])
        assert (control.key, control.filter_expression) == (CONTROL_KEY, "ability.id IN (1,2)")
        assert (movement.key, movement.filter_expression) == (MOVEMENT_KEY, "ability.id IN (3)")
        assert REPLAY_SPEC_KEYS == {control.key, movement.key}
        assert REPLAY_SPEC_KEYS <= BATCHED_SPEC_KEYS & OFFLINE_OPTIONAL_SPEC_KEYS

    def test_no_ids_no_request(self):
        assert replay_specs() == [] and replay_specs([], []) == []

    def test_the_committed_list(self):
        auras = load_replay_auras()
        assert len(auras.control_ids()) == 61 and len(auras.movement_ids()) == 25
        unconfirmed = {221562, 5211, 132469, 414257, 474421, 383121, 82691, 200200, 6544, 362043}
        assert not unconfirmed & {*auras.control_ids(), *auras.movement_ids()}
        assert {192077, 192082} <= set(auras.movement_ids())

    def test_an_id_listed_twice_fails_at_load(self):
        data = {"control": [{"spell_id": 7, "name": "A"}], "movement": [{"name": "B", "aura_ids": [7]}]}
        with pytest.raises(ConfigurationError, match="listed twice"):
            parse_replay_auras(data)


# ---------------------------------------------------------------------------
# A new pull
# ---------------------------------------------------------------------------


class TestNewPull:
    async def test_one_pull_costs_two_more_requests(self, env, tmp_path):
        plain, with_replay = Stub(), Stub()
        empty = {**env, "cache": RawPageCache(tmp_path / "a")}
        empty["cache"].write_report_meta(SYNTH, env["cache"].report_meta(SYNTH))
        await fetch_report(SYNTH, [1], client=plain, **empty)
        other = {**env, "cache": RawPageCache(tmp_path / "b")}
        other["cache"].write_report_meta(SYNTH, env["cache"].report_meta(SYNTH))
        await fetch_report(SYNTH, [1], client=with_replay, **other, **REPLAY)
        assert len(with_replay.calls) == len(plain.calls) + 2

    async def test_several_pulls_share_one_request_per_stream(self, env):
        client = Stub()
        await load(env, client, **REPLAY)
        assert sorted((c["dataType"], c["hostility"], c["fightIDs"]) for c in client.calls) == [
            ("Buffs", "Friendlies", [1, 2]),
            ("Debuffs", "Enemies", [1, 2]),
        ]
        for fight in (1, 2):
            assert {CONTROL_KEY, MOVEMENT_KEY} <= keys_of(env["cache"], fight)
            control = env["store"].replay_auras(f"{SYNTH}:{fight}", "control")
            assert control["t_ms"].to_list() == [1000, 3000]
            assert control["type"].to_list() == ["applydebuff", "removedebuff"]
            assert control.row(0, named=True) | {"type": "", "t_ms": 0} == {
                "t_ms": 0,
                "type": "",
                "ability_id": 900901,
                "source_id": 3,
                "source_instance": None,
                "target_id": 4,
                "target_instance": 2,
            }
            assert env["store"].replay_auras(f"{SYNTH}:{fight}", "movement")["ability_id"].unique().to_list() == [
                900911
            ]

    async def test_the_rows_change_nothing_a_review_reads(self, env, tmp_path):
        with_replay = ParquetEventStore(tmp_path / "with")
        await load(env, Stub(), **REPLAY)
        plain = {**env, "cache": synth_cache_copy(tmp_path / "raw-plain"), "store": with_replay}
        client = Stub()
        await load(plain, client)
        assert client.calls == []
        for fight in (1, 2):
            key = f"{SYNTH}:{fight}"
            events = env["store"].events(key)
            assert events.equals(with_replay.events(key))
            assert not events.filter(pl.col("ability_id").is_in([*CONTROL_IDS, *MOVEMENT_IDS])).height
            assert stored_state(env["store"], fight) == stored_state(with_replay, fight)
            assert env["store"].positions(key).equals(with_replay.positions(key))
            assert with_replay.replay_auras(key, "control") is None

    async def test_a_stream_with_no_rows_is_an_empty_table_not_a_missing_one(self, env):
        class Silent(Stub):
            async def query(self, gql, variables=None, **kw):
                self.calls.append(variables)
                return {"reportData": {"report": {"events": {"data": [], "nextPageTimestamp": None}}}}

        await load(env, Silent(), **REPLAY)
        table = env["store"].replay_auras(f"{SYNTH}:1", "control")
        assert table is not None and table.height == 0 and table.schema == REPLAY_AURA_SCHEMA

    async def test_processing_twice_writes_nothing(self, env, tmp_path):
        await load(env, Stub(), **REPLAY)
        before = files(tmp_path / "events")
        process_pull_events(env["store"], env["cache"], f"{SYNTH}:1")
        assert files(tmp_path / "events") == before


# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------


class TestFailures:
    async def test_a_failing_stream_leaves_the_pull_and_the_other_stream(self, env):
        client = Stub(fail=lambda v: WarcraftLogsAPIError("no") if v["filter"] == CONTROL_FILTER else None)
        out = await load(env, client, **REPLAY)
        assert len(out.pulls) == 2
        for fight in (1, 2):
            assert env["store"].events_hash(f"{SYNTH}:{fight}") is not None
            assert CONTROL_KEY not in keys_of(env["cache"], fight)
            assert env["store"].replay_auras(f"{SYNTH}:{fight}", "control") is None
            assert env["store"].replay_auras(f"{SYNTH}:{fight}", "movement") is not None

    async def test_a_cut_short_stream_reads_as_not_fetched_and_can_be_asked_again(self, env):
        await load(env, Stub(stall=MOVEMENT_FILTER), **REPLAY)
        for fight in (1, 2):
            key = f"{SYNTH}:{fight}"
            assert MOVEMENT_KEY not in keys_of(env["cache"], fight)
            assert env["store"].truncated(key) == []
            assert env["store"].replay_auras(key, "movement") is None
        client = Stub()
        added = await add_replay_auras(SYNTH, client=client, cache=env["cache"], store=env["store"], **REPLAY)
        assert [c["filter"] for c in client.calls] == [MOVEMENT_FILTER]
        assert added.added == [f"{SYNTH}:1", f"{SYNTH}:2"] and added.missing == {}


# ---------------------------------------------------------------------------
# Pulls already loaded
# ---------------------------------------------------------------------------


class TestLoadedPulls:
    async def test_a_pull_loaded_without_them_is_not_asked_again(self, env, tmp_path):
        await load(env, Stub())
        before = files(tmp_path / "raw")
        client = Stub()
        out = await load(env, client, **REPLAY)
        assert client.calls == [] and out.written == []
        assert files(tmp_path / "raw") == before
        assert env["store"].replay_auras(f"{SYNTH}:1", "control") is None

    async def test_a_stored_pull_without_a_manifest_is_not_asked_again(self, env):
        await ingest_report(SYNTH, offline=True, **env)  # stores the pulls and writes no manifest
        client = Stub()
        await load(env, client, **REPLAY)
        assert client.calls == []

    async def test_only_the_new_pull_of_a_report_is_asked_for(self, env):
        await fetch_report(SYNTH, [1], client=Stub(), **env)
        client = Stub()
        await load(env, client, **REPLAY)
        assert client.calls and all(c["fightIDs"] == [2] for c in client.calls)

    async def test_an_edited_list_fetches_nothing_again(self, env):
        await load(env, Stub(), **REPLAY)
        client = Stub()
        await load(env, client, control_spell_ids=[1, 2], movement_spell_ids=[3])
        assert client.calls == []

    async def test_a_watch_ingest_leaves_them_out_and_marks_the_new_pulls(self, env):
        client = Stub()
        await load(env, client, replay_auras=False, **REPLAY)
        assert client.calls == []
        assert [env["cache"].is_replay_pending(SYNTH, f) for f in (1, 2)] == [True, True]
        assert env["store"].replay_auras(f"{SYNTH}:1", "movement") is None

    async def test_a_watch_ingest_of_a_pull_loaded_earlier_marks_nothing(self, env):
        await load(env, Stub())
        await load(env, Stub(), replay_auras=False, **REPLAY)
        assert not env["cache"].is_replay_pending(SYNTH, 1)
        client = Stub()
        await add_replay_auras(
            SYNTH, [1, 2], client=client, cache=env["cache"], store=env["store"], pending_only=True, **REPLAY
        )
        assert client.calls == []


# ---------------------------------------------------------------------------
# add_replay_auras
# ---------------------------------------------------------------------------


class TestAddReplayAuras:
    async def add(self, env, client, **kwargs):
        return await add_replay_auras(SYNTH, client=client, cache=env["cache"], store=env["store"], **REPLAY, **kwargs)

    async def test_adds_only_the_two_tables_and_changes_no_hash(self, env, tmp_path):
        await load(env, Stub())
        before = files(tmp_path / "events")
        state = [stored_state(env["store"], f) for f in (1, 2)]
        client = Stub()
        added = await self.add(env, client)

        assert added.added == [f"{SYNTH}:1", f"{SYNTH}:2"] and added.missing == {}
        assert sorted((c["dataType"], c["fightIDs"]) for c in client.calls) == [("Buffs", [1, 2]), ("Debuffs", [1, 2])]
        after = files(tmp_path / "events")
        assert {k: v for k, v in after.items() if k in before} == before
        assert sorted(set(after) - set(before)) == [
            f"{SYNTH}/replay_auras/{kind}/{fight}.parquet" for kind in ("control", "movement") for fight in (1, 2)
        ]
        assert {CONTROL_KEY, MOVEMENT_KEY} <= keys_of(env["cache"], 1)
        # The next process job sees the same inputs: it reads no page and writes nothing.
        process_pull_events(env["store"], env["cache"], f"{SYNTH}:1")
        assert [stored_state(env["store"], f) for f in (1, 2)] == state
        again = Stub()
        assert (await self.add(env, again)).added == [] and again.calls == []

    async def test_a_stored_pull_whose_raw_pages_expired_gets_them_without_a_manifest(self, env, tmp_path):
        await load(env, Stub())
        shutil.rmtree(tmp_path / "raw" / SYNTH / "1")
        client = Stub()
        added = await self.add(env, client, fight_ids=[1])
        assert added.added == [f"{SYNTH}:1"] and len(client.calls) == 2
        # A manifest naming these requests alone would have the process job normalize the pull from nothing.
        assert env["cache"].manifest(SYNTH, 1) is None
        process_pull_events(env["store"], env["cache"], f"{SYNTH}:1")
        assert env["store"].events(f"{SYNTH}:1").height > 0

    async def test_a_fetched_pull_waiting_for_processing_counts_as_loaded(self, env):
        await fetch_report(SYNTH, client=Stub(), **env)
        assert [g.pull.fight_id for g in replay_aura_gaps(SYNTH, cache=env["cache"], store=env["store"])] == [1, 2]
        await self.add(env, Stub())
        process_pull_events(env["store"], env["cache"], f"{SYNTH}:1")
        assert env["store"].replay_auras(f"{SYNTH}:1", "control").height == 2
        assert env["store"].events_hash(f"{SYNTH}:1") is not None

    async def test_a_pull_that_was_never_loaded_is_left_alone(self, env):
        client = Stub()
        assert (await self.add(env, client)).added == [] and client.calls == []

    async def test_a_pull_that_keeps_failing_is_tried_once_by_the_automatic_run(self, env):
        await load(env, Stub(), replay_auras=False, **REPLAY)
        failing = Stub(fail=lambda v: WarcraftLogsAPIError("no"))
        added = await self.add(env, failing, pending_only=True)
        assert added.added == [] and added.missing == {f"{SYNTH}:{f}": ["control", "movement"] for f in (1, 2)}
        assert not env["cache"].is_replay_pending(SYNTH, 1)
        again = Stub()
        assert (await self.add(env, again, pending_only=True)).added == [] and again.calls == []
        # A person's run asks again.
        assert (await self.add(env, Stub())).added == [f"{SYNTH}:1", f"{SYNTH}:2"]


# ---------------------------------------------------------------------------
# Beside the facing table
# ---------------------------------------------------------------------------


def drop_facing(store: ParquetEventStore, fight: int) -> None:
    """Rewrite a stored pull as one from before facings were kept."""
    key = f"{SYNTH}:{fight}"
    pull = next(p for p in store.pulls(SYNTH) if p.fight_id == fight)
    store.write_pull(
        pull,
        store.events(key),
        store.events_hash(key),
        positions=store.positions(key),
        builds=store.builds(key),
        input_fingerprint=store.input_fingerprint(key),
    )


class TestWithFacing:
    async def test_missing_replay_pages_cost_a_pull_no_facing(self, env):
        await load(env, Stub(), **REPLAY)
        drop_facing(env["store"], 1)
        manifest = env["cache"].manifest(SYNTH, 1)
        for spec in manifest.fetch_specs():
            if spec.key in REPLAY_SPEC_KEYS:  # expired, while the manifest still names them
                env["cache"].discard(SYNTH, 1, spec)

        assert add_facing(env["store"], env["cache"], f"{SYNTH}:1") is FacingOutcome.WRITTEN
        assert env["store"].facing_hash(f"{SYNTH}:1") is not None

        drop_facing(env["store"], 1)
        process_pull_events(env["store"], env["cache"], f"{SYNTH}:1")  # the unchanged pull gets it here too
        assert env["store"].facing_hash(f"{SYNTH}:1") is not None

    def test_facings_are_not_read_from_replay_rows(self):
        meta = RawPageCache(WCL_FIXTURES).report_meta(SYNTH)
        pulls, actors = parse_report_meta(SYNTH, meta)
        enemy = next(a.actor_id for a in actors if a.kind == "boss")
        row = {"timestamp": pulls[0].start_ms + 10, "resourceActor": 1, "sourceID": enemy, "facing": 90}
        page = [{"data": [row]}]
        for key in REPLAY_SPEC_KEYS:
            assert normalize_facing({key: page}, actors, pulls[0].start_ms).height == 0
        assert normalize_facing({"Casts-Enemies": page}, actors, pulls[0].start_ms).height == 1

    async def test_one_pulls_record_keeps_both_features(self, env, tmp_path):
        await load(env, Stub())
        store, key = env["store"], f"{SYNTH}:1"
        pulls_json = tmp_path / "events" / SYNTH / "pulls.json"
        record = store.stored_pull(key)
        state = stored_state(store, 1)
        assert record.facing_hash is not None

        before = pulls_json.read_bytes()
        await add_replay_auras(SYNTH, client=Stub(), cache=env["cache"], store=store, **REPLAY)
        assert pulls_json.read_bytes() == before

        store.set_facing(key, store.facing(key))
        assert (store.stored_pull(key), stored_state(store, 1)) == (record, state)
        # A pull written again (a renormalize) keeps the replay tables, which no write of the events touches.
        store.write_pull(record.pull, store.events(key), record.events_hash, facing=store.facing(key))
        assert store.stored_pull(key).facing_hash == record.facing_hash
        assert store.replay_auras(key, "control").height == 2
        assert store.replay_auras(key, "movement").height == 2


# ---------------------------------------------------------------------------
# Recorded fixtures and the measured rows
# ---------------------------------------------------------------------------


class TestRecordedFixtures:
    async def test_offline_ingest_goes_on_without_them(self, env):
        result = await ingest_report(SYNTH, offline=True, **env, **REPLAY)
        assert result.failed == {} and len(result.pulls) == 2
        assert env["store"].replay_auras(f"{SYNTH}:1", "control") is None

    async def test_wcl_replay_goes_on_without_them(self, env, tmp_path):
        env["cache"] = RawPageCache(tmp_path / "replayed")
        client = WarcraftLogsClient("fake-client-id", "fake-secret", transport=ReplayTransport(WCL_FIXTURES))
        async with client:
            out = await fetch_report(SYNTH, client=client, **env, **REPLAY)
        assert out.failed == {} and len(out.pulls) == 2
        assert not REPLAY_SPEC_KEYS & keys_of(env["cache"], 1)


@pytest.mark.skipif(REAL not in REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")
def test_the_measured_rows_of_a_recorded_pull():
    meta = RawPageCache(WCL_FIXTURES).report_meta(REAL)
    pulls, actors = parse_report_meta(REAL, meta)
    pull = next(p for p in pulls if p.fight_id == 15)
    players = {a.actor_id for a in actors if a.kind == "player"}
    control, movement = (
        replay_aura_table([json.loads((MEASURED / f"{name}.json").read_text(encoding="utf-8"))], pull.start_ms)
        for name in ("control", "movement")
    )
    assert (control.height, movement.height) == (12, 469)
    assert control["t_ms"].min() >= 0 and control["t_ms"].max() <= pull.duration_ms
    # One Piercing Howl on six adds.
    howl = control.filter(pl.col("type") == "applydebuff")
    assert howl["ability_id"].unique().to_list() == [12323]
    assert howl.select("target_id", "target_instance").unique().height == 6
    # Two Wind Rush Totems, told apart by the totem's instance: 12 and 22 players.
    rush = movement.filter(
        (pl.col("ability_id") == 192082) & (pl.col("type") == "applybuff") & pl.col("target_id").is_in(list(players))
    )
    reached = rush.group_by("source_instance").agg(pl.col("target_id").n_unique()).sort("source_instance")
    assert reached["target_id"].to_list() == [12, 22]
    listed = load_replay_auras()
    assert set(movement["ability_id"].to_list()) <= set(listed.movement_ids())
    assert set(control["ability_id"].to_list()) <= set(listed.control_ids())
