"""
tests/integration/hosted/test_watch_pg.py

Live report watches on real Postgres (migration 0007) with procrastinate's own schema: the ``watches`` table contract
(tests/helpers/jobs/watch_store_contract.py), and a worker running a watch end to end: the first poll ingests the
report's boss fights as the user, as an ordinary ingest; the next poll waits in the queue for one interval; and
stopping the watch cancels it.

The end-to-end test runs its coroutine on a selector event loop, which psycopg's async connections need on Windows.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from helpers.db.seed import PostgresSeed
from helpers.jobs.synth_queue import synth_env
from helpers.jobs.watch import QUEUE_CONFIG, FakeResolver, StubWcl, fight
from helpers.jobs.watch_store_contract import WatchStoreContract
from procrastinate import PsycopgConnector

from khadbot.auth.pg import PostgresAuthStore
from khadbot.config import WatchConfig
from khadbot.db import PostgresReadModelProjector, migrate
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.status import JobState, JobStore, PostgresJobBackend
from khadbot.jobs.watch_store import PostgresWatchBackend, StopReason, WatchStore

CODE = "SYNTH01"


def run[T](coro: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(coro(), loop_factory=asyncio.SelectorEventLoop)  # type: ignore[arg-type]


@pytest.fixture
def user_id(pool) -> str:
    migrate(pool)
    return PostgresAuthStore(pool).upsert_user(4242, "Khadgar", datetime.now(UTC)).id


@pytest.fixture
def backend(pool) -> PostgresWatchBackend:
    migrate(pool)
    return PostgresWatchBackend(pool)


@pytest.fixture
def seed(backend, pool) -> PostgresSeed:
    return PostgresSeed(pool)


@pytest.fixture
def duplicate_key() -> type[Exception]:
    from psycopg.errors import UniqueViolation

    return UniqueViolation


class TestWatchStore(WatchStoreContract):
    pass


def test_a_worker_runs_a_watch_end_to_end(pool, database_url, schema_name, user_id, tmp_path):
    env = synth_env(tmp_path)
    env.context.projector = PostgresReadModelProjector(env.raw, pool=lambda: pool)
    env.context.client = StubWcl([fight(1, start=100000, end=160000), fight(2, start=300000, end=380000)])  # type: ignore[assignment]
    env.context.resolver = FakeResolver()
    connector = PsycopgConnector(
        conninfo=database_url, min_size=1, max_size=6, kwargs={"options": f"-c search_path={schema_name}"}
    )
    queue = JobQueue(
        JobStore(PostgresJobBackend(pool)),
        connector,
        config=QUEUE_CONFIG,
        context_factory=lambda: env.context,
        watches=WatchStore(PostgresWatchBackend(pool)),
        watch_config=WatchConfig(poll_interval_s=180),
    )

    async def go():
        async with queue.open():
            rec, _ = await queue.watches.start(CODE, user_id)
            for _ in range(6):
                await queue.run_worker(
                    queues=["watch", "ingest", "process"],
                    wait=False,
                    listen_notify=False,
                    install_signal_handlers=False,
                )
            polled = await queue.watches.store.get(rec.id)
            stopped = await queue.watches.stop(CODE, user_id)
        return polled, stopped

    polled, stopped = run(go)
    assert polled is not None and polled.active and polled.polls == 1 and set(polled.fights) == {1, 2}
    assert stopped is not None and stopped.stop_reason is StopReason.USER
    with pool.connection() as conn:
        ingests = conn.execute(
            "SELECT state, auth_kind, requested_by, spec FROM jobs WHERE kind = 'ingest' ORDER BY created_at"
        ).fetchall()
        polls = conn.execute(
            "SELECT status, scheduled_at, queueing_lock, args FROM procrastinate_jobs "
            "WHERE task_name = 'khadbot.watch_report' ORDER BY id"
        ).fetchall()
        pulls = conn.execute("SELECT count(*) FROM pulls WHERE report_code = %s", (CODE,)).fetchone()[0]
    # The watch's ingest ran; the stop queued the replay auras of its fights, which no worker has taken yet.
    assert [(s, a, u) for s, a, u, _ in ingests] == [
        (JobState.DONE.value, "user", user_id),
        (JobState.QUEUED.value, "user", user_id),
    ]
    assert [(i[3]["fights"], i[3]["replay_auras"]) for i in ingests] == [([1, 2], "skip"), ([1, 2], "only")]
    # Fights logged before the watch began are an ordinary ingest, not live.
    assert ingests[0][3]["live"] is False and ingests[0][3]["fights"] == [1, 2]
    assert pulls == 2
    assert [p[0] for p in polls] == ["succeeded", "cancelled"]  # the first poll ran; the next was dropped by the stop
    assert polls[1][1] is not None and polls[1][2] == f"watch:{polled.id}" and polls[1][3] == {"watch_id": polled.id}
