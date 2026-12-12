"""
tests/unit/jobs/test_prune.py

The row prune: the prune store contract (tests/helpers/jobs/prune_contract.py) on the in-memory store, which Postgres
runs in tests/integration/hosted/test_prune_pg.py; the retention floor; and the queue's prune task (its schedule, what
it asks procrastinate to delete, and the rows it removes).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from helpers.auth.memory_store import MemoryAuthStore
from helpers.jobs.memory_backends import MemoryJobBackend, MemoryPruneStore, MemoryWorkerStore, memory_watch_store
from helpers.jobs.prune_contract import CUTOFF, DAY, NOW, PruneStoreContract, insert, job, meta, remaining
from helpers.jobs.worker_store_contract import worker
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig, RetentionConfig
from khadbot.encounter.ingest.fetch import FETCHED_AT_KEY
from khadbot.jobs.prune import listed_fights, prune_rows
from khadbot.jobs.queue import CLEANUP_TASK, PRUNE_TASK, JobQueue
from khadbot.jobs.status import JobState, JobStore


@pytest.fixture
def job_backend() -> MemoryJobBackend:
    return MemoryJobBackend()


@pytest.fixture
def auth_store() -> MemoryAuthStore:
    return MemoryAuthStore()


@pytest.fixture
def worker_store() -> MemoryWorkerStore:
    return MemoryWorkerStore()


@pytest.fixture
def prune_store(job_backend, auth_store, worker_store) -> MemoryPruneStore:
    return MemoryPruneStore(job_backend, auth_store, worker_store)


class MemoryPullRows:
    def __init__(self, store: MemoryPruneStore) -> None:
        self.store = store

    def add(self, report_code: str, fight_id: int, projected_at: datetime) -> None:
        self.store.pulls[(report_code, fight_id)] = projected_at

    def fights(self, report_code: str) -> set[int]:
        return {fight for code, fight in self.store.pulls if code == report_code}


@pytest.fixture
def pull_rows(prune_store) -> MemoryPullRows:
    return MemoryPullRows(prune_store)


class TestMemoryPruneStore(PruneStoreContract):
    pass


# ===========================================================================
# Fight lists
# ===========================================================================


@pytest.mark.parametrize(
    "stored",
    [
        None,
        {},
        meta(),
        meta(1, fetched_at=None),
        {**meta(1), "fights": None},
        {**meta(1), "fights": [{"id": "1"}]},
        {**meta(1), "fights": [{"id": True}]},
        {**meta(1), "fights": [{"name": "no id"}]},
        {**meta(1), FETCHED_AT_KEY: "yesterday"},
        {**meta(1), FETCHED_AT_KEY: "2026-12-01T12:00:00"},  # no timezone
    ],
)
def test_a_report_without_a_stamped_fight_list_is_left_alone(stored):
    assert listed_fights(stored) is None


def test_a_fight_list_gives_its_ids_and_fetch_time():
    assert listed_fights(meta(4, 1, 7)) == ({1, 4, 7}, NOW - DAY)


# ===========================================================================
# Retention floor
# ===========================================================================


def test_a_jobs_retention_under_a_day_is_refused(prune_store):
    with pytest.raises(ValueError, match="at least one day"):
        prune_rows(prune_store, jobs_retention=timedelta(hours=23))


def test_a_workers_retention_under_a_day_is_refused(prune_store):
    with pytest.raises(ValueError, match="workers retention period must be at least one day"):
        prune_rows(prune_store, jobs_retention=timedelta(days=30), workers_retention=timedelta(hours=23))


def test_a_gone_reports_retention_under_a_day_is_refused(prune_store):
    with pytest.raises(ValueError, match="gone reports retention period must be at least one day"):
        prune_rows(prune_store, jobs_retention=timedelta(days=30), gone_retention=timedelta(hours=23))


def test_the_retention_config_refuses_a_gone_reports_retention_under_a_day(monkeypatch):
    monkeypatch.setenv("KHADBOT_RETENTION_GONE_REPORTS_DAYS", "0")
    with pytest.raises(ValueError, match="gone reports retention must be at least one day"):
        RetentionConfig()


@pytest.mark.parametrize("field", ["jobs_days", "queue_jobs_days", "workers_days", "gone_reports_days"])
def test_the_config_refuses_a_retention_under_a_day(field):
    with pytest.raises(ValueError, match="at least one day"):
        RetentionConfig(**{field: 0})


def test_the_defaults_keep_thirty_days_and_dead_workers_for_seven():
    config = RetentionConfig()
    assert (
        config.jobs_days,
        config.queue_jobs_days,
        config.workers_days,
        config.gone_reports_days,
        config.prune_cron,
    ) == (30, 30, 7, 30, "47 3 * * *")


# ===========================================================================
# The queue's prune task
# ===========================================================================


class StubRawCache:
    def __init__(self, metas: dict[str, dict]) -> None:
        self.metas = metas

    def report_meta(self, code: str) -> dict | None:
        return self.metas.get(code)


def make_queue(
    prune_store=None,
    cron: str = "47 3 * * *",
    jobs_days: int = 30,
    workers_days: int = 7,
    raw: StubRawCache | None = None,
    gone_reports_days: int = 30,
) -> JobQueue:
    return JobQueue(
        JobStore(MemoryJobBackend()),
        InMemoryConnector(),
        watches=memory_watch_store(),
        config=QueueConfig(),
        retention=RetentionConfig(
            cleanup_cron="",
            prune_cron=cron,
            jobs_days=jobs_days,
            queue_jobs_days=7,
            workers_days=workers_days,
            gone_reports_days=gone_reports_days,
        ),
        prune=prune_store,
        context_factory=lambda: SimpleNamespace(raw_cache=lambda: raw or StubRawCache({})),  # type: ignore[arg-type,return-value]
    )


class TestPruneTask:
    def test_the_prune_is_a_periodic_task_on_the_process_queue(self):
        queue = make_queue()
        periodic = list(queue.app.periodic_registry.periodic_tasks.values())
        assert [p.task.name for p in periodic] == [PRUNE_TASK]
        assert periodic[0].task.queue == "process"
        assert periodic[0].cron == "47 3 * * *"

    def test_an_empty_cron_turns_the_schedule_off(self):
        queue = make_queue(cron="")
        assert not queue.app.periodic_registry.periodic_tasks
        assert PRUNE_TASK in queue.app.tasks and CLEANUP_TASK in queue.app.tasks

    async def test_it_removes_every_kind_of_finished_queue_job_past_the_queue_retention(self, monkeypatch):
        queue = make_queue()
        calls: list[dict] = []

        async def record(**kwargs) -> None:
            calls.append(kwargs)

        monkeypatch.setattr(queue.app.job_manager, "delete_old_jobs", record)
        assert await queue.run_prune() is None  # no prune store: only procrastinate's jobs
        assert calls == [
            {"nb_hours": 7 * 24, "include_failed": True, "include_cancelled": True, "include_aborted": True}
        ]

    async def test_it_removes_finished_queue_jobs_from_the_connector(self):
        queue = make_queue()
        connector = queue.app.connector
        await queue.app.tasks[PRUNE_TASK].defer_async(timestamp=0)
        (queue_job_id,) = connector.jobs
        connector.jobs[queue_job_id]["status"] = "succeeded"
        for event in connector.events[queue_job_id]:
            event["at"] -= timedelta(days=8)
        await queue.run_prune()
        assert not connector.jobs

    async def test_it_prunes_old_jobs_rows(self, job_backend, prune_store):
        insert(
            job_backend, job("old", JobState.DONE, ended=CUTOFF - 365 * DAY), job("live", JobState.RUNNING, ended=None)
        )
        result = await make_queue(prune_store).run_prune()
        assert result is not None and result.jobs == 1
        assert remaining(job_backend, "old", "live") == {"live"}

    async def test_it_prunes_dead_workers_rows_after_the_workers_retention(
        self, job_backend, worker_store, prune_store
    ):
        now = datetime.now(UTC)
        worker_store.upsert(worker("dead", seen=now - 4 * DAY))
        worker_store.upsert(worker("live", seen=now))
        result = await make_queue(prune_store, workers_days=3).run_prune()
        assert result is not None and result.workers == 1
        assert set(worker_store.rows) == {"live:1"}

    async def test_it_prunes_pulls_that_left_their_report_by_the_cached_fight_list(self, prune_store):
        now = datetime.now(UTC)
        for code, fight in (("R1", 1), ("R1", 2), ("R2", 2)):
            prune_store.pulls[(code, fight)] = now - 2 * DAY
        raw = StubRawCache({"R1": meta(1, fetched_at=now - DAY), "R2": meta(1, fetched_at=now - DAY)})
        result = await make_queue(prune_store, raw=raw).run_prune()
        assert result is not None and result.left_pulls == 2
        assert set(prune_store.pulls) == {("R1", 1)}

    async def test_it_deletes_reports_gone_past_the_gone_retention_unless_seen_since(self, prune_store):
        now = datetime.now(UTC)
        for code in ("old", "young", "back"):
            prune_store.pulls[(code, 1)] = now - 60 * DAY
        prune_store.gone.update({"old": now - 11 * DAY, "young": now - 9 * DAY, "back": now - 20 * DAY})
        raw = StubRawCache({"back": meta(1, fetched_at=now - DAY)})
        result = await make_queue(prune_store, raw=raw, gone_reports_days=10).run_prune()
        assert result is not None and (result.gone_reports, result.returned_reports) == (1, 1)
        assert set(prune_store.pulls) == {("young", 1), ("back", 1)}
        assert set(prune_store.gone) == {"young"}


class TestMarkReportGone:
    async def test_it_marks_a_report_with_rows(self, prune_store):
        prune_store.pulls[("R1", 1)] = datetime.now(UTC)
        await make_queue(prune_store).mark_report_gone("R1")
        assert set(prune_store.gone) == {"R1"}

    async def test_without_a_prune_store_it_does_nothing(self):
        await make_queue(None).mark_report_gone("R1")

    async def test_a_failing_store_never_raises(self, prune_store, monkeypatch, caplog):
        def broken(*_args):
            raise RuntimeError("database gone")

        monkeypatch.setattr(prune_store, "mark_report_gone", broken)
        await make_queue(prune_store).mark_report_gone("R1")
        assert "Could not mark report R1 as gone" in caplog.text
