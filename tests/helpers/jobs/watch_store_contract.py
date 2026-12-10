"""
tests/helpers/jobs/watch_store_contract.py

The behaviour every ``watches`` table backend must have, as one test class. tests/unit/jobs/test_watch_store.py runs
it on the in-memory backend and tests/integration/hosted/test_watch_pg.py on Postgres. Each defines ``backend`` (an
empty ``WatchBackend``), ``seed`` (``helpers.db.seed``: the users a watch names) and ``duplicate_key`` (what an insert
of an existing key raises).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from khadbot.jobs.watch_store import StopReason, WatchLimitError, WatchRecord, WatchState, WatchStore

CODE = "SYNTH01"


def record(watch_id: str = "w1", user_id: str = "u1", **kw) -> WatchRecord:
    now = datetime.now(UTC)
    base = dict(
        id=watch_id,
        report_code=CODE,
        user_id=user_id,
        started_at=now,
        expires_at=now + timedelta(hours=6),
        quiet_since=now,
        updated_at=now,
    )
    return WatchRecord(**{**base, **kw})


def stop(rec: WatchRecord) -> WatchRecord:
    return rec.model_copy(update={"state": WatchState.STOPPED, "stop_reason": StopReason.USER})


class WatchStoreContract:
    @pytest.fixture
    def store(self, backend, seed) -> WatchStore:
        seed.users("u1", "u2")
        return WatchStore(backend)

    async def test_a_watch_round_trips_with_its_fights(self, store):
        rec = record(fights={3: 160000, 7: 900000}, polls=2, points_spent=2.0, next_poll_at=datetime.now(UTC))
        stored, created = await store.start(rec)
        assert created and stored == rec
        assert await store.get("w1") == rec == await store.latest_for(CODE, "u1") == await store.active_for(CODE)

    async def test_an_unknown_watch_reads_as_none(self, store):
        assert await store.get("nope") is None
        assert await store.active_for(CODE) is None
        assert await store.latest_for(CODE, "u1") is None
        assert await store.active_of("u1") == []

    async def test_a_second_start_returns_the_reports_active_watch(self, store):
        await store.start(record("w1"))
        again, created = await store.start(record("w2", "u2"))
        assert not created and again.id == "w1"
        assert await store.get("w2") is None

    async def test_one_active_watch_per_report_even_for_racing_starts(self, store):
        results = await asyncio.gather(*(store.start(record(f"w{i}")) for i in range(6)))
        assert sum(1 for _, created in results if created) == 1
        assert len({rec.id for rec, _ in results}) == 1

    async def test_update_changes_an_active_watch_and_stamps_it(self, store):
        rec, _ = await store.start(record(updated_at=datetime.now(UTC) - timedelta(hours=1)))
        new, applied = await store.update("w1", lambda r: r.model_copy(update={"polls": 3, "fights": {1: 5000}}))
        assert applied and new is not None and new.polls == 3 and new.updated_at > rec.updated_at
        assert await store.get("w1") == new

    async def test_a_stopped_watch_is_never_changed_again_and_the_report_can_be_watched_anew(self, store):
        await store.start(record("w1"))
        stopped, applied = await store.update("w1", stop)
        assert applied and stopped is not None and stopped.stop_reason is StopReason.USER
        late, late_applied = await store.update("w1", lambda r: r.model_copy(update={"polls": 9}))
        assert not late_applied and late == stopped and (await store.get("w1")).polls == 0
        assert await store.active_for(CODE) is None
        fresh, created = await store.start(record("w2"))
        assert created and fresh.id == "w2" and (await store.active_for(CODE)).id == "w2"

    async def test_update_of_an_unknown_watch_changes_nothing(self, store):
        assert await store.update("nope", stop) == (None, False)
        assert await store.get("nope") is None

    async def test_latest_for_is_the_users_most_recent_watch_stopped_or_not(self, store):
        now = datetime.now(UTC)
        await store.start(record("old", started_at=now - timedelta(hours=2)))
        await store.update("old", stop)
        await store.start(record("new", started_at=now - timedelta(hours=1)))
        await store.update("new", stop)
        assert (await store.latest_for(CODE, "u1")).id == "new"
        assert await store.latest_for(CODE, "u2") is None
        assert await store.latest_for("OTHER", "u1") is None

    async def test_active_of_lists_a_users_running_watches_newest_first(self, store):
        now = datetime.now(UTC)
        await store.start(record("old", report_code="AAAAAAAA", started_at=now - timedelta(hours=1)))
        await store.start(record("new", report_code="BBBBBBBB"))
        await store.start(record("gone", report_code="CCCCCCCC", state=WatchState.STOPPED))
        await store.start(record("theirs", "u2", report_code="DDDDDDDD"))
        assert [w.id for w in await store.active_of("u1")] == ["new", "old"]

    async def test_a_user_at_the_cap_cannot_start_another_watch(self, store):
        await store.start(record("a", report_code="AAAAAAAA"), max_per_user=2)
        await store.start(record("b", report_code="BBBBBBBB"), max_per_user=2)
        with pytest.raises(WatchLimitError) as refused:
            await store.start(record("c", report_code="CCCCCCCC"), max_per_user=2)
        assert refused.value.limit == 2 and await store.get("c") is None
        again, created = await store.start(record("a2", report_code="AAAAAAAA"), max_per_user=2)
        assert not created and again.id == "a"  # a report already watched is returned, cap or not
        theirs, created = await store.start(record("d", "u2", report_code="CCCCCCCC"), max_per_user=2)
        assert created and theirs.id == "d"  # the cap is per user
        await store.update("b", stop)
        _, created = await store.start(record("e", report_code="EEEEEEEE"), max_per_user=2)
        assert created  # a stopped watch frees its place

    async def test_racing_starts_by_one_user_never_pass_the_cap(self, store):
        starts = [store.start(record(f"w{i}", report_code=f"REPORT{i:02d}"), max_per_user=2) for i in range(6)]
        results = await asyncio.gather(*starts, return_exceptions=True)
        assert sum(1 for r in results if isinstance(r, tuple)) == 2
        assert all(isinstance(r, WatchLimitError) for r in results if not isinstance(r, tuple))
        assert len(await store.active_of("u1")) == 2

    async def test_a_watch_id_is_inserted_once(self, store, backend, duplicate_key):
        await store.start(record("w1"))
        await store.update("w1", stop)
        with pytest.raises(duplicate_key):
            await store.start(record("w1"))

    def test_the_table_refuses_a_second_active_watch_of_a_report(self, store, backend, duplicate_key):
        with backend.transaction(report=CODE) as tx:
            tx.insert(record("a"))
        with pytest.raises(duplicate_key), backend.transaction(report=CODE) as tx:
            tx.insert(record("b"))
