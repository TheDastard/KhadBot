"""
api/health_series.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/health``: one of three reads of the players' health
(``encounter.analysis.health``). The raid per second without parameters, every player's lowest with a window, one
player's readings with a window and an actor. It reads the pull's records and never calls WCL.

The ETag hashes the pull's event rows, the pull and ``HEALTH_VERSION``, so a 304 costs no records.
"""

from __future__ import annotations

import hashlib

import polars as pl
from fastapi import Request, Response

from khadbot.api.cache_headers import revalidated_response
from khadbot.api.schemas import HealthLows, HealthReadings, PlayerHealthLow, RaidHealth
from khadbot.api.views import ApiContext, ApiError, check_window, find_actor
from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.health import (
    HEALTH_VERSION,
    health_readings,
    raid_seconds,
    second_lows,
    window_lows,
)
from khadbot.encounter.digest import PullRecords
from khadbot.encounter.models import make_ref

# ---------------------------------------------------------------------------
# The three reads
# ---------------------------------------------------------------------------


def raid_health(r: PullRecords) -> RaidHealth:
    players = r.pull.friendly_player_ids
    lows = second_lows(health_readings(r.annotated), players, r.pull.duration_ms)
    seconds = raid_seconds(lows, Lives.of(r.annotated))
    return RaidHealth(
        kind="raid",
        pull_key=r.pull.pull_key,
        players=len(players),
        avg_pct=[s.avg_pct for s in seconds],
        alive=[s.alive for s in seconds],
    )


def _names(r: PullRecords) -> dict[int, str]:
    return {a.actor_id: a.name for a in r.actors}


def player_readings(r: PullRecords, actor: str, t_from_ms: int, t_to_ms: int) -> HealthReadings:
    """Raises ``unknown_actor`` when ``actor`` names no player of the pull."""
    actor_id = find_actor(r, actor)
    if actor_id not in r.pull.friendly_player_ids:
        raise ApiError(400, "unknown_actor", f"{actor!r} is not a player in {r.pull.pull_key}.")
    rows = health_readings(r.annotated).filter(
        (pl.col("actor_id") == actor_id) & pl.col("t_ms").is_between(t_from_ms, t_to_ms)
    )
    return HealthReadings(
        kind="readings",
        pull_key=r.pull.pull_key,
        actor_id=actor_id,
        name=_names(r).get(actor_id, f"actor-{actor_id}"),
        t_ms=rows["t_ms"].to_list(),
        pct=rows["pct"].to_list(),
        refs=[make_ref(r.pull.pull_key, "event", seq) for seq in rows["seq"].to_list()],
    )


def health_lows(r: PullRecords, t_from_ms: int, t_to_ms: int) -> HealthLows:
    names = _names(r)
    return HealthLows(
        kind="lows",
        pull_key=r.pull.pull_key,
        t_from_ms=t_from_ms,
        t_to_ms=t_to_ms,
        players=[
            PlayerHealthLow(
                actor_id=w.actor_id,
                name=names.get(w.actor_id, f"actor-{w.actor_id}"),
                pct=w.pct,
                t_ms=w.t_ms,
                ref=None if w.seq is None else make_ref(r.pull.pull_key, "event", w.seq),
                dead=w.dead,
            )
            for w in window_lows(r.annotated, Lives.of(r.annotated), t_from_ms, t_to_ms)
        ],
    )


# ---------------------------------------------------------------------------
# The route's answer
# ---------------------------------------------------------------------------


def health_response(
    ctx: ApiContext,
    request: Request,
    code: str,
    fight: int,
    *,
    t_from_ms: int | None,
    t_to_ms: int | None,
    actor: str | None,
) -> Response:
    """
    The read the parameters ask for as JSON, gzipped when accepted, or a 304. Raises ``bad_window``,
    ``unknown_actor``, ``pull_not_found`` and ``report_not_found``.
    """
    window: tuple[int, int] | None = None
    if t_from_ms is not None and t_to_ms is not None:
        check_window(t_from_ms, t_to_ms)
        window = (t_from_ms, t_to_ms)
    elif t_from_ms is not None or t_to_ms is not None:
        raise ApiError(400, "bad_window", "Give both t_from_ms and t_to_ms, or neither.")
    elif actor is not None:
        raise ApiError(400, "bad_window", "One player's readings need t_from_ms and t_to_ms.")

    with ctx.lock:
        pull = next((p for p in ctx.pulls(code) if p.fight_id == fight), None)
        if pull is None:
            raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
        inputs = f"{HEALTH_VERSION}:{ctx.data.store.events_hash(pull.pull_key)}:{pull.model_dump_json()}"
        etag = f'"{hashlib.sha256(inputs.encode()).hexdigest()[:24]}"'

        def build() -> bytes:
            r = ctx.records(code, fight)
            if window is None:
                return raid_health(r).model_dump_json().encode()
            if actor is None:
                return health_lows(r, *window).model_dump_json().encode()
            return player_readings(r, actor, *window).model_dump_json().encode()

        return revalidated_response(request, etag, build)
