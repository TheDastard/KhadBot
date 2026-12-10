"""
jobs/health.py

Worker liveness, in two places. A worker has no HTTP server, so it proves it is alive with a file: ``heartbeat``
touches ``KHADBOT_WORKER_HEALTH_FILE`` every few seconds from the worker's event loop, and ``main.py worker --check``
(the container health check) exits 0 only if the file was touched recently. If the loop is blocked or the process is
gone the file goes stale, so a hung worker fails the check as well as a dead one. The API's ``/v1/health`` covers the
API.

The file is local to its machine, so on the same cadence the heartbeat also upserts the worker's row in the
``worker_heartbeats`` table (migration 0011) through a ``WorkerStore``, ``db.PostgresWorkerStore`` in hosted mode.
``main.py worker --list`` prints every row (``list_workers``), from any machine; a worker deletes its row when it stops, and the row
prune (``jobs/prune.py``) deletes rows a dead worker left behind.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import time
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from khadbot.config import LoggingConfig

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# The local file
# ---------------------------------------------------------------------------


def beat(path: Path | str) -> None:
    """Touch the liveness file, creating it on the first call."""
    target = Path(path)
    target.touch()
    os.utime(target, None)


def is_alive(path: Path | str, max_age_s: float, *, now: float | None = None) -> bool:
    """Whether the file exists and was touched within ``max_age_s`` seconds."""
    try:
        age = (time.time() if now is None else now) - Path(path).stat().st_mtime
    except OSError:
        return False
    return age <= max_age_s


def check_alive(config: LoggingConfig | None = None) -> bool:
    """The worker health check: is the configured liveness file fresh?"""
    cfg = config or LoggingConfig()
    return is_alive(cfg.worker_health_file, cfg.worker_stale_s)


# ---------------------------------------------------------------------------
# The heartbeat row
# ---------------------------------------------------------------------------


class WorkerRecord(BaseModel):
    """One row of ``worker_heartbeats``: a worker process, the queues it serves and when it was last seen."""

    model_config = ConfigDict(frozen=True)

    id: str  # hostname:pid
    hostname: str
    pid: int
    version: str | None = None  # KHADBOT_VERSION
    queues: tuple[str, ...]
    started_at: datetime
    last_seen_at: datetime

    def alive(self, now: datetime, stale_s: float) -> bool:
        """Whether the worker was seen within ``stale_s`` seconds of ``now``."""
        return (now - self.last_seen_at).total_seconds() <= stale_s


class WorkerStore(Protocol):
    """The ``worker_heartbeats`` table; ``db.PostgresWorkerStore`` in hosted mode."""

    def upsert(self, record: WorkerRecord) -> None:
        """Write the worker's row, replacing the row with its ID (a restarted process with the same host and pid)."""
        ...

    def remove(self, worker_id: str) -> None:
        """Delete the worker's row; nothing happens when there is none."""
        ...

    def list_rows(self) -> list[dict[str, Any]]:
        """Every row as a dict of ``WorkerRecord`` fields, most recently seen first (``list_workers`` validates them)."""
        ...


def list_workers(store: WorkerStore) -> list[WorkerRecord]:
    """Every worker's row, most recently seen first."""
    return [WorkerRecord.model_validate(row) for row in store.list_rows()]


def this_worker(queues: Sequence[str], version: str = "", *, now: datetime | None = None) -> WorkerRecord:
    """The row for this process, started now."""
    host = socket.gethostname()
    pid = os.getpid()
    started = now or datetime.now(UTC)
    return WorkerRecord(
        id=f"{host}:{pid}",
        hostname=host,
        pid=pid,
        version=version or None,
        queues=tuple(queues),
        started_at=started,
        last_seen_at=started,
    )


def format_workers(rows: Sequence[WorkerRecord], now: datetime, stale_s: float) -> str:
    """The ``worker --list`` table: one line per row, alive when seen within ``stale_s`` seconds."""
    if not rows:
        return "No worker has a heartbeat row."
    alive = sum(r.alive(now, stale_s) for r in rows)
    header = ("ID", "VERSION", "QUEUES", "STARTED (UTC)", "LAST SEEN", "STATE")
    lines = [
        (
            r.id,
            r.version or "-",
            ",".join(r.queues),
            r.started_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M"),
            f"{max(0, round((now - r.last_seen_at).total_seconds()))} s ago",
            "alive" if r.alive(now, stale_s) else "stale",
        )
        for r in rows
    ]
    widths = [max(len(row[i]) for row in (header, *lines)) for i in range(len(header))]
    table = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip() for row in (header, *lines)]
    summary = f"{alive} of {len(rows)} workers alive (seen within {stale_s:g} s)."
    return "\n".join([summary, "", *table])


# ---------------------------------------------------------------------------
# Heartbeat
# ---------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def heartbeat(
    config: LoggingConfig | None = None,
    *,
    workers: WorkerStore | None = None,
    queues: Sequence[str] = (),
) -> AsyncIterator[None]:
    """
    Keep the liveness file fresh while the block runs, and remove it when the worker stops. With ``workers``, also
    upsert this process's heartbeat row (serving ``queues``) on the same cadence and delete it on the way out. The row
    is written from its own task, so a slow database never delays the file.
    """
    cfg = config or LoggingConfig()

    async def file_loop() -> None:
        while True:
            try:
                beat(cfg.worker_health_file)
            except OSError:
                logger.warning("Could not write the worker health file", exc_info=True)
            await asyncio.sleep(cfg.worker_heartbeat_s)

    record = this_worker(queues, cfg.version) if workers is not None else None

    async def row_loop(store: WorkerStore, row: WorkerRecord) -> None:
        while True:
            try:
                await asyncio.to_thread(store.upsert, row.model_copy(update={"last_seen_at": datetime.now(UTC)}))
            except Exception:  # the file stays the health check; a missed row only shows as stale
                logger.warning("Could not write the worker heartbeat row", exc_info=True)
            await asyncio.sleep(cfg.worker_heartbeat_s)

    tasks = [asyncio.create_task(file_loop())]
    if workers is not None and record is not None:
        tasks.append(asyncio.create_task(row_loop(workers, record)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        with contextlib.suppress(OSError):
            Path(cfg.worker_health_file).unlink()
        if workers is not None and record is not None:
            try:
                await asyncio.to_thread(workers.remove, record.id)
            except Exception:  # left behind, it goes stale and the row prune deletes it
                logger.warning("Could not delete the worker heartbeat row", exc_info=True)


__all__ = [
    "WorkerRecord",
    "WorkerStore",
    "beat",
    "check_alive",
    "format_workers",
    "heartbeat",
    "is_alive",
    "list_workers",
    "this_worker",
]
