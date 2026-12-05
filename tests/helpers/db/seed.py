"""
tests/helpers/db/seed.py

The rows a store contract needs before it can write: users, reports with their WCL guild, and jobs. Postgres enforces
the foreign keys and reads a report's guild from ``reports``, so ``PostgresSeed`` inserts them; the in-memory
stand-ins check no references, so ``MemorySeed`` only hands a report's guild to the stand-in that looks it up.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol


class Seed(Protocol):
    def users(self, *user_ids: str) -> None: ...

    def report(self, code: str, guild_id: int | None) -> None: ...

    def jobs(self, *job_ids: str) -> None: ...


class MemorySeed:
    """``on_report(code, guild_id)`` receives each report, for a stand-in's ``guilds`` map; nothing else is kept."""

    def __init__(self, on_report: Callable[[str, int | None], None] | None = None) -> None:
        self._on_report = on_report

    def users(self, *user_ids: str) -> None:
        pass

    def report(self, code: str, guild_id: int | None) -> None:
        if self._on_report is not None:
            self._on_report(code, guild_id)

    def jobs(self, *job_ids: str) -> None:
        pass


class PostgresSeed:
    """Inserts the rows over ``pool`` (a migrated schema)."""

    def __init__(self, pool: Any) -> None:
        self._pool = pool
        self._next_wcl_id = 1

    def users(self, *user_ids: str) -> None:
        with self._pool.connection() as conn:
            for uid in user_ids:
                conn.execute(
                    "INSERT INTO users (id, wcl_user_id, name, created_at, last_login_at)"
                    " VALUES (%s, %s, %s, now(), now())",
                    (uid, self._next_wcl_id, uid),
                )
                self._next_wcl_id += 1

    def report(self, code: str, guild_id: int | None) -> None:
        with self._pool.connection() as conn:
            conn.execute("INSERT INTO reports (code, guild_id) VALUES (%s, %s)", (code, guild_id))

    def jobs(self, *job_ids: str) -> None:
        with self._pool.connection() as conn:
            for job_id in job_ids:
                conn.execute(
                    "INSERT INTO jobs (id, kind, report_code, auth_kind, spec, created_at, updated_at) "
                    "VALUES (%s, 'ingest', 'SEED', 'app', '{}', now(), now())",
                    (job_id,),
                )
