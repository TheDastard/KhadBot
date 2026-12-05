"""
tests/helpers/jobs/budget_contract.py

The behaviour ``BudgetManager`` must have over every budget backend, as one test class: the state starts from the
configured limit, survives each change (requests, settlement, syncs with ``rateLimitData``, release), places a waiting
job, and two managers sharing one backend never hold more than the usable bucket. tests/unit/jobs/test_budget_store.py
runs it on the in-memory backend and tests/integration/hosted/test_budget_pg.py on the ``wcl_budget`` row.

Each module defines ``backend`` (a fresh, empty ``BudgetBackend``) and ``seed`` (``helpers.db.seed``: reports and
their WCL guild).
"""

from __future__ import annotations

import asyncio
import random

import pytest

from helpers.jobs.budget import FakeReader, MovableClock, budget_config
from khadbot.jobs import budget
from khadbot.jobs.budget import Ask, Block
from khadbot.jobs.budget_store import BudgetManager, RateLimitReading


def ask(clock: MovableClock, job: str, points: float, **kw) -> Ask:
    return Ask(job_id=job, report_code=kw.pop("report", "R"), points=points, asked_at=clock(), **kw)


class BudgetContract:
    @pytest.fixture
    def clock(self) -> MovableClock:
        return MovableClock()

    @pytest.fixture
    def make(self, backend, clock):
        def make(reader: FakeReader | None = None, **cfg) -> BudgetManager:
            return BudgetManager(backend, budget_config(**cfg), clock=clock, reader=reader)

        return make

    async def test_the_first_change_starts_from_the_documented_limit(self, make):
        assert (await make().state()).bucket.limit_per_hour == 3600

    async def test_request_and_settle(self, make, clock):
        manager = make()
        out = await manager.request(ask(clock, "a", 50, user_id="u"))
        assert out.granted == ("a",)
        await manager.settle("a", 42)
        state = await manager.state()
        assert state.bucket.spent == 42 and budget.held(state) == 0
        assert [(r.ask.job_id, r.actual) for r in state.reservations] == [("a", 42)]

    async def test_a_settlement_keeps_a_fractional_spend(self, make, clock):
        manager = make()
        await manager.request(ask(clock, "a", 50))
        await manager.settle("a", 31.5)
        state = await manager.state()
        assert state.bucket.spent == 31.5 and state.reservations[0].actual == 31.5

    async def test_sync_takes_wcls_count(self, make, clock):
        reader = FakeReader(limit=10800, spent=120, reset_in_s=600)
        manager = make(reader)
        assert await manager.sync() and reader.reads == 1
        bucket = (await manager.state()).bucket
        assert (bucket.limit_per_hour, bucket.spent, bucket.synced_at) == (10800, 120, clock())

    async def test_a_sync_moves_the_limit_without_a_deploy(self, make):
        reader = FakeReader(limit=3600)
        manager = make(reader)
        await manager.sync()
        reader.reading = RateLimitReading(10800, 0, 3600)  # a Gold subscription: 3x
        await manager.sync()
        assert (await manager.state()).bucket.limit_per_hour == 10800

    async def test_a_failed_read_keeps_the_local_count(self, make, clock, caplog):
        reader = FakeReader()
        manager = make(reader)
        await manager.request(ask(clock, "a", 50))
        await manager.settle("a", 50)
        reader.fail = True
        assert not await manager.sync()
        assert (await manager.state()).bucket.spent == 50
        assert "Could not read WCL's rate limit" in caplog.text

    async def test_wait_of_gives_place_and_eta_without_granting(self, make, clock):
        manager = make(FakeReader(limit=100, spent=80))
        await manager.sync()
        await manager.request(ask(clock, "a", 10))
        await manager.request(ask(clock, "b", 10))
        wait = await manager.wait_of("b")
        assert wait is not None and wait.position == 2 and wait.reason is Block.APP_POINTS
        assert await manager.wait_of("nobody") is None
        assert [w.job_id for w in (await manager.state()).waiting] == ["a", "b"]

    async def test_release_drops_both_the_hold_and_the_place(self, make, clock):
        manager = make(FakeReader(limit=100, spent=80))
        await manager.sync()
        await manager.request(ask(clock, "a", 10))
        await manager.release("a")
        state = await manager.state()
        assert state.waiting == () and budget.held(state) == 0

    async def test_admit_waiting_grants_once_points_free_up(self, make, clock):
        reader = FakeReader(limit=100, spent=80)
        manager = make(reader)
        await manager.sync()
        await manager.request(ask(clock, "a", 10))
        reader.reading = RateLimitReading(100, 0, 1800)
        await manager.sync()
        assert (await manager.admit_waiting()).granted == ("a",)

    async def test_two_managers_see_each_others_changes(self, make, clock):
        first, second = make(), make()
        await first.request(ask(clock, "a", 30, user_id="u"))
        assert budget.held(await second.state()) == 30
        await second.settle("a", 30)
        assert (await first.state()).bucket.spent == 30

    async def test_view(self, make, clock):
        manager = make()
        await manager.request(ask(clock, "a", 30, user_id="u"))
        view = await manager.view(user_id="u", user_token=False)
        assert view.user.used == 30 and view.user.limit == 360

    async def test_guild_of_reads_the_reports(self, make, seed):
        seed.report("GUILDED", 77)
        seed.report("LONER", None)
        manager = make()
        assert await manager.guild_of("GUILDED") == "77"
        assert await manager.guild_of("LONER") is None and await manager.guild_of("NOPE") is None

    async def test_two_managers_never_hold_more_than_the_usable_bucket(self, backend, clock):
        reader = FakeReader(limit=500, spent=0)
        cfg = budget_config(user_share=1.0, guild_share=1.0)
        workers = [BudgetManager(backend, cfg, clock=clock, reader=reader) for _ in range(2)]
        await workers[0].sync()
        usable = 500 * (1 - cfg.headroom_share)
        peak = 0.0
        rng = random.Random(7)

        async def work(manager: BudgetManager, name: str) -> None:
            nonlocal peak
            for i in range(30):
                job = f"{name}-{i}"
                out = await manager.request(ask(clock, job, rng.choice([18, 40, 90, 150]), report=job))
                peak = max(peak, budget.held(out.state) + out.state.bucket.spent)
                for granted in out.granted:
                    await asyncio.sleep(0)
                    await manager.settle(granted, 0)  # spend nothing, so the bucket never fills

        await asyncio.gather(work(workers[0], "w0"), work(workers[1], "w1"))
        assert 0 < peak <= usable
