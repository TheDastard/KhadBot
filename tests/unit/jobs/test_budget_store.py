"""
tests/unit/jobs/test_budget_store.py

``BudgetManager`` over the in-memory backend: the budget contract (tests/helpers/jobs/budget_contract.py), which
Postgres runs in tests/integration/hosted/test_budget_pg.py, plus what is the manager's alone: no reader means no sync.
"""

from __future__ import annotations

import pytest
from helpers.db.seed import MemorySeed
from helpers.jobs.budget import budget_config
from helpers.jobs.budget_contract import BudgetContract
from helpers.jobs.memory_backends import MemoryBudgetBackend

from khadbot.jobs.budget_store import BudgetManager


@pytest.fixture
def backend() -> MemoryBudgetBackend:
    return MemoryBudgetBackend()


@pytest.fixture
def seed(backend) -> MemorySeed:
    def report(code: str, guild_id: int | None) -> None:
        if guild_id is not None:
            backend.guilds[code] = str(guild_id)

    return MemorySeed(report)


class TestBudgetManager(BudgetContract):
    pass


async def test_no_reader_means_no_sync():
    manager = BudgetManager(MemoryBudgetBackend(), budget_config(), reader=None)
    assert not await manager.sync()
