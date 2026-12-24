"""
tests/unit/jobs/test_watch.py

The live report watch against a WCL stub whose report gains fights over time, on procrastinate's in-memory connector:
new boss fights are ingested once with the user's auth, the fights already logged when the watch starts as an
ordinary ingest and later ones with the live flag, trash and unfinished fights are ignored,
the watch stops after a quiet period, at its maximum length, when the user stops it, when the sign-in or the report
is gone and after repeated failures; the replay-only auras are fetched once, when the watch ends; one watch exists per report; polls draw live points from the WCL budget; each
poll runs under a request ID of its own, which the ingest it queues and that ingest's process jobs keep.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from helpers.auth.memory_store import MemoryAuthStore
from helpers.jobs.budget import FakeReader, budget_config
from helpers.jobs.memory_backends import MemoryBudgetBackend, MemoryJobBackend, MemoryPruneStore
from helpers.jobs.synth_queue import synth_env
from helpers.jobs.watch import FAKE_TOKEN, SYNTH_META, StubWcl, api_error, fight, make_watch_env

from khadbot.config import WatchConfig
from khadbot.encounter.ingest.fetch import FETCHED_AT_KEY
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.ingest.pipeline import estimate_replay_points
from khadbot.jobs import IngestReport, UserAuth
from khadbot.jobs.budget import estimate_points
from khadbot.jobs.budget_store import BudgetManager
from khadbot.jobs.failures import ErrorCode
from khadbot.jobs.status import JobKind, JobState
from khadbot.jobs.watch import finished_boss_fights
from khadbot.jobs.watch_store import StopReason, WatchState
from khadbot.logging_setup import current_log_context
from khadbot.wcl.client import WarcraftLogsPrivateReportError, WarcraftLogsReportNotFoundError

CODE = "SYNTH01"


@pytest.fixture
def env(tmp_path):
    return synth_env(tmp_path)


def watch_of(w, watch_id):
    return w.watch_rows.rows[watch_id]


def watch_jobs(w):
    return [j for j in w.connector.jobs.values() if j["task_name"] == "khadbot.watch_report"]


def fights_of(w):
    return [IngestReport.model_validate(j.spec).fights for j in w.ingests()]


# ---------------------------------------------------------------------------
# Starting
# ---------------------------------------------------------------------------


async def test_a_watch_queues_its_first_poll_at_once(env):
    w = make_watch_env(env)
    async with w.queue.open():
        rec, created = await w.service.start(CODE, "u1")
    assert created and rec.active and rec.user_id == "u1"
    stored = watch_of(w, rec.id)
    assert stored.queue_job_id is not None
    job = w.connector.jobs[stored.queue_job_id]
    assert (job["task_name"], job["queue_name"]) == ("khadbot.watch_report", "watch")
    assert job["args"] == {"watch_id": rec.id}  # an ID, no token
    assert job["scheduled_at"] is None


async def test_a_second_watch_of_a_report_returns_the_first(env):
    w = make_watch_env(env)
    async with w.queue.open():
        first, created = await w.service.start(CODE, "u1")
        again, created_again = await w.service.start(CODE, "u1")
        other, created_other = await w.service.start(CODE, "u2")
    assert (created, created_again, created_other) == (True, False, False)
    assert again.id == other.id == first.id and other.user_id == "u1"
    assert len(w.watch_rows.rows) == 1
    assert len([j for j in w.connector.jobs.values() if j["task_name"] == "khadbot.watch_report"]) == 1


async def test_a_stopped_watch_can_be_started_again(env):
    w = make_watch_env(env)
    async with w.queue.open():
        first, _ = await w.service.start(CODE, "u1")
        await w.service.stop(CODE, "u1")
        second, created = await w.service.start(CODE, "u1")
    assert created and second.id != first.id


# ---------------------------------------------------------------------------
# New fights
# ---------------------------------------------------------------------------


async def test_new_boss_fights_are_ingested_once_on_the_users_auth_live_after_the_first_poll(env):
    w = make_watch_env(env, fights=[fight(1), fight(2, start=100000)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        await w.service.poll(rec.id)  # nothing new: no second ingest
        w.wcl.fights.append(fight(3, start=200000))
        await w.service.poll(rec.id)
        await w.service.poll(rec.id)

    first, second = w.ingests()
    # Fights 1 and 2 were logged before the watch began: an ordinary ingest. Fight 3 came later: live.
    assert IngestReport.model_validate(first.spec) == IngestReport(
        code=CODE, fights=[1, 2], auth=UserAuth(user_id="u1"), live=False, replay_auras="skip"
    )
    assert IngestReport.model_validate(second.spec) == IngestReport(
        code=CODE, fights=[3], auth=UserAuth(user_id="u1"), live=True, replay_auras="skip"
    )
    assert (first.requested_by, first.auth_kind) == ("u1", "user")
    stored = watch_of(w, rec.id)
    assert set(stored.fights) == {1, 2, 3} and stored.ingests == 2 and stored.polls == 4
    assert stored.last_job_id == second.id
    assert set(w.wcl.tokens) == {FAKE_TOKEN}  # every poll used the user's token
    assert set(w.resolver.asked) == {"u1"}


async def test_trash_and_a_fight_still_running_are_ignored_until_they_finish(env):
    w = make_watch_env(env, fights=[fight(1), fight(5, encounter=0, start=70000)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        w.wcl.fights.append(fight(2, start=100000, end=100000))
        await w.service.poll(rec.id)
        assert fights_of(w) == [[1]]
        w.wcl.fights[-1] = fight(2, start=100000, end=160000)  # the pull ended
        await w.service.poll(rec.id)
    assert fights_of(w) == [[1], [2]]
    assert 5 not in watch_of(w, rec.id).fights


async def test_the_poll_leaves_the_fetched_metadata_for_the_ingest(env):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        w.wcl.fights.append(fight(9, start=500000))
        await w.service.poll(rec.id)
    cached = env.raw.report_meta(CODE)
    assert cached is not None and [f["id"] for f in cached["fights"]] == [1, 9]
    assert env.raw.fetched_with(CODE) == "user"
    assert cached[FETCHED_AT_KEY] == w.clock().isoformat()  # the report lookup can tell it is fresh


async def test_the_next_poll_is_queued_one_interval_later(env):
    w = make_watch_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    job = w.connector.jobs[stored.queue_job_id]
    assert job["status"] == "todo" and job["scheduled_at"] == w.clock() + timedelta(seconds=180)
    assert stored.next_poll_at == w.clock() + timedelta(seconds=180)
    assert job["queueing_lock"] == f"watch:{rec.id}"


async def test_a_running_whole_report_ingest_does_not_count_for_a_new_fight(env):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        mine = (await w.queue.enqueue(IngestReport(code=CODE), requested_by="u1")).job
        await w.queue.store.begin(mine.id)  # a whole-report ingest is running; it may predate fight 1
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).fights == {}  # not handed over: tried again next poll
        await w.queue.store.finish(mine.id, JobState.DONE)
        await w.service.poll(rec.id)
    assert set(watch_of(w, rec.id).fights) == {1}


async def test_an_ingest_that_cannot_be_queued_is_tried_again(env):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        real = w.service._enqueue

        async def broken(spec, user_id):
            raise RuntimeError("queue is down")

        w.service._enqueue = broken  # type: ignore[assignment]
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).fights == {} and watch_of(w, rec.id).failures == 1
        w.service._enqueue = real
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert set(stored.fights) == {1} and stored.failures == 0 and stored.error_message is None


# ---------------------------------------------------------------------------
# Stopping
# ---------------------------------------------------------------------------


async def test_the_watch_stops_after_a_quiet_period_and_a_new_fight_resets_it(env):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        w.clock.advance(minutes=44)
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).active
        w.wcl.fights.append(fight(2, start=100000))
        await w.service.poll(rec.id)  # a new fight at 44 minutes: the clock starts over
        w.clock.advance(minutes=44)
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).active
        w.clock.advance(minutes=1)
        polls_queued = len(watch_jobs(w))
        await w.service.poll(rec.id)

    stored = watch_of(w, rec.id)
    assert (stored.state, stored.stop_reason) == (WatchState.STOPPED, StopReason.QUIET)
    assert stored.next_poll_at is None and stored.stopped_at == w.clock()
    assert len(watch_jobs(w)) == polls_queued  # the stopping poll queued no next one


async def test_the_watch_stops_at_its_maximum_length_without_polling(env):
    w = make_watch_env(env, fights=[fight(1)], config=WatchConfig(quiet_period_s=10**6, max_length_s=3600))
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        requests = w.wcl.requests
        w.clock.advance(hours=1)
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert (stored.state, stored.stop_reason) == (WatchState.STOPPED, StopReason.MAX_LENGTH)
    assert w.wcl.requests == requests  # the expired watch spent nothing


async def test_the_user_stops_a_watch_and_its_queued_poll_is_dropped(env):
    w = make_watch_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        pending = watch_of(w, rec.id).queue_job_id
        stopped = await w.service.stop(CODE, "u1")
        assert stopped is not None and stopped.stop_reason is StopReason.USER
        assert w.connector.jobs[pending]["status"] == "cancelled"
        requests = w.wcl.requests
        await w.service.poll(rec.id)  # a poll that was already running when it was stopped
    assert w.wcl.requests == requests and watch_of(w, rec.id).state is WatchState.STOPPED


async def test_only_the_owner_stops_a_watch(env):
    w = make_watch_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        other = await w.service.stop(CODE, "u2")
    assert other is None and watch_of(w, rec.id).active


async def test_a_lost_sign_in_stops_the_watch(env):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        w.resolver.signed_out = True
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert stored.stop_reason is StopReason.SIGN_IN and w.wcl.requests == 0 and not w.ingests()


async def test_a_report_the_user_can_no_longer_see_stops_the_watch(env):
    w = make_watch_env(env)
    w.wcl.missing = True
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    assert watch_of(w, rec.id).stop_reason is StopReason.REPORT_UNAVAILABLE


@pytest.mark.parametrize(
    "error",
    [
        WarcraftLogsPrivateReportError("You do not have permission to view this report."),
        WarcraftLogsReportNotFoundError("This report does not exist."),
    ],
    ids=["made-private", "gone"],
)
async def test_a_report_made_private_or_gone_stops_the_watch_at_once(env, error):
    w = make_watch_env(env, fights=[fight(1)])
    w.wcl.error = error
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert stored.stop_reason is StopReason.REPORT_UNAVAILABLE and stored.failures == 0 and not w.ingests()


# ---------------------------------------------------------------------------
# A report WCL no longer has
# ---------------------------------------------------------------------------


def gone_env(env, error):
    prune = MemoryPruneStore(MemoryJobBackend(), MemoryAuthStore())
    prune.pulls[(CODE, 1)] = datetime.now(UTC)  # the report has read-model rows
    w = make_watch_env(env, fights=[fight(1)], prune=prune)
    w.wcl.error = error
    return w, prune


async def test_a_watch_poll_told_the_report_does_not_exist_marks_it_gone(env):
    w, prune = gone_env(env, WarcraftLogsReportNotFoundError("This report does not exist."))
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    assert set(prune.gone) == {CODE}
    assert watch_of(w, rec.id).stop_reason is StopReason.REPORT_UNAVAILABLE


async def test_a_report_made_private_is_not_marked_gone(env):
    w, prune = gone_env(env, WarcraftLogsPrivateReportError("You do not have permission to view this report."))
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    assert prune.gone == {}


@pytest.mark.parametrize(
    ("error", "code", "gone"),
    [
        (WarcraftLogsReportNotFoundError("This report does not exist."), ErrorCode.REPORT_NOT_FOUND, {CODE}),
        (
            WarcraftLogsPrivateReportError("You do not have permission to view this report."),
            ErrorCode.PRIVATE_REPORT,
            set(),
        ),
    ],
    ids=["gone", "made-private"],
)
async def test_an_ingest_told_the_report_does_not_exist_fails_and_marks_it_gone(env, error, code, gone):
    w, prune = gone_env(env, error)
    async with w.queue.open():
        queued = await w.queue.enqueue(IngestReport(code=CODE, refresh_meta=True))
        await w.queue.run_worker(queues=["ingest"], wait=False, listen_notify=False, install_signal_handlers=False)
    job = w.jobs.rows[queued.job.id]
    assert (job.state, job.error_code) == (JobState.FAILED, code)
    assert set(prune.gone) == gone


async def test_repeated_failed_polls_stop_the_watch_and_a_good_one_resets_the_count(env):
    w = make_watch_env(env, config=WatchConfig(max_failures=3))
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        w.wcl.error = api_error()
        await w.service.poll(rec.id)
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).failures == 2 and watch_of(w, rec.id).active
        w.wcl.error = None
        await w.service.poll(rec.id)
        assert watch_of(w, rec.id).failures == 0
        w.wcl.error = api_error()
        for _ in range(3):
            await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert stored.stop_reason is StopReason.ERRORS and stored.error_message


# ---------------------------------------------------------------------------
# The WCL budget
# ---------------------------------------------------------------------------


def manager(**cfg):
    reader = FakeReader(limit=1000, spent=0, reset_in_s=1800)
    return BudgetManager(MemoryBudgetBackend(), budget_config(**cfg), reader=reader), reader


async def test_a_poll_asks_the_budget_as_a_live_request_and_settles_at_its_estimate(env):
    budget, _ = manager()
    w = make_watch_env(env, budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    state = await budget.state()
    (reservation,) = state.reservations
    assert reservation.ask.live and reservation.ask.user_token and reservation.ask.user_id == "u1"
    assert reservation.ask.points == 2.0 and reservation.settled and reservation.actual == 2.0
    assert state.bucket.spent == 2.0 and state.waiting == ()
    assert watch_of(w, rec.id).points_spent == 2.0


async def test_a_poll_uses_the_headroom_ordinary_jobs_leave(env):
    budget, reader = manager()
    reader.reading = reader.reading.__class__(1000, 850, 1800)  # inside the 20% headroom
    await budget.sync()
    w = make_watch_env(env, budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    assert w.wcl.requests == 1 and watch_of(w, rec.id).polls == 1


async def test_a_poll_the_budget_has_no_points_for_is_skipped_not_queued(env):
    budget, reader = manager()
    reader.reading = reader.reading.__class__(1000, 1000, 1800)  # nothing left, headroom included
    await budget.sync()
    w = make_watch_env(env, fights=[fight(1)], budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
    stored = watch_of(w, rec.id)
    assert w.wcl.requests == 0 and not w.ingests()
    assert (stored.polls, stored.polls_skipped) == (0, 1) and stored.active
    assert (await budget.state()).waiting == ()  # it did not wait in line
    assert stored.next_poll_at == w.clock() + timedelta(seconds=180)


async def test_the_ingest_of_a_fight_logged_after_the_first_poll_asks_the_budget_as_live(env):
    budget, reader = manager()
    reader.reading = reader.reading.__class__(1000, 850, 1800)
    await budget.sync()
    w = make_watch_env(env, fights=[], budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)  # the raid hasn't pulled a boss yet
        w.wcl.fights.append(fight(1))
        await w.service.poll(rec.id)
        (ingest,) = w.ingests()
        await w.queue.run_worker(
            queues=["ingest", "process"], wait=False, listen_notify=False, install_signal_handlers=False
        )
    assert w.jobs.rows[ingest.id].state is not JobState.WAITING_BUDGET  # an ordinary ingest would wait here
    asks = [r.ask for r in (await budget.state()).reservations if r.ask.job_id == ingest.id]
    assert asks and asks[0].live


async def test_the_fights_logged_before_the_watch_began_wait_for_points_like_an_ordinary_ingest(env):
    budget, reader = manager()
    reader.reading = reader.reading.__class__(1000, 850, 1800)  # only the headroom is left
    await budget.sync()
    w = make_watch_env(env, fights=[fight(1), fight(2, start=100000)], budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        (ingest,) = w.ingests()
        await w.queue.run_worker(
            queues=["ingest", "process"], wait=False, listen_notify=False, install_signal_handlers=False
        )
    assert not IngestReport.model_validate(ingest.spec).live
    assert w.jobs.rows[ingest.id].state is JobState.WAITING_BUDGET  # the headroom is for the raid being logged
    assert set(watch_of(w, rec.id).fights) == {1, 2}  # handed over: later polls won't queue them again


# ---------------------------------------------------------------------------
# Through a worker
# ---------------------------------------------------------------------------


async def test_a_worker_polls_and_ingests_the_new_pulls(env):
    w = make_watch_env(env, fights=[fight(1, start=100000, end=160000), fight(2, start=300000, end=380000)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        for _ in range(6):
            await w.queue.run_worker(
                queues=["watch", "ingest", "process"], wait=False, listen_notify=False, install_signal_handlers=False
            )
    (ingest,) = w.ingests()
    assert ingest.state is JobState.DONE
    # The watch's ingest only fetches, like a manual one: its process jobs normalized the pulls.
    process = {r.pull_key: r.state for r in w.jobs.rows.values() if r.kind is JobKind.PROCESS}
    assert process == {f"{CODE}:1": JobState.DONE, f"{CODE}:2": JobState.DONE}
    assert all(r.parent_id == ingest.id for r in w.jobs.rows.values() if r.kind is JobKind.PROCESS)
    assert {p.fight_id for p in env.events.pulls(CODE)} == {1, 2}
    stored = watch_of(w, rec.id)
    assert stored.active and stored.polls == 1
    waiting = w.connector.jobs[stored.queue_job_id]
    assert waiting["status"] == "todo" and waiting["scheduled_at"] > w.clock()  # the next poll is not due


# ---------------------------------------------------------------------------
# Request ID
# ---------------------------------------------------------------------------


class _Lines(logging.Handler):
    """Keeps each watch line's message with the log context it was written in."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[tuple[str, dict[str, str]]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append((record.getMessage(), current_log_context()))


@pytest.fixture
def watch_lines() -> Iterator[_Lines]:
    handler = _Lines()
    log = logging.getLogger("khadbot.jobs.watch")
    saved = log.level
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    yield handler
    log.removeHandler(handler)
    log.setLevel(saved)


async def test_a_poll_gives_the_ingest_it_queues_its_own_request_id(env, watch_lines):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        w.wcl.fights.append(fight(2, start=100000))
        await w.service.poll(rec.id)
    first, second = w.ingests()
    assert re.fullmatch(r"[0-9a-f]{16}", first.request_id or "")
    assert first.request_id != second.request_id  # one ID per poll
    handed = [ctx.get("request_id") for msg, ctx in watch_lines.lines if "handed to ingest" in msg]
    assert handed == [first.request_id, second.request_id]  # the poll's lines carry its ID


async def test_a_polls_request_id_ends_with_the_poll(env, watch_lines):
    w = make_watch_env(env, fights=[fight(1)])
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        assert "request_id" not in current_log_context()
        later = await w.queue.enqueue(IngestReport(code="OTHER01", offline=True))
        await w.service.stop(CODE, "u1")
    (polled,) = [j for j in w.ingests() if j.report_code == CODE and j not in aura_jobs(w)]
    assert polled.request_id is not None and later.job.request_id is None
    stopped = [ctx for msg, ctx in watch_lines.lines if "stopped" in msg]
    assert stopped and all(ctx.get("request_id") != polled.request_id for ctx in stopped)


async def test_a_watch_ingests_process_jobs_keep_the_polls_request_id(env):
    w = make_watch_env(env, fights=[fight(1, start=100000, end=160000), fight(2, start=300000, end=380000)])
    async with w.queue.open():
        await w.service.start(CODE, "u1")
        for _ in range(6):
            await w.queue.run_worker(
                queues=["watch", "ingest", "process"], wait=False, listen_notify=False, install_signal_handlers=False
            )
    (ingest,) = w.ingests()
    process = [r for r in w.jobs.rows.values() if r.kind is JobKind.PROCESS]
    assert ingest.request_id is not None and process
    assert {r.request_id for r in process} == {ingest.request_id}


# ---------------------------------------------------------------------------
# Policy and configuration
# ---------------------------------------------------------------------------


def test_finished_boss_fights_drops_trash_and_running_fights():
    meta = {**SYNTH_META, "fights": [fight(1), fight(2, encounter=0), fight(3, start=5, end=5)]}
    pulls, _ = parse_report_meta(CODE, meta)
    assert [p.fight_id for p in finished_boss_fights(pulls)] == [1]


def test_a_poll_reserves_two_points_by_default(monkeypatch):
    monkeypatch.delenv("KHADBOT_WATCH_POLL_POINTS", raising=False)
    assert WatchConfig().poll_points == 2  # the metadata query costs 2.01 points (docs/wcl/costs.md)


def test_the_watch_config_refuses_unusable_values():
    with pytest.raises(ValueError):
        WatchConfig(poll_points=0.5)
    with pytest.raises(ValueError):
        WatchConfig(poll_interval_s=0)
    with pytest.raises(ValueError):
        WatchConfig(max_failures=0)


# ---------------------------------------------------------------------------
# The replay auras of a watch's pulls
# ---------------------------------------------------------------------------

AURA_IDS = {"control_spell_ids": [900901], "movement_spell_ids": [900911]}


class AuraWcl(StubWcl):
    """``StubWcl`` that also answers the two replay aura requests (empty pages) and keeps their variables."""

    def __init__(self, fights) -> None:
        super().__init__(fights)
        self.event_calls: list[dict] = []

    async def query(self, gql, variables=None, *, user_token=None, attempt=1):
        if variables and "dataType" in variables:
            self.event_calls.append(variables)
            return {"reportData": {"report": {"events": {"data": [], "nextPageTimestamp": None}}}}
        return await super().query(gql, variables, user_token=user_token, attempt=attempt)


def aura_env(env, **kwargs):
    """A watch env whose job context filters the two replay aura requests, on two boss fights."""
    filters = {**env.context.filters(), **AURA_IDS}
    env.context.filters = lambda: filters
    w = make_watch_env(env, **kwargs)
    w.wcl = AuraWcl([fight(1, start=100000, end=160000), fight(2, start=300000, end=380000)])
    env.context.client = w.wcl
    return w


async def work(w):
    await w.queue.run_worker(
        queues=["ingest", "process"], wait=False, listen_notify=False, install_signal_handlers=False
    )


def aura_jobs(w):
    return [j for j in w.ingests() if IngestReport.model_validate(j.spec).replay_auras == "only"]


async def test_a_watch_asks_for_no_replay_auras_until_it_ends_then_once_for_all_its_pulls(env):
    w = aura_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        await work(w)
        assert w.wcl.event_calls == [] and env.events.replay_auras(f"{CODE}:1", "control") is None
        assert not aura_jobs(w)
        await w.service.stop(CODE, "u1")
        await w.service.stop(CODE, "u1")  # stopping a stopped watch queues nothing
        (job,) = aura_jobs(w)
        await work(w)

    assert IngestReport.model_validate(job.spec) == IngestReport(
        code=CODE, fights=[1, 2], auth=UserAuth(user_id="u1"), replay_auras="only"
    )
    assert (job.requested_by, job.auth_kind) == ("u1", "user")
    assert w.jobs.rows[job.id].state is JobState.DONE
    assert [c["fightIDs"] for c in w.wcl.event_calls] == [[1, 2], [1, 2]]
    assert not [r for r in w.jobs.rows.values() if r.parent_id == job.id]  # nothing to process
    for f in (1, 2):
        assert env.events.replay_auras(f"{CODE}:{f}", "movement") is not None
        assert not env.raw.is_replay_pending(CODE, f)


@pytest.mark.parametrize("reason", [StopReason.QUIET, StopReason.MAX_LENGTH, StopReason.ERRORS])
async def test_a_watch_that_ends_by_itself_queues_them(env, reason):
    w = aura_env(env, config=WatchConfig(quiet_period_s=600, max_length_s=3600, max_failures=1))
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        if reason is StopReason.ERRORS:
            w.wcl.error = api_error()
        else:
            w.clock.advance(minutes=10 if reason is StopReason.QUIET else 60)
        await w.service.poll(rec.id)
    assert watch_of(w, rec.id).stop_reason is reason
    assert [IngestReport.model_validate(j.spec).fights for j in aura_jobs(w)] == [[1, 2]]


@pytest.mark.parametrize("gone", ["sign-in", "report"])
async def test_a_watch_that_can_no_longer_read_the_report_queues_none(env, gone):
    w = aura_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        if gone == "sign-in":
            w.resolver.signed_out = True
        else:
            w.wcl.missing = True
        await w.service.poll(rec.id)
    assert not watch_of(w, rec.id).active and not aura_jobs(w)


async def test_a_watch_with_no_boss_fight_queues_none(env):
    w = make_watch_env(env)
    async with w.queue.open():
        await w.service.start(CODE, "u1")
        await w.service.stop(CODE, "u1")
    assert not w.ingests()


async def test_failing_to_queue_them_still_stops_the_watch(env):
    w = aura_env(env)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)

        async def broken(spec, user_id):
            raise RuntimeError("queue is down")

        w.service._enqueue = broken
        stopped = await w.service.stop(CODE, "u1")
    assert stopped is not None and stopped.stop_reason is StopReason.USER


async def test_their_job_reserves_far_less_than_an_ingest_of_the_same_pulls(env):
    budget, _ = manager()
    w = aura_env(env, budget=budget)
    async with w.queue.open():
        rec, _ = await w.service.start(CODE, "u1")
        await w.service.poll(rec.id)
        await work(w)
        await w.service.stop(CODE, "u1")
        (job,) = aura_jobs(w)
        await work(w)
    (reservation,) = [r for r in (await budget.state()).reservations if r.ask.job_id == job.id]
    assert reservation.ask.points == estimate_replay_points(2) + budget.config.points_per_job
    assert reservation.ask.points < estimate_points(2, budget.config)
    assert not reservation.ask.live and reservation.ask.user_token
