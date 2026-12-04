"""
tests/unit/jobs/test_worker_stop.py

How the worker process ends (``jobs/queue.py`` ``run_until_signalled``): SIGINT or SIGTERM stops it gracefully and it
returns; stopping on its own, as procrastinate's worker does when its listener or heartbeat reaches a Postgres that is
down, raises ``WorkerStoppedError`` so ``main.py worker`` exits non-zero and the stack restarts it.
"""

from __future__ import annotations

import asyncio
import logging
import signal

import pytest
from helpers.jobs.memory_backends import MemoryJobBackend, memory_watch_store
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig
from khadbot.jobs.queue import JobQueue, WorkerStoppedError, run_until_signalled
from khadbot.jobs.run import JobContext
from khadbot.jobs.status import JobStore


async def test_a_worker_that_stops_on_its_own_raises(caplog):
    async def run() -> None:
        return None

    with pytest.raises(WorkerStoppedError):
        await run_until_signalled(run)
    assert any("stopped without being asked" in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)


async def test_a_signal_stops_the_worker_gracefully_and_returns():
    started = asyncio.Event()
    cleaned_up = False

    async def run() -> None:
        nonlocal cleaned_up
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(0)  # procrastinate waits for running jobs here
            cleaned_up = True
            raise

    async def send() -> None:
        await started.wait()
        signal.raise_signal(signal.SIGTERM)

    sender = asyncio.ensure_future(send())
    await asyncio.wait_for(run_until_signalled(run), timeout=10)
    await sender
    assert cleaned_up


async def test_the_previous_handlers_are_back_afterwards():
    before = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    with pytest.raises(WorkerStoppedError):
        await run_until_signalled(lambda: asyncio.sleep(0))
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


async def test_an_error_from_the_worker_propagates():
    async def run() -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await run_until_signalled(run)


async def test_a_procrastinate_worker_whose_listener_cannot_reconnect_raises(monkeypatch):
    queue = JobQueue(
        JobStore(MemoryJobBackend()),
        InMemoryConnector(),
        watches=memory_watch_store(),
        config=QueueConfig(),
        context_factory=JobContext,
    )

    async def lost(**_kwargs) -> None:
        raise OSError("connection refused")  # its reconnect, while Postgres is still restarting

    monkeypatch.setattr(queue.app.job_manager, "listen_for_jobs", lost)
    async with queue.open():
        # procrastinate stops the worker and returns, raising nothing: on its own, the process would exit 0.
        assert await asyncio.wait_for(queue.run_worker(wait=True, install_signal_handlers=False), timeout=30) is None
        with pytest.raises(WorkerStoppedError):
            await asyncio.wait_for(
                run_until_signalled(lambda: queue.run_worker(wait=True, install_signal_handlers=False)), timeout=30
            )
