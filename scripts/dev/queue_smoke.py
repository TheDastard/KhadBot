"""
scripts/dev/queue_smoke.py

Smoke test for the stack's job queue. Run it inside the stack's image (``mise run stack:queue-smoke``), where it finds
Postgres through the same environment as the worker. Two checks, each waiting for the stack's worker:

- **A typed failure.** An offline ingest of a report that is in no cache must end ``failed`` with the code
  ``not_in_cache``: that proves enqueue, the queue tables, the running worker, the ``jobs`` row and typed failures
  with no WCL call.
- **A recorded report through the worker.** With WCL replay on (``KHADBOT_WCL_REPLAY`` in ``deploy/stack.env``), an
  ingest of a recorded pull must end ``done``, which an ingest reaches only once its process jobs have normalized the
  pull and written its records. The worker fetches it with the configured filters and encounter files, as it would
  from WCL, so this is the stack's worker running the whole pipeline. SYNTH01 can't stand in: it was recorded with
  its own filters. Skipped when replay is off, unless ``--require-replay`` (CI) makes that a failure.

    docker compose -f deploy/compose.yaml --profile smoke run --rm queue-smoke [--timeout 60] [--require-replay]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

MISSING_REPORT = "NOSUCH01"
EXPECTED_CODE = "not_in_cache"
# A recorded pull the configured filters replay (tests/fixtures/encounter/wcl/README.md): an Ula'tek wipe, 106 s.
RECORDED_REPORT = "QkVa6GHRK8yfrTbw"
RECORDED_FIGHT = 14


async def _wait(queue, job_id: str, timeout: float):
    """The job once it is no longer active, or a problem description when it is still active after ``timeout``."""
    deadline = time.monotonic() + timeout
    while True:
        job = await queue.store.get(job_id)
        if job is not None and not job.active:
            print(f"job ended {job.state.value} ({job.error_code}) after {job.attempts} attempt(s)")
            return job
        if time.monotonic() >= deadline:
            state = job.state.value if job else "missing"
            return f"the job is still {state} after {timeout:.0f}s: is the worker running?"
        await asyncio.sleep(1)


async def typed_failure(queue, timeout: float) -> str | None:
    """Queue an offline ingest of a report in no cache; it must fail with ``not_in_cache``."""
    from khadbot.jobs import IngestReport

    enqueued = await queue.enqueue(IngestReport(code=MISSING_REPORT, offline=True))
    print(f"queued job {enqueued.job.id} (created={enqueued.created})")
    again = await queue.enqueue(IngestReport(code=MISSING_REPORT, offline=True))
    if again.job.id != enqueued.job.id and again.created:
        return "a second request for the same report started another ingest"
    job = await _wait(queue, enqueued.job.id, timeout)
    if isinstance(job, str):
        return job
    if job.state.value != "failed" or job.error_code != EXPECTED_CODE:
        return f"expected a failed job with code {EXPECTED_CODE}, got {job.state.value} / {job.error_code}"
    return None


async def recorded_ingest(queue, timeout: float) -> str | None:
    """Ingest a recorded pull through the worker under WCL replay; it must end ``done`` with the pull processed."""
    from khadbot.jobs import IngestReport

    enqueued = await queue.enqueue(IngestReport(code=RECORDED_REPORT, fights=[RECORDED_FIGHT]))
    print(f"queued ingest of {RECORDED_REPORT} fight {RECORDED_FIGHT}: job {enqueued.job.id}")
    job = await _wait(queue, enqueued.job.id, timeout)
    if isinstance(job, str):
        return job
    if job.state.value != "done":
        return f"the recorded ingest ended {job.state.value} / {job.error_code}: {job.error_message}"
    pull = job.progress.pulls.get(f"{RECORDED_REPORT}:{RECORDED_FIGHT}")
    if pull is None or pull.state != "done":
        return f"the recorded pull was not processed: {job.progress.pulls}"
    return None


async def smoke(timeout: float, ingest_timeout: float, require_replay: bool) -> str | None:
    """Run the checks. Returns a problem description, or None when the queue behaved."""
    from khadbot import wiring
    from khadbot.jobs.queue import build_queue

    queue = build_queue()
    async with queue.open():
        if problem := await typed_failure(queue, timeout):
            return problem
        if wiring.wcl_replay() is None:
            if require_replay:
                return "WCL replay is off (KHADBOT_WCL_REPLAY), so the recorded ingest can't run"
            print("recorded ingest: skipped (WCL replay is off)")
            return None
        return await recorded_ingest(queue, ingest_timeout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--timeout", type=float, default=60, help="Seconds to wait for the worker (default: 60)")
    parser.add_argument(
        "--ingest-timeout", type=float, default=180, help="Seconds to wait for the recorded ingest (default: 180)"
    )
    parser.add_argument(
        "--require-replay", action="store_true", help="Fail, rather than skip the recorded ingest, when replay is off"
    )
    args = parser.parse_args()
    from khadbot.db import close_pool

    try:
        problem = asyncio.run(
            smoke(args.timeout, args.ingest_timeout, args.require_replay), loop_factory=asyncio.SelectorEventLoop
        )
    finally:
        close_pool()  # the jobs table's pool; open, its threads would fail at interpreter shutdown
    if problem:
        sys.exit(problem)
    print("queue: ok")


if __name__ == "__main__":
    main()
