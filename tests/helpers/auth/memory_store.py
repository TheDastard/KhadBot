"""
tests/helpers/auth/memory_store.py

``MemoryAuthStore``: an ``AuthStore`` in process memory, for unit tests only. ``PostgresAuthStore`` (``auth.pg``) is
the store that runs; the contract in tests/helpers/auth/store_contract.py holds both to the same behaviour.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime

from helpers.memory_tables import DuplicateKeyError
from khadbot.auth.store import AccessRecord, LoginState, SessionRecord, StoredTokens, User


class MemoryAuthStore:
    """An ``AuthStore`` in process memory, for unit tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.users: dict[str, User] = {}
        self.login_states: dict[str, LoginState] = {}
        self.sessions: dict[str, SessionRecord] = {}
        self.tokens: dict[str, StoredTokens] = {}
        self.access: dict[tuple[str, str], AccessRecord] = {}
        self.public_access: dict[str, AccessRecord] = {}
        self._refresh_locks: dict[str, asyncio.Lock] = {}

    def upsert_user(self, wcl_user_id: int, name: str, now: datetime) -> User:
        with self._lock:
            for user in self.users.values():
                if user.wcl_user_id == wcl_user_id:
                    updated = replace(user, name=name)
                    self.users[user.id] = updated
                    return updated
            user = User(id=uuid.uuid4().hex, wcl_user_id=wcl_user_id, name=name)
            self.users[user.id] = user
            return user

    def get_user(self, user_id: str) -> User | None:
        return self.users.get(user_id)

    def get_user_by_wcl_id(self, wcl_user_id: int) -> User | None:
        return next((user for user in self.users.values() if user.wcl_user_id == wcl_user_id), None)

    def put_login_state(self, state: LoginState) -> None:
        with self._lock:
            if state.state_hash in self.login_states:
                raise DuplicateKeyError(state.state_hash)
            self.login_states[state.state_hash] = state

    def take_login_state(self, state_hash: str, now: datetime) -> LoginState | None:
        with self._lock:
            state = self.login_states.pop(state_hash, None)
        return state if state is not None and state.expires_at > now else None

    def delete_expired_login_states(self, now: datetime) -> None:
        with self._lock:
            for key in [k for k, s in self.login_states.items() if s.expires_at <= now]:
                del self.login_states[key]

    def create_session(self, session: SessionRecord) -> None:
        with self._lock:
            if session.id_hash in self.sessions:
                raise DuplicateKeyError(session.id_hash)
            self.sessions[session.id_hash] = session

    def get_session(self, id_hash: str) -> SessionRecord | None:
        return self.sessions.get(id_hash)

    def touch_session(self, id_hash: str, last_seen_at: datetime, expires_at: datetime) -> None:
        with self._lock:
            if (session := self.sessions.get(id_hash)) is not None:
                self.sessions[id_hash] = replace(session, last_seen_at=last_seen_at, expires_at=expires_at)

    def delete_session(self, id_hash: str) -> None:
        with self._lock:
            self.sessions.pop(id_hash, None)

    def delete_user_sessions(self, user_id: str) -> int:
        with self._lock:
            mine = [h for h, s in self.sessions.items() if s.user_id == user_id]
            for id_hash in mine:
                del self.sessions[id_hash]
            return len(mine)

    def put_tokens(self, tokens: StoredTokens) -> None:
        with self._lock:
            self.tokens[tokens.user_id] = tokens

    def get_tokens(self, user_id: str) -> StoredTokens | None:
        return self.tokens.get(user_id)

    def delete_tokens(self, user_id: str) -> None:
        with self._lock:
            self.tokens.pop(user_id, None)

    def token_user_ids(self) -> list[str]:
        return sorted(self.tokens)

    @asynccontextmanager
    async def refresh_lock(self, user_id: str) -> AsyncIterator[None]:
        with self._lock:
            lock = self._refresh_locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            yield

    def get_access(self, user_id: str, report_code: str) -> AccessRecord | None:
        return self.access.get((user_id, report_code))

    def put_access(self, user_id: str, report_code: str, record: AccessRecord) -> None:
        with self._lock:
            self.access[(user_id, report_code)] = record

    def get_public_access(self, report_code: str) -> AccessRecord | None:
        record = self.public_access.get(report_code)
        if record is None:
            return None
        # The public table keeps no ``via``: a readable report was read with the app token.
        return replace(record, via="app" if record.readable else None)

    def put_public_access(self, report_code: str, record: AccessRecord) -> None:
        with self._lock:
            self.public_access[report_code] = record
