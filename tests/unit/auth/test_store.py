"""
tests/unit/auth/test_store.py

The ``AuthStore`` contract (tests/helpers/auth/store_contract.py) on ``MemoryAuthStore``. Postgres runs the same
contract in tests/integration/hosted/test_auth_pg.py.
"""

from __future__ import annotations

import pytest
from helpers.auth.memory_store import MemoryAuthStore
from helpers.auth.store_contract import AuthStoreContract
from helpers.memory_tables import DuplicateKeyError


@pytest.fixture
def duplicate_key() -> type[Exception]:
    return DuplicateKeyError


class TestMemoryAuthStore(AuthStoreContract):
    @pytest.fixture
    def store(self) -> MemoryAuthStore:
        return MemoryAuthStore()
