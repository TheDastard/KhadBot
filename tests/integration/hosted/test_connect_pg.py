"""
tests/integration/hosted/test_connect_pg.py

The pools survive their connections being closed by the server, as a Postgres restart does: ``open_pool``'s sync pool
(the API, the ``jobs`` table) and the worker's procrastinate pool both check a connection before handing it out and
replace a dead one. The server end is closed with ``pg_terminate_backend``, which fails the client with the same
``AdminShutdown`` a restart does, without restarting the shared database.
"""

from __future__ import annotations

import asyncio

import psycopg
import pytest

from khadbot.db import open_pool

pytestmark = pytest.mark.hosted


def _terminate(database_url: str, pids: list[int]) -> None:
    with psycopg.connect(database_url, autocommit=True) as admin:
        for pid in pids:
            admin.execute("SELECT pg_terminate_backend(%s)", (pid,))


def test_the_pool_replaces_a_connection_the_server_closed(database_url):
    pool = open_pool(database_url, min_size=1, max_size=1)
    try:
        with pool.connection() as conn:
            pid = conn.info.backend_pid
        _terminate(database_url, [pid])

        with pool.connection() as conn:  # without the pool's check this raises AdminShutdown
            assert conn.execute("SELECT 1").fetchone() == (1,)
            assert conn.info.backend_pid != pid
    finally:
        pool.close()


def test_the_worker_pool_replaces_a_connection_the_server_closed(database_url):
    from khadbot.jobs.queue import build_queue

    async def check(jobs_pool) -> None:
        queue = build_queue(pool=jobs_pool, database_url=database_url)
        async with queue.open():
            aio_pool = queue.app.connector.pool  # type: ignore[attr-defined]
            async with aio_pool.connection() as conn:
                pid = conn.info.backend_pid
            _terminate(database_url, [pid])

            async with aio_pool.connection() as conn:
                assert await (await conn.execute("SELECT 1")).fetchone() == (1,)
                assert conn.info.backend_pid != pid

    jobs_pool = open_pool(database_url, min_size=1, max_size=1)
    try:
        # psycopg's async connections need the selector event loop on Windows.
        asyncio.run(check(jobs_pool), loop_factory=asyncio.SelectorEventLoop)
    finally:
        jobs_pool.close()
