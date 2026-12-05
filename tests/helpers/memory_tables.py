"""
tests/helpers/memory_tables.py

What the in-memory store stand-ins (tests/helpers/jobs/memory_backends.py, tests/helpers/auth/memory_store.py) share
with Postgres beyond their queries: an insert of a key the table already holds fails.
"""

from __future__ import annotations


class DuplicateKeyError(KeyError):
    """An insert of a key the table already holds: what Postgres raises as ``psycopg.errors.UniqueViolation``."""
