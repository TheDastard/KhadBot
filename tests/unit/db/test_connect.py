"""
tests/unit/db/test_connect.py

Pool construction and the mode switch in wiring.findings_store. No Postgres: ConnectionPool is replaced.
"""

from __future__ import annotations

import pytest

from khadbot import wiring
from khadbot.config import DatabaseConfig, DeploymentMode, reset_config
from khadbot.db import PostgresFindingsStore, connect
from khadbot.encounter.findings import SqliteFindingsStore


class FakePool:
    instances: list[FakePool] = []

    def __init__(self, conninfo, **kwargs):
        self.conninfo = conninfo
        self.kwargs = kwargs
        self.opened = None
        self.closed = False
        FakePool.instances.append(self)

    @staticmethod
    def check_connection(conn):
        """Stands in for ConnectionPool.check_connection, which open_pool passes as the pool's check."""

    def open(self, **kwargs):
        self.opened = kwargs

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for var in ("KHADBOT_MODE", "DATABASE_URL", "KHADBOT_DB_POOL_MIN", "KHADBOT_DB_POOL_MAX"):
        monkeypatch.delenv(var, raising=False)
    FakePool.instances = []
    monkeypatch.setattr(connect, "ConnectionPool", FakePool)
    monkeypatch.setattr(connect, "_pool", None)
    reset_config()
    yield
    reset_config()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def test_defaults_are_local_with_no_database():
    cfg = DatabaseConfig()
    assert cfg.mode is DeploymentMode.LOCAL
    assert cfg.hosted is False
    assert cfg.database_url == ""


def test_hosted_mode_and_pool_sizes_come_from_env(monkeypatch):
    monkeypatch.setenv("KHADBOT_MODE", "hosted")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:fake@db/x")
    monkeypatch.setenv("KHADBOT_DB_POOL_MAX", "4")
    cfg = DatabaseConfig()
    assert cfg.hosted is True
    assert (cfg.database_url, cfg.pool_min_size, cfg.pool_max_size) == ("postgresql://u:fake@db/x", 1, 4)


def test_unknown_mode_is_an_error(monkeypatch):
    monkeypatch.setenv("KHADBOT_MODE", "cloud")
    with pytest.raises(ValueError, match="cloud"):
        DatabaseConfig()


# ---------------------------------------------------------------------------
# Pool
# ---------------------------------------------------------------------------


def test_open_pool_requires_a_url():
    with pytest.raises(OSError, match="DATABASE_URL"):
        connect.open_pool()
    assert FakePool.instances == []


def test_open_pool_uses_env_url_and_waits(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:fake@db/x")
    pool = connect.open_pool()
    assert pool.conninfo == "postgresql://u:fake@db/x"
    assert pool.kwargs["open"] is False  # opened explicitly, so no implicit-open deprecation
    assert pool.opened["wait"] is True
    assert pool.kwargs["check"] is FakePool.check_connection  # dead connections are replaced, not handed out


def test_get_pool_is_shared_until_closed(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:fake@db/x")
    first = connect.get_pool()
    assert connect.get_pool() is first
    connect.close_pool()
    assert first.closed is True
    assert connect.get_pool() is not first


# ---------------------------------------------------------------------------
# Mode switch
# ---------------------------------------------------------------------------


def test_default_store_is_sqlite_in_local_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path))
    store = wiring.findings_store()
    assert isinstance(store, SqliteFindingsStore)
    assert store.db_path == tmp_path / "khadbot.sqlite"
    assert FakePool.instances == []  # local mode never touches the database


def test_default_store_is_postgres_in_hosted_mode(monkeypatch):
    monkeypatch.setenv("KHADBOT_MODE", "hosted")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:fake@db/x")
    store = wiring.findings_store()
    assert isinstance(store, PostgresFindingsStore)
    assert len(FakePool.instances) == 1


def test_local_findings_store_is_the_sqlite_file_under_a_given_dir_in_any_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("KHADBOT_MODE", "hosted")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:fake@db/x")
    store = wiring.local_findings_store(tmp_path)
    assert store.db_path == tmp_path / "khadbot.sqlite"
    assert FakePool.instances == []


def test_local_findings_store_defaults_to_the_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path))
    default = wiring.findings_store()
    assert isinstance(default, SqliteFindingsStore)
    assert wiring.local_findings_store().db_path == default.db_path == tmp_path / "khadbot.sqlite"
