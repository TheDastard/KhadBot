"""
tests/integration/hosted/test_budget_pg.py

The WCL budget on real Postgres (migration 0006): the budget contract (tests/helpers/jobs/budget_contract.py) over the
``wcl_budget`` row, which stays one row, and two workers, each with its own connection pool and ``BudgetManager``,
draining one queue of ingest requests at the same time never hold more than the usable bucket, never grant a job
twice, and serve every job in the end.
"""

from __future__ import annotations

import asyncio
import random
from collections import deque

import pytest
from helpers.db.seed import PostgresSeed
from helpers.jobs.budget import FakeReader, MovableClock, budget_config
from helpers.jobs.budget_contract import BudgetContract

from khadbot.db import migrate, open_pool
from khadbot.jobs import budget
from khadbot.jobs.budget import Ask
from khadbot.jobs.budget_store import BudgetManager, PostgresBudgetBackend


@pytest.fixture
def backend(pool) -> PostgresBudgetBackend:
    migrate(pool)
    return PostgresBudgetBackend(pool)


@pytest.fixture
def seed(backend, pool) -> PostgresSeed:
    return PostgresSeed(pool)


class TestBudgetManager(BudgetContract):
    pass


def test_the_state_is_one_row(backend, pool):
    async def go():
        manager = BudgetManager(backend, budget_config(), reader=FakeReader())
        await manager.sync()
        await manager.request(Ask(job_id="a", report_code="R", points=50, asked_at=MovableClock()()))

    asyncio.run(go())
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM wcl_budget").fetchone()[0] == 1


def test_two_workers_draining_a_queue_never_over_reserve(pool, database_url, schema_name):
    migrate(pool)
    cfg = budget_config(user_share=1.0, guild_share=1.0)
    clock = MovableClock()
    reader = FakeReader(limit=300, spent=0, reset_in_s=3000)
    usable = 300 * (1 - cfg.headroom_share)
    rng = random.Random(11)
    queue = deque(
        Ask(job_id=f"j{i}", report_code=f"R{i}", points=rng.choice([18, 40, 90, 150]), asked_at=clock())
        for i in range(40)
    )
    pools = [
        open_pool(database_url, min_size=1, max_size=4, kwargs={"options": f"-c search_path={schema_name}"})
        for _ in range(2)
    ]
    managers = [BudgetManager(PostgresBudgetBackend(p), cfg, clock=clock, reader=reader) for p in pools]
    granted: list[str] = []
    duplicates: list[str] = []
    peak = 0.0

    async def worker(manager: BudgetManager) -> None:
        nonlocal peak
        while True:
            try:
                ask = queue.popleft()
            except IndexError:
                ask = None
            out = await (manager.request(ask) if ask is not None else manager.admit_waiting())
            peak = max(peak, budget.held(out.state) + out.state.bucket.spent)
            for job in out.granted:
                if job in granted:
                    duplicates.append(job)
                    continue
                granted.append(job)
                await asyncio.sleep(0.001)  # the "fetch"
                await manager.settle(job, 0)
            if ask is None and not out.state.waiting and budget.held(out.state) == 0:
                return
            if ask is None and not out.granted:
                await asyncio.sleep(0.005)

    async def go():
        await managers[0].sync()
        await asyncio.gather(*(worker(m) for m in managers))

    try:
        asyncio.run(go())
    finally:
        for p in pools:
            p.close()
    assert 0 < peak <= usable
    assert sorted(granted) == sorted(f"j{i}" for i in range(40))
    assert duplicates == []
