"""
tests/integration/hosted/test_usage_pg.py

The usage ledger on real Postgres (migrations 0008 and 0012): the ledger contract (tests/helpers/jobs/usage_contract.py)
over the ``usage`` table, migration 0012 numbering an existing job's WCL row with the job's last run, an ingest job run
by a worker leaving one WCL row that matches its ``jobs.points_spent``, a retried ingest leaving one row per run, and a
review job writing its findings and usage rows to Postgres.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime

import pytest
from helpers.db.seed import PostgresSeed
from helpers.jobs.budget import CountingWclClient
from helpers.jobs.synth_queue import synth_env
from helpers.jobs.usage_contract import UsageLedgerContract
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig
from khadbot.db import migrate
from khadbot.db.migrate import MIGRATIONS_DIR
from khadbot.jobs import IngestReport
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.status import JobStore, PostgresJobBackend
from khadbot.jobs.usage import PostgresUsageLedger, wcl_entry
from khadbot.jobs.watch_store import PostgresWatchBackend, WatchStore
from khadbot.wcl.client import WarcraftLogsNetworkError

EPOCH = datetime(2020, 1, 1, tzinfo=UTC)


def seed_rows(conn) -> None:
    conn.execute(
        "INSERT INTO users (id, wcl_user_id, name, created_at, last_login_at)"
        " VALUES ('u1', 1, 'One', now(), now()), ('u2', 2, 'Two', now(), now())"
    )
    conn.execute("INSERT INTO reports (code, guild_id) VALUES ('GUILDED', 77), ('LONER', NULL)")


@pytest.fixture
def ledger(pool) -> PostgresUsageLedger:
    migrate(pool)
    return PostgresUsageLedger(pool)


@pytest.fixture
def seed(ledger, pool) -> PostgresSeed:
    return PostgresSeed(pool)


class TestUsageLedger(UsageLedgerContract):
    pass


def test_the_migration_gives_an_existing_jobs_wcl_row_its_last_run(pool, tmp_path):
    before = tmp_path / "migrations"
    before.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) < 12:
            shutil.copy(path, before / path.name)
    migrate(pool, before)
    with pool.connection() as conn:
        conn.execute(
            "INSERT INTO jobs (id, kind, report_code, auth_kind, spec, attempts, created_at, updated_at)"
            " VALUES ('j1', 'ingest', 'R1', 'app', '{}', 3, now(), now())"
        )
        conn.execute("INSERT INTO usage (job_id, kind, wcl_points) VALUES ('j1', 'wcl', 12), (NULL, 'wcl', 4)")
        conn.execute("INSERT INTO usage (job_id, kind, model) VALUES ('j1', 'llm', 'm')")

    shutil.copy(MIGRATIONS_DIR / "0012_usage_wcl_runs.sql", before / "0012_usage_wcl_runs.sql")
    assert migrate(pool, before) == ["0012_usage_wcl_runs"]
    with pool.connection() as conn:
        rows = conn.execute("SELECT kind, job_id, run FROM usage ORDER BY id").fetchall()
    assert rows == [("wcl", "j1", 3), ("wcl", None, None), ("llm", "j1", None)]
    assert PostgresUsageLedger(pool).record(wcl_entry(5, job_id="j1", run=4))  # the job's next run gets its own row
    assert not PostgresUsageLedger(pool).record(wcl_entry(5, job_id="j1", run=3))


async def test_an_ingest_job_leaves_one_wcl_row_matching_its_points(pool, tmp_path):
    migrate(pool)
    env = synth_env(tmp_path)
    env.context.client = CountingWclClient(15.0)  # type: ignore[assignment]
    with pool.connection() as conn:
        seed_rows(conn)
    ledger = PostgresUsageLedger(pool)
    queue = JobQueue(
        JobStore(PostgresJobBackend(pool)),
        InMemoryConnector(),
        watches=WatchStore(PostgresWatchBackend(pool)),
        config=QueueConfig(max_retries=1, retry_backoff_s=0, progress_interval_s=0.01),
        context_factory=lambda: env.context,
        usage=ledger,
    )
    async with queue.open():
        job = (await queue.enqueue(IngestReport(code="SYNTH01", fights=[1]), requested_by="u1")).job
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)

    with pool.connection() as conn:
        spent = conn.execute("SELECT points_spent FROM jobs WHERE id = %s", (job.id,)).fetchone()[0]
        rows = conn.execute(
            "SELECT wcl_points, user_id, report_code FROM usage WHERE job_id = %s", (job.id,)
        ).fetchall()
    assert rows == [(spent, "u1", "SYNTH01")] and spent == 15.0


class FailingWclClient(CountingWclClient):
    """Measures its points like the counting stub, but every WCL query fails with a retryable network error."""

    async def query(self, *args, **kwargs):
        raise WarcraftLogsNetworkError("down")


async def test_a_retried_ingest_leaves_one_wcl_row_per_run(pool, tmp_path):
    migrate(pool)
    env = synth_env(tmp_path)
    env.context.client = FailingWclClient(15.0)  # type: ignore[assignment]
    queue = JobQueue(
        JobStore(PostgresJobBackend(pool)),
        InMemoryConnector(),
        watches=WatchStore(PostgresWatchBackend(pool)),
        config=QueueConfig(max_retries=1, retry_backoff_s=0, progress_interval_s=0.01),
        context_factory=lambda: env.context,
        usage=PostgresUsageLedger(pool),
    )
    spec = IngestReport(code="SYNTH01", fights=[1], refresh_meta=True)  # asks WCL first, after measuring
    async with queue.open():
        job = (await queue.enqueue(spec)).job
        for _ in range(2):  # one retry: two runs, both failing
            await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)

    with pool.connection() as conn:
        state, attempts = conn.execute("SELECT state, attempts FROM jobs WHERE id = %s", (job.id,)).fetchone()
        rows = conn.execute("SELECT run, wcl_points FROM usage WHERE job_id = %s ORDER BY run", (job.id,)).fetchall()
    assert (state, attempts) == ("failed", 2)
    assert rows == [(1, 15.0), (2, 15.0)]


async def test_a_review_job_writes_findings_and_usage_rows_to_postgres(pool, tmp_path, role_fakes, monkeypatch):
    from helpers.encounter.review_fakes import respond
    from helpers.fake_scripts import USAGE, calls, fake_model
    from helpers.jobs.ingest import fetch_and_normalize

    from khadbot.config import reset_config
    from khadbot.db import PostgresFindingsStore
    from khadbot.jobs import ReviewPull

    monkeypatch.setenv("ANALYST_MODEL", "test-analyst")
    reset_config()
    model = fake_model(respond, model_name="test-analyst", usage=USAGE)
    role_fakes["analyst"] = model
    migrate(pool)
    env = synth_env(tmp_path)
    env.context.findings = PostgresFindingsStore(pool)
    await fetch_and_normalize(IngestReport(code="SYNTH01", offline=True), env.context)
    with pool.connection() as conn:
        seed_rows(conn)
    queue = JobQueue(
        JobStore(PostgresJobBackend(pool)),
        InMemoryConnector(),
        watches=WatchStore(PostgresWatchBackend(pool)),
        config=QueueConfig(max_retries=1, retry_backoff_s=0, progress_interval_s=0.01),
        context_factory=lambda: env.context,
        usage=PostgresUsageLedger(pool),
    )
    spec = ReviewPull(pull_key="SYNTH01:1", model="test-analyst")
    async with queue.open():
        first = await queue.enqueue_review(spec, requested_by="u1", limit=5)
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)
        # a second user's request while nothing is in flight: the job runs again but is a cache hit, no model call
        before = len(calls(model))
        second = await queue.enqueue_review(spec, requested_by="u2", limit=5)
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)
    reset_config()

    with pool.connection() as conn:
        states = dict(conn.execute("SELECT id, state FROM jobs WHERE kind = 'review'").fetchall())
        usage = conn.execute(
            "SELECT user_id, model, input_tokens, cached_input_tokens, output_tokens FROM usage WHERE job_id = %s",
            (first.job.id,),
        ).fetchall()
        none_for_second = conn.execute("SELECT count(*) FROM usage WHERE job_id = %s", (second.job.id,)).fetchone()[0]
    assert states == {first.job.id: "done", second.job.id: "done"}
    assert len(usage) == before > 0 and set(usage) == {("u1", "test-analyst", 1000, 400, 200)}
    assert len(calls(model)) == before and none_for_second == 0
    stored = PostgresFindingsStore(pool).for_pull("SYNTH01:1")
    assert [f.claim for pf in stored for f in pf.findings] == ["The pull was reviewed"]
