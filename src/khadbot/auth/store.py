"""
auth/store.py

What sign-in persists, as records and an ``AuthStore`` protocol. The Postgres store (``auth.pg``) implements it over
the ``0003_auth.sql`` tables.

Nothing secret is stored in the clear: sessions and login states are keyed by the SHA-256 of their random value,
and tokens and PKCE verifiers are stored Fernet-encrypted (``auth.tokens.TokenCipher``). Store methods are
synchronous; the services call them in a worker thread.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

AccessVia = Literal["user", "app"]


@dataclass(frozen=True)
class User:
    """A KhadBot user: one per Warcraft Logs account."""

    id: str
    wcl_user_id: int
    name: str


@dataclass(frozen=True)
class SessionRecord:
    """A signed-in browser. ``id_hash`` is the SHA-256 of the cookie value; the value itself is never stored."""

    id_hash: str
    user_id: str
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime


@dataclass(frozen=True)
class LoginState:
    """
    A sign-in in progress, between ``/v1/auth/login`` and the callback.

    Attributes:
        state_hash: SHA-256 of the OAuth ``state``.
        verifier_enc: The PKCE verifier, encrypted.
        browser_hash: SHA-256 of the nonce in the browser's login cookie, which binds the callback to that browser.
        next_path: Where to send the browser after signing in (a path on the web app).
        expires_at: After this the state is refused.
    """

    state_hash: str
    verifier_enc: str
    browser_hash: str
    next_path: str
    expires_at: datetime


@dataclass(frozen=True)
class StoredTokens:
    """A user's WCL tokens, both encrypted. ``access_expires_at`` is None when WCL gave no lifetime."""

    user_id: str
    refresh_enc: str | None = field(repr=False)
    access_enc: str = field(repr=False)
    access_expires_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True)
class AccessRecord:
    """
    A cached answer to "can this subject read this report", with the time WCL was asked. ``stands_until``, when set,
    is when the answer expires instead of after the access checker's recheck age; only test sessions set it.
    """

    readable: bool
    via: AccessVia | None
    checked_at: datetime
    stands_until: datetime | None = None


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


class AuthStore(Protocol):
    """Persistence for users, sessions, login states, WCL tokens and report access."""

    # Users
    def upsert_user(self, wcl_user_id: int, name: str, now: datetime) -> User:
        """The user for ``wcl_user_id``, created on first sign-in; its name is updated to ``name``."""
        ...

    def get_user(self, user_id: str) -> User | None: ...

    def get_user_by_wcl_id(self, wcl_user_id: int) -> User | None: ...

    # Login states
    def put_login_state(self, state: LoginState) -> None: ...

    def take_login_state(self, state_hash: str, now: datetime) -> LoginState | None:
        """Remove and return the state, so it can be used once; None when missing or expired."""
        ...

    def delete_expired_login_states(self, now: datetime) -> None: ...

    # Sessions
    def create_session(self, session: SessionRecord) -> None: ...

    def get_session(self, id_hash: str) -> SessionRecord | None: ...

    def touch_session(self, id_hash: str, last_seen_at: datetime, expires_at: datetime) -> None: ...

    def delete_session(self, id_hash: str) -> None: ...

    def delete_user_sessions(self, user_id: str) -> int:
        """End every session of ``user_id``; returns how many there were."""
        ...

    # WCL tokens
    def put_tokens(self, tokens: StoredTokens) -> None: ...

    def get_tokens(self, user_id: str) -> StoredTokens | None: ...

    def delete_tokens(self, user_id: str) -> None: ...

    def token_user_ids(self) -> list[str]: ...

    def refresh_lock(self, user_id: str) -> AbstractAsyncContextManager[None]:
        """Held while a user's tokens are refreshed, so two workers (or two tasks) never refresh at once."""
        ...

    # Report access
    def get_access(self, user_id: str, report_code: str) -> AccessRecord | None: ...

    def put_access(self, user_id: str, report_code: str, record: AccessRecord) -> None: ...

    def get_public_access(self, report_code: str) -> AccessRecord | None: ...

    def put_public_access(self, report_code: str, record: AccessRecord) -> None: ...


__all__ = [
    "AccessRecord",
    "AccessVia",
    "AuthStore",
    "LoginState",
    "SessionRecord",
    "StoredTokens",
    "User",
]
