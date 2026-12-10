"""
tests/helpers/auth/store_contract.py

The behaviour every ``AuthStore`` must have, as one test class: users keyed by their WCL account, login states used
once, sessions and their sliding expiry, a user's WCL tokens, the per-user refresh lock, and cached report access.
tests/unit/auth/test_store.py runs it on ``MemoryAuthStore`` and tests/integration/hosted/test_auth_pg.py on
``PostgresAuthStore``. Each module defines ``store`` (an empty store) and ``duplicate_key`` (what an insert of an
existing key raises). Every value here is fake.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from khadbot.auth.store import AccessRecord, LoginState, SessionRecord, StoredTokens

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def login_state(state_hash: str = "s1", expires_at: datetime = NOW + timedelta(minutes=10)) -> LoginState:
    return LoginState(
        state_hash=state_hash,
        verifier_enc="fake-verifier",
        browser_hash="b1",
        next_path="/raids",
        expires_at=expires_at,
    )


def session(id_hash: str, user_id: str) -> SessionRecord:
    return SessionRecord(
        id_hash=id_hash, user_id=user_id, created_at=NOW, expires_at=NOW + timedelta(days=14), last_seen_at=NOW
    )


def tokens(user_id: str, access: str = "fake-access-enc", refresh: str | None = "fake-refresh-enc") -> StoredTokens:
    return StoredTokens(
        user_id=user_id,
        refresh_enc=refresh,
        access_enc=access,
        access_expires_at=NOW + timedelta(hours=1),
        updated_at=NOW,
    )


class AuthStoreContract:
    # Users ---------------------------------------------------------------

    def test_a_wcl_account_is_one_user_whose_name_follows_the_latest_sign_in(self, store):
        first = store.upsert_user(777, "Khadgar", NOW)
        again = store.upsert_user(777, "Archmage Khadgar", NOW + timedelta(days=1))
        other = store.upsert_user(778, "Jaina", NOW)
        assert again.id == first.id != other.id
        assert store.get_user(first.id) == again and again.name == "Archmage Khadgar" and again.wcl_user_id == 777
        assert store.get_user("nobody") is None

    def test_a_user_is_found_by_their_wcl_account(self, store):
        user = store.upsert_user(-42, "Test alice", NOW)
        store.upsert_user(778, "Jaina", NOW)
        assert store.get_user_by_wcl_id(-42) == user
        assert store.get_user_by_wcl_id(779) is None

    # Login states ----------------------------------------------------------

    def test_a_login_state_is_taken_once(self, store):
        store.put_login_state(login_state())
        assert store.take_login_state("s1", NOW) == login_state()
        assert store.take_login_state("s1", NOW) is None
        assert store.take_login_state("unknown", NOW) is None

    def test_an_expired_login_state_is_refused_and_still_used_up(self, store):
        store.put_login_state(login_state(expires_at=NOW))
        assert store.take_login_state("s1", NOW) is None  # expiry is exclusive
        store.put_login_state(login_state())  # the key is free again
        assert store.take_login_state("s1", NOW) is not None

    def test_deleting_expired_login_states_keeps_the_live_ones(self, store):
        store.put_login_state(login_state("old", NOW - timedelta(seconds=1)))
        store.put_login_state(login_state("edge", NOW))
        store.put_login_state(login_state("live", NOW + timedelta(seconds=1)))
        store.delete_expired_login_states(NOW)
        earlier = NOW - timedelta(minutes=1)  # would accept every state, so only deletion hides them
        assert [store.take_login_state(h, earlier) is not None for h in ("old", "edge", "live")] == [False, False, True]

    def test_a_login_state_is_stored_once(self, store, duplicate_key):
        store.put_login_state(login_state())
        with pytest.raises(duplicate_key):
            store.put_login_state(login_state())

    # Sessions --------------------------------------------------------------

    def test_a_session_round_trips_and_slides(self, store):
        user = store.upsert_user(777, "Khadgar", NOW)
        store.create_session(session("h1", user.id))
        assert store.get_session("h1") == session("h1", user.id)
        later = NOW + timedelta(hours=3)
        store.touch_session("h1", later, later + timedelta(days=14))
        moved = store.get_session("h1")
        assert moved is not None and (moved.last_seen_at, moved.expires_at, moved.created_at) == (
            later,
            later + timedelta(days=14),
            NOW,
        )

    def test_touching_or_deleting_an_unknown_session_changes_nothing(self, store):
        store.touch_session("nope", NOW, NOW)
        store.delete_session("nope")
        assert store.get_session("nope") is None

    def test_a_session_id_is_created_once(self, store, duplicate_key):
        user = store.upsert_user(777, "Khadgar", NOW)
        store.create_session(session("h1", user.id))
        with pytest.raises(duplicate_key):
            store.create_session(session("h1", user.id))

    def test_deleting_sessions(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        them = store.upsert_user(778, "Jaina", NOW).id
        for id_hash, user in (("a", me), ("b", me), ("c", them)):
            store.create_session(session(id_hash, user))
        store.delete_session("a")
        assert store.get_session("a") is None
        store.create_session(session("d", me))
        assert store.delete_user_sessions(me) == 2
        assert store.delete_user_sessions(me) == 0
        assert [store.get_session(h) is not None for h in ("b", "c", "d")] == [False, True, False]

    # WCL tokens ------------------------------------------------------------

    def test_tokens_are_kept_per_user_and_replaced_whole(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        them = store.upsert_user(778, "Jaina", NOW).id
        store.put_tokens(tokens(me))
        store.put_tokens(tokens(them, refresh=None))
        assert store.get_tokens(me) == tokens(me) and store.get_tokens(them).refresh_enc is None
        store.put_tokens(tokens(me, access="fake-access-2", refresh=None))
        assert store.get_tokens(me) == tokens(me, access="fake-access-2", refresh=None)
        assert store.token_user_ids() == sorted([me, them])
        store.delete_tokens(me)
        store.delete_tokens(me)  # gone already: no error
        assert store.get_tokens(me) is None and store.token_user_ids() == [them]

    async def test_the_refresh_lock_holds_one_refresh_per_user_at_a_time(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        them = store.upsert_user(778, "Jaina", NOW).id
        inside: list[str] = []
        overlap: list[bool] = []

        async def refresh(user_id: str, name: str) -> None:
            async with store.refresh_lock(user_id):
                overlap.append(any(n.startswith(f"{user_id}:") for n in inside))
                inside.append(f"{user_id}:{name}")
                await asyncio.sleep(0.05)
                inside.remove(f"{user_id}:{name}")

        await asyncio.wait_for(
            asyncio.gather(refresh(me, "1"), refresh(me, "2"), refresh(them, "1")),
            10,
        )
        assert overlap == [False, False, False]

    async def test_the_refresh_lock_is_released_when_the_block_raises(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        with pytest.raises(RuntimeError):
            async with store.refresh_lock(me):
                raise RuntimeError("refresh failed")
        async with asyncio.timeout(5), store.refresh_lock(me):
            pass

    # Report access ---------------------------------------------------------

    def test_a_users_access_answer_is_cached_and_replaced(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        assert store.get_access(me, "PRIV1") is None
        store.put_access(me, "PRIV1", AccessRecord(readable=True, via="user", checked_at=NOW))
        store.put_access(me, "NOPE1", AccessRecord(readable=False, via=None, checked_at=NOW))
        assert store.get_access(me, "PRIV1") == AccessRecord(readable=True, via="user", checked_at=NOW)
        later = NOW + timedelta(hours=1)
        store.put_access(me, "PRIV1", AccessRecord(readable=True, via="app", checked_at=later))
        assert store.get_access(me, "PRIV1") == AccessRecord(readable=True, via="app", checked_at=later)
        assert store.get_access(me, "NOPE1") == AccessRecord(readable=False, via=None, checked_at=NOW)

    def test_the_public_answer_is_shared_and_read_with_the_app_token(self, store):
        assert store.get_public_access("PUB1") is None
        store.put_public_access("PUB1", AccessRecord(readable=True, via="user", checked_at=NOW))
        store.put_public_access("PRIV1", AccessRecord(readable=False, via="app", checked_at=NOW))
        # The table keeps no ``via``: a readable public answer came from the app token, an unreadable one from none.
        assert store.get_public_access("PUB1") == AccessRecord(readable=True, via="app", checked_at=NOW)
        assert store.get_public_access("PRIV1") == AccessRecord(readable=False, via=None, checked_at=NOW)
        later = NOW + timedelta(hours=1)
        store.put_public_access("PUB1", AccessRecord(readable=False, via=None, checked_at=later))
        assert store.get_public_access("PUB1") == AccessRecord(readable=False, via=None, checked_at=later)

    def test_an_answer_keeps_its_stands_until_and_a_later_answer_replaces_it(self, store):
        me = store.upsert_user(777, "Khadgar", NOW).id
        until = NOW + timedelta(hours=24)
        mine = AccessRecord(readable=True, via="user", checked_at=NOW, stands_until=until)
        hidden = AccessRecord(readable=False, via=None, checked_at=NOW, stands_until=until)
        store.put_access(me, "PRIV1", mine)
        store.put_public_access("PRIV1", hidden)
        assert store.get_access(me, "PRIV1") == mine
        assert store.get_public_access("PRIV1") == hidden
        later = NOW + timedelta(days=2)
        store.put_public_access("PRIV1", AccessRecord(readable=True, via="app", checked_at=later))
        assert store.get_public_access("PRIV1") == AccessRecord(readable=True, via="app", checked_at=later)
