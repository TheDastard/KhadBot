"""
tests/helpers/jobs/store_contract.py

The behaviour every ``jobs`` table backend must have, as test classes. tests/unit/jobs/test_status.py runs them on the
in-memory backend and tests/integration/hosted/test_jobs_pg.py on Postgres. Each defines a ``store`` fixture, a
``seed`` fixture (``helpers.db.seed``) for the users reviews name, and ``duplicate_key``, the exception an insert of an
existing key raises.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from khadbot.jobs import IngestReport, ProcessPull, ReviewPull
from khadbot.jobs.status import JobKind, JobState, NewJob
from khadbot.logging_setup import log_context


def ingest(job_id: str, code: str = "ABC", **spec) -> NewJob:
    return NewJob(
        id=job_id,
        kind=JobKind.INGEST,
        report_code=code,
        spec=IngestReport(code=code, **spec).model_dump(mode="json"),
    )


def process(job_id: str, parent: str | None, pull: str = "ABC:1") -> NewJob:
    return NewJob(
        id=job_id,
        kind=JobKind.PROCESS,
        report_code=pull.rpartition(":")[0],
        pull_key=pull,
        parent_id=parent,
        spec=ProcessPull(pull_key=pull).model_dump(mode="json"),
    )


class TestClaimIngest:
    async def test_a_second_request_returns_the_active_job(self, store):
        first, created = await store.claim_ingest(ingest("a"))
        again, created_again = await store.claim_ingest(ingest("b"))
        assert (created, created_again) == (True, False)
        assert again.id == first.id == "a"
        assert await store.get("b") is None

    async def test_a_different_report_is_a_different_job(self, store):
        await store.claim_ingest(ingest("a", "ABC"))
        _, created = await store.claim_ingest(ingest("b", "XYZ"))
        assert created

    async def test_a_running_ingest_still_answers(self, store):
        await store.claim_ingest(ingest("a"))
        await store.begin("a")
        job, created = await store.claim_ingest(ingest("b"))
        assert (job.id, created) == ("a", False)

    async def test_a_finished_ingest_does_not(self, store):
        await store.claim_ingest(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.DONE)
        job, created = await store.claim_ingest(ingest("b"))
        assert (job.id, created) == ("b", True)

    async def test_an_ingest_being_cancelled_is_not_returned(self, store):
        await store.claim_ingest(ingest("a"))
        await store.begin("a")
        await store.request_cancel("a")
        job, created = await store.claim_ingest(ingest("b"))
        assert (job.id, created) == ("b", True)

    async def test_an_ingest_that_does_not_cover_the_request_is_not_returned(self, store):
        await store.claim_ingest(ingest("a", fights=[1]))
        job, created = await store.claim_ingest(ingest("b", fights=[2]))
        assert (job.id, created) == ("b", True)


class TestLifecycle:
    async def test_begin_runs_a_queued_job_once(self, store):
        await store.create(ingest("a"))
        job = await store.begin("a")
        assert job is not None and job.state is JobState.RUNNING and job.attempts == 1
        assert await store.begin("a") is None  # already running

    async def test_begin_skips_a_missing_job(self, store):
        assert await store.begin("nope") is None

    async def test_finish_done(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        done = await store.finish("a", JobState.DONE)
        assert done is not None and done.state is JobState.DONE and done.finished_at is not None
        assert done.progress.fraction == 1.0

    async def test_finish_failed_keeps_the_typed_error(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.FAILED, error_code="wcl_error", error_message="nope")
        job = await store.get("a")
        assert job is not None
        assert (job.state, job.error_code, job.error_message) == (JobState.FAILED, "wcl_error", "nope")

    async def test_a_finished_job_stays_finished(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.DONE)
        await store.finish("a", JobState.FAILED, error_code="x", error_message="y")
        job = await store.get("a")
        assert job is not None and job.state is JobState.DONE

    async def test_requeue_then_begin_counts_the_attempt_and_clears_the_error(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.requeue("a", "wcl_rate_limited", "slow down")
        queued = await store.get("a")
        assert queued is not None and queued.state is JobState.QUEUED and queued.error_code == "wcl_rate_limited"
        again = await store.begin("a")
        assert again is not None and again.attempts == 2 and again.error_code is None

    async def test_progress_is_kept_per_pull(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.report_progress("a", None, "ingest", 0.0)
        await store.report_progress("a", "ABC:1", "fetched Deaths", 0.5)
        await store.report_progress("a", "ABC:2", "normalizing", 1.0)
        job = await store.get("a")
        assert job is not None
        assert (job.progress.stage, job.progress.fraction) == ("ingest", 0.0)
        assert job.progress.pulls["ABC:1"].stage == "fetched Deaths"
        assert job.progress.pulls["ABC:2"].fraction == 1.0

    async def test_progress_after_the_end_is_ignored(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.DONE)
        await store.report_progress("a", "ABC:1", "late", 0.1)
        job = await store.get("a")
        assert job is not None and "ABC:1" not in job.progress.pulls


class TestChildren:
    async def start_ingest_with_children(self, store, pulls=("ABC:1", "ABC:2")):
        await store.create(ingest("a"))
        await store.begin("a")
        for i, pull in enumerate(pulls):
            await store.create(process(f"p{i}", "a", pull))
        await store.finish("a", JobState.DONE, awaiting_children=True, points_spent=12.5)

    async def test_the_ingest_waits_for_its_process_jobs(self, store):
        await self.start_ingest_with_children(store)
        waiting = await store.get("a")
        assert waiting is not None and waiting.state is JobState.RUNNING and waiting.awaiting_children

        await store.begin("p0")
        await store.report_progress("p0", "ABC:1", "records", 0.5)
        parent = await store.get("a")
        assert parent is not None and parent.progress.pulls["ABC:1"].stage == "records"

        await store.finish("p0", JobState.DONE)
        assert (await store.get("a")).state is JobState.RUNNING  # type: ignore[union-attr]
        await store.begin("p1")
        await store.finish("p1", JobState.DONE)

        done = await store.get("a")
        assert done is not None and done.state is JobState.DONE and done.points_spent == 12.5
        assert {p.state for p in done.progress.pulls.values()} == {"done"}

    async def test_a_failed_pull_fails_the_ingest_after_the_others_finish(self, store):
        await self.start_ingest_with_children(store)
        await store.begin("p0")
        await store.finish("p0", JobState.FAILED, error_code="pull_not_ingested", error_message="no pull")
        await store.begin("p1")
        await store.finish("p1", JobState.DONE)
        job = await store.get("a")
        assert job is not None and job.state is JobState.FAILED
        assert job.error_code == "pulls_failed" and job.error_message == "1 of 2 pulls failed."
        assert job.progress.pulls["ABC:1"].error == "no pull"

    async def test_pulls_that_failed_to_ingest_fail_the_job(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.DONE, awaiting_children=True, failed_pulls={"ABC:3": "boom"})
        job = await store.get("a")
        assert job is not None and job.state is JobState.FAILED and job.progress.pulls["ABC:3"].state == "failed"

    async def test_no_children_finishes_at_once(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.finish("a", JobState.DONE, awaiting_children=True)
        assert (await store.get("a")).state is JobState.DONE  # type: ignore[union-attr]

    async def test_children_finishing_before_the_parent_still_settle_it(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.create(process("p0", "a"))
        await store.begin("p0")
        await store.finish("p0", JobState.DONE)
        assert (await store.get("a")).state is JobState.RUNNING  # type: ignore[union-attr]
        await store.finish("a", JobState.DONE, awaiting_children=True)
        assert (await store.get("a")).state is JobState.DONE  # type: ignore[union-attr]


class TestCancel:
    async def test_a_queued_job_is_cancelled_at_once(self, store):
        await store.create(ingest("a"))
        job, dropped = await store.request_cancel("a")
        assert job is not None and job.state is JobState.CANCELLED
        assert [d.id for d in dropped] == ["a"]
        assert await store.begin("a") is None

    async def test_a_running_job_is_flagged(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        job, dropped = await store.request_cancel("a")
        assert job is not None and job.state is JobState.RUNNING and job.cancel_requested
        assert dropped == []
        assert await store.cancel_requested("a")

    async def test_cancelling_an_ingest_cancels_its_queued_process_jobs_and_flags_the_running_ones(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.create(process("p0", "a", "ABC:1"))
        await store.create(process("p1", "a", "ABC:2"))
        await store.begin("p1")
        await store.finish("a", JobState.DONE, awaiting_children=True)

        job, dropped = await store.request_cancel("a")

        assert [d.id for d in dropped] == ["p0"]
        assert (await store.get("p0")).state is JobState.CANCELLED  # type: ignore[union-attr]
        assert await store.cancel_requested("p1") and await store.cancel_requested("a")
        assert job is not None and job.state is JobState.RUNNING  # waits for p1

        await store.finish("p1", JobState.CANCELLED)
        final = await store.get("a")
        assert final is not None and final.state is JobState.CANCELLED
        assert {p.state for p in final.progress.pulls.values()} == {"cancelled"}

    async def test_cancelling_an_ingest_whose_process_jobs_are_all_queued_ends_it_cancelled(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.create(process("p0", "a", "ABC:1"))
        await store.create(process("p1", "a", "ABC:2"))
        await store.finish("a", JobState.DONE, awaiting_children=True)

        job, dropped = await store.request_cancel("a")

        assert sorted(d.id for d in dropped) == ["p0", "p1"]
        assert job is not None and job.state is JobState.CANCELLED and not job.awaiting_children
        assert {p.state for p in job.progress.pulls.values()} == {"cancelled"}

    async def test_an_unknown_job(self, store):
        assert await store.request_cancel("nope") == (None, [])


class TestEvents:
    async def test_listeners_see_every_change_in_order(self, store):
        async with store.listen() as events:
            await store.create(ingest("a"))
            await store.begin("a")
            await store.report_progress("a", "ABC:1", "x", 0.1)
            await store.finish("a", JobState.DONE)
            seen = [await asyncio.wait_for(anext(events), 1) for _ in range(4)]
        assert seen == ["a", "a", "a", "a"]

    async def test_a_child_change_announces_the_parent_too(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        await store.create(process("p0", "a"))
        async with store.listen() as events:
            await store.begin("p0")
            await store.report_progress("p0", "ABC:1", "records", 0.5)
            seen = [await asyncio.wait_for(anext(events), 1) for _ in range(3)]
        assert seen == ["p0", "p0", "a"]


class TestActiveProcess:
    async def test_lists_only_the_active_process_jobs_of_the_report(self, store):
        await store.create(process("p1", None, "ABC:1"))
        await store.create(process("p2", None, "ABC:2"))
        await store.create(process("p3", None, "XYZ:1"))
        await store.create(ingest("i1"))
        await store.begin("p2")
        await store.finish("p2", JobState.DONE)

        active = await store.active_process("ABC")
        assert [(j.id, j.pull_key) for j in active] == [("p1", "ABC:1")]
        assert [j.id for j in await store.active_process("XYZ")] == ["p3"]
        assert await store.active_process("NONE") == []


class TestVisitorIngests:
    async def test_counts_the_active_ingests_visitors_opened(self, store):
        await store.create(ingest("v1", "AAA", fights=[1], visitor=True))
        await store.create(ingest("v2", "BBB", fights=[2], visitor=True))
        await store.create(ingest("v3", "CCC", fights=[3], visitor=True))
        await store.create(ingest("u1", "DDD"))  # background work: nobody requested it, and no visitor either
        mine = ingest("u2", "EEE", fights=[1], visitor=True).model_copy(update={"requested_by": None})
        await store.create(mine.model_copy(update={"id": "v4"}))
        assert await store.active_visitor_ingests() == 4
        await store.begin("v1")  # running still counts
        await store.wait_for_budget("v2")  # so does waiting for points
        assert await store.active_visitor_ingests() == 4
        await store.finish("v1", JobState.DONE)
        await store.finish("v3", JobState.FAILED)
        assert await store.active_visitor_ingests() == 2

    async def test_is_zero_without_visitor_ingests(self, store):
        await store.create(ingest("u1"))
        await store.create(process("p1", None))
        assert await store.active_visitor_ingests() == 0


class TestRequestId:
    async def test_a_job_keeps_the_request_id_of_the_log_context_it_was_created_in(self, store):
        with log_context(request_id="abcd1234efgh"):
            created = await store.create(ingest("i1"))
        assert created.request_id == "abcd1234efgh"
        assert (await store.get("i1")).request_id == "abcd1234efgh"

    async def test_a_claimed_ingest_keeps_it_too(self, store):
        with log_context(request_id="abcd1234efgh"):
            job, created = await store.claim_ingest(ingest("i1"))
        assert created and (await store.get(job.id)).request_id == "abcd1234efgh"

    async def test_a_child_inherits_its_parents_when_the_context_has_none(self, store):
        with log_context(request_id="abcd1234efgh"):
            await store.create(ingest("i1"))
        await store.create(process("p1", "i1"))
        assert (await store.get("p1")).request_id == "abcd1234efgh"

    async def test_the_context_wins_over_the_parent(self, store):
        with log_context(request_id="abcd1234efgh"):
            await store.create(ingest("i1"))
        with log_context(request_id="zzzz9999yyyy"):
            await store.create(process("p1", "i1"))
        assert (await store.get("p1")).request_id == "zzzz9999yyyy"

    async def test_a_job_queued_outside_a_request_has_none(self, store):
        await store.create(ingest("i1"))
        await store.create(process("p1", None))
        assert (await store.get("i1")).request_id is None and (await store.get("p1")).request_id is None


class TestRows:
    async def test_a_created_job_reads_back_as_it_was_returned(self, store):
        created = await store.create(ingest("a", fights=[3, 4]))
        assert await store.get("a") == created
        assert created.state is JobState.QUEUED and created.spec["fights"] == [3, 4]

    async def test_a_job_id_is_created_once(self, store, duplicate_key):
        await store.create(ingest("a"))
        with pytest.raises(duplicate_key):
            await store.create(ingest("a", "XYZ"))
        assert (await store.get("a")).report_code == "ABC"

    async def test_an_unknown_job_reads_as_none_and_changes_nothing(self, store):
        assert await store.get("nope") is None
        await store.set_queue_job_id("nope", 7)
        await store.report_progress("nope", None, "x", 0.5)
        assert await store.get("nope") is None
        assert not await store.cancel_requested("nope")

    async def test_the_queue_job_id_is_kept(self, store):
        await store.create(ingest("a"))
        await store.set_queue_job_id("a", 4242)
        assert (await store.get("a")).queue_job_id == 4242

    async def test_a_cancel_of_a_running_job_is_visible_to_the_worker(self, store):
        await store.create(ingest("a"))
        await store.begin("a")
        assert not await store.cancel_requested("a")
        await store.request_cancel("a")
        assert await store.cancel_requested("a")

    async def test_a_queued_job_waits_for_the_budget_and_resumes(self, store):
        await store.create(ingest("a"))
        assert await store.wait_for_budget("a") and await store.wait_for_budget("a")  # already waiting: still true
        assert (await store.get("a")).state is JobState.WAITING_BUDGET
        assert await store.resume_from_budget("a")
        assert (await store.get("a")).state is JobState.QUEUED
        await store.begin("a")
        assert not await store.wait_for_budget("a")  # running: no longer in line


def review(job_id: str, user: str, pull: str = "ABC:1", **spec) -> NewJob:
    return NewJob(
        id=job_id,
        kind=JobKind.REVIEW,
        report_code=pull.rpartition(":")[0],
        pull_key=pull,
        requested_by=user,
        spec=ReviewPull(pull_key=pull, **spec).model_dump(mode="json"),
    )


class TestReviews:
    """``claim_review``: a rolling per-user quota, with an identical active review followed instead of repeated."""

    @staticmethod
    def since() -> datetime:
        return datetime.now(UTC) - timedelta(hours=24)

    async def test_reviews_are_claimed_until_the_limit_then_refused(self, store, seed):
        seed.users("u1")
        claims = [
            await store.claim_review(review(f"r{n}", "u1", f"ABC:{n}"), limit=2, since=self.since()) for n in (1, 2, 3)
        ]
        assert [c.created for c in claims] == [True, True, False]
        assert claims[2].job is None and len(claims[2].counted) == 2
        assert await store.get("r3") is None

    async def test_another_users_quota_is_their_own(self, store, seed):
        seed.users("u1", "u2")
        await store.claim_review(review("r1", "u1", "ABC:1"), limit=1, since=self.since())
        assert (await store.claim_review(review("r2", "u1", "ABC:2"), limit=1, since=self.since())).job is None
        assert (await store.claim_review(review("r3", "u2", "ABC:2"), limit=1, since=self.since())).created

    async def test_an_identical_active_review_is_followed_and_costs_nothing(self, store, seed):
        seed.users("u1", "u2")
        mine = await store.claim_review(review("r1", "u1"), limit=1, since=self.since())
        theirs = await store.claim_review(review("r2", "u2"), limit=1, since=self.since())
        assert not theirs.created and theirs.job is not None and theirs.job.id == mine.job.id == "r1"
        assert theirs.counted == [] and await store.reviews_since("u2", self.since()) == []
        # a review at another depth is a different job, and the limit-1 user has no slot left for it
        assert (await store.claim_review(review("r3", "u1", depth="deep"), limit=1, since=self.since())).job is None

    async def test_failed_and_unstarted_cancelled_reviews_give_the_slot_back(self, store, seed):
        seed.users("u1")
        await store.claim_review(review("r1", "u1", "ABC:1"), limit=1, since=self.since())
        assert (await store.claim_review(review("r2", "u1", "ABC:2"), limit=1, since=self.since())).job is None
        await store.finish("r1", JobState.FAILED, error_code="internal_error")
        assert (await store.claim_review(review("r3", "u1", "ABC:2"), limit=1, since=self.since())).created
        await store.request_cancel("r3")  # still queued: cancelled at once, before it started
        assert (await store.claim_review(review("r4", "u1", "ABC:3"), limit=1, since=self.since())).created

    async def test_a_review_cancelled_while_running_keeps_its_slot(self, store, seed):
        seed.users("u1")
        await store.claim_review(review("r1", "u1", "ABC:1"), limit=1, since=self.since())
        await store.begin("r1")
        await store.request_cancel("r1")
        await store.finish("r1", JobState.CANCELLED)
        assert (await store.claim_review(review("r2", "u1", "ABC:2"), limit=1, since=self.since())).job is None
        assert len(await store.reviews_since("u1", self.since())) == 1

    async def test_a_review_being_cancelled_is_not_followed(self, store, seed):
        seed.users("u1", "u2")
        await store.claim_review(review("r1", "u1"), limit=5, since=self.since())
        await store.begin("r1")
        await store.request_cancel("r1")
        again = await store.claim_review(review("r2", "u2"), limit=5, since=self.since())
        assert again.created and again.job is not None and again.job.id == "r2"

    async def test_reviews_since_counts_only_the_window_oldest_first(self, store, seed):
        seed.users("u1")
        await store.claim_review(review("r1", "u1", "ABC:1"), limit=5, since=self.since())
        await store.claim_review(review("r2", "u1", "ABC:2"), limit=5, since=self.since())
        counted = await store.reviews_since("u1", self.since())
        assert len(counted) == 2 and counted == sorted(counted)
        assert await store.reviews_since("u1", datetime.now(UTC) + timedelta(minutes=1)) == []

    async def test_active_reviews_lists_the_pulls_queued_and_running_reviews(self, store, seed):
        seed.users("u1")
        await store.claim_review(review("r1", "u1", "ABC:1"), limit=5, since=self.since())
        await store.claim_review(review("r2", "u1", "ABC:1", depth="deep"), limit=5, since=self.since())
        await store.claim_review(review("r3", "u1", "ABC:2"), limit=5, since=self.since())
        await store.begin("r2")
        assert [j.id for j in await store.active_reviews("ABC:1")] == ["r1", "r2"]
        await store.finish("r1", JobState.DONE)
        assert [j.id for j in await store.active_reviews("ABC:1")] == ["r2"]
        assert await store.active_reviews("ABC:9") == []
