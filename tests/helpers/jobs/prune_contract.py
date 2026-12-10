"""
tests/helpers/jobs/prune_contract.py

The behaviour every ``PruneStore`` must have, as one test class: finished ``jobs`` rows that ended before the cutoff go
and nothing else does, an ingest goes only with all its process jobs, a process job stays while its ingest is active,
expired sessions and sign-in states go while live ones stay, and worker heartbeat rows go once unseen since the cutoff. tests/unit/jobs/test_prune.py runs it on the
in-memory store and tests/integration/hosted/test_prune_pg.py on Postgres.

Each module defines ``job_backend`` (an empty ``JobBackend``), ``auth_store`` (an empty ``AuthStore``),
``worker_store`` (an empty ``WorkerStore``) and ``prune_store`` (the ``PruneStore`` over all three).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from helpers.jobs.worker_store_contract import worker
from khadbot.auth.store import LoginState, SessionRecord
from khadbot.jobs.health import list_workers
from khadbot.jobs.prune import prune_rows
from khadbot.jobs.status import JobKind, JobRecord, JobState

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)
CUTOFF = NOW - 30 * DAY


def job(
    job_id: str,
    state: JobState,
    *,
    ended: datetime | None,
    kind: JobKind = JobKind.PROCESS,
    parent: str | None = None,
    updated: datetime | None = None,
) -> JobRecord:
    """A ``jobs`` row created 60 days before ``NOW`` that finished at ``ended``."""
    created = NOW - 60 * DAY
    return JobRecord(
        id=job_id,
        kind=kind,
        report_code="R1",
        pull_key=None if kind is JobKind.INGEST else f"R1:{job_id}",
        parent_id=parent,
        state=state,
        spec={},
        created_at=created,
        finished_at=ended,
        updated_at=updated or ended or created,
    )


def insert(backend, *rows: JobRecord) -> None:
    with backend.transaction() as tx:
        for rec in rows:
            tx.insert(rec)


def remaining(backend, *job_ids: str) -> set[str]:
    with backend.transaction() as tx:
        return {job_id for job_id in job_ids if tx.load(job_id) is not None}


class PruneStoreContract:
    def test_only_finished_rows_older_than_the_cutoff_go(self, job_backend, prune_store):
        insert(
            job_backend,
            job("done-old", JobState.DONE, ended=CUTOFF - DAY),
            job("failed-old", JobState.FAILED, ended=CUTOFF - DAY),
            job("cancelled-old", JobState.CANCELLED, ended=CUTOFF - DAY),
            job("done-young", JobState.DONE, ended=CUTOFF + DAY),
            job("running-old", JobState.RUNNING, ended=None),
            job("queued-old", JobState.QUEUED, ended=None),
            job("waiting-old", JobState.WAITING_BUDGET, ended=None),
        )
        assert prune_store.delete_finished_jobs(CUTOFF) == 3
        everything = ("done-old", "failed-old", "cancelled-old", "done-young", "running-old", "queued-old")
        assert remaining(job_backend, *everything, "waiting-old") == {
            "done-young",
            "running-old",
            "queued-old",
            "waiting-old",
        }
        assert prune_store.delete_finished_jobs(CUTOFF) == 0

    def test_a_row_without_a_finish_time_ages_from_its_last_update(self, job_backend, prune_store):
        insert(
            job_backend,
            job("dropped-old", JobState.CANCELLED, ended=None, updated=CUTOFF - DAY),
            job("dropped-young", JobState.CANCELLED, ended=None, updated=CUTOFF + DAY),
        )
        assert prune_store.delete_finished_jobs(CUTOFF) == 1
        assert remaining(job_backend, "dropped-old", "dropped-young") == {"dropped-young"}

    def test_an_ingest_goes_only_with_all_its_process_jobs(self, job_backend, prune_store):
        insert(
            job_backend,
            job("ingest-a", JobState.DONE, ended=CUTOFF - DAY, kind=JobKind.INGEST),
            job("ingest-b", JobState.DONE, ended=CUTOFF - DAY, kind=JobKind.INGEST),
        )
        insert(
            job_backend,
            job("a1", JobState.DONE, ended=CUTOFF - 2 * DAY, parent="ingest-a"),
            job("a2", JobState.FAILED, ended=CUTOFF - 2 * DAY, parent="ingest-a"),
            job("b1", JobState.DONE, ended=CUTOFF - 2 * DAY, parent="ingest-b"),
            job("b2", JobState.DONE, ended=CUTOFF + DAY, parent="ingest-b"),  # finished after the cutoff
        )
        assert prune_store.delete_finished_jobs(CUTOFF) == 4
        assert remaining(job_backend, "ingest-a", "a1", "a2", "ingest-b", "b1", "b2") == {"ingest-b", "b2"}

    def test_a_process_job_stays_while_its_ingest_is_active(self, job_backend, prune_store):
        insert(job_backend, job("ingest", JobState.RUNNING, ended=None, kind=JobKind.INGEST))
        insert(job_backend, job("child", JobState.FAILED, ended=CUTOFF - DAY, parent="ingest"))
        assert prune_store.delete_finished_jobs(CUTOFF) == 0
        assert remaining(job_backend, "ingest", "child") == {"ingest", "child"}

    def test_expired_sessions_and_sign_in_states_go(self, auth_store, prune_store):
        user = auth_store.upsert_user(1, "One", NOW)
        for id_hash, expires in (("expired", NOW - DAY), ("at-now", NOW), ("live", NOW + DAY)):
            auth_store.create_session(
                SessionRecord(
                    id_hash=id_hash,
                    user_id=user.id,
                    created_at=NOW - 2 * DAY,
                    expires_at=expires,
                    last_seen_at=NOW - DAY,
                )  # fmt: skip
            )
        for state_hash, expires in (("old-state", NOW - DAY), ("new-state", NOW + DAY)):
            auth_store.put_login_state(
                LoginState(state_hash=state_hash, verifier_enc="v", browser_hash="b", next_path="/", expires_at=expires)
            )
        assert prune_store.delete_expired_sessions(NOW) == 2
        assert prune_store.delete_expired_login_states(NOW) == 1
        assert auth_store.get_session("live") is not None
        assert auth_store.get_session("expired") is None and auth_store.get_session("at-now") is None
        assert auth_store.take_login_state("new-state", NOW) is not None
        assert prune_store.delete_expired_sessions(NOW) == 0

    def test_workers_unseen_since_the_cutoff_go(self, worker_store, prune_store):
        worker_store.upsert(worker("dead", seen=CUTOFF - DAY))
        worker_store.upsert(worker("at-cutoff", seen=CUTOFF))
        worker_store.upsert(worker("live", seen=NOW))
        assert prune_store.delete_unseen_workers(CUTOFF) == 1
        assert {r.hostname for r in list_workers(worker_store)} == {"at-cutoff", "live"}
        assert prune_store.delete_unseen_workers(CUTOFF) == 0

    def test_a_prune_pass_counts_what_each_table_lost(self, job_backend, auth_store, worker_store, prune_store):
        insert(job_backend, job("old", JobState.DONE, ended=CUTOFF - DAY))
        user = auth_store.upsert_user(1, "One", NOW)
        auth_store.create_session(
            SessionRecord(
                id_hash="s", user_id=user.id, created_at=NOW - 2 * DAY, expires_at=NOW - DAY, last_seen_at=NOW - DAY
            )  # fmt: skip
        )
        worker_store.upsert(worker("dead", seen=NOW - 8 * DAY))
        worker_store.upsert(worker("quiet", seen=NOW - 6 * DAY))
        result = prune_rows(prune_store, jobs_retention=30 * DAY, workers_retention=7 * DAY, now=NOW)
        assert (result.jobs, result.sessions, result.login_states, result.workers) == (1, 1, 0, 1)
