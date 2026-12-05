"""
tests/unit/jobs/test_watch_store.py

The ``watches`` table contract (tests/helpers/jobs/watch_store_contract.py) on the in-memory backend. Postgres runs the
same contract in tests/integration/hosted/test_watch_pg.py.
"""

from __future__ import annotations

import pytest
from helpers.db.seed import MemorySeed
from helpers.jobs.memory_backends import MemoryWatchBackend
from helpers.jobs.watch_store_contract import WatchStoreContract
from helpers.memory_tables import DuplicateKeyError


@pytest.fixture
def backend() -> MemoryWatchBackend:
    return MemoryWatchBackend()


@pytest.fixture
def seed() -> MemorySeed:
    return MemorySeed()


@pytest.fixture
def duplicate_key() -> type[Exception]:
    return DuplicateKeyError


class TestWatchStore(WatchStoreContract):
    pass
