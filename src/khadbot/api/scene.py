"""
api/scene.py

The answers of ``GET /v1/reports/{code}/pulls/{fight}/scene`` (the pull's ``encounter.scene.PullScene``) and of its
``/casts`` (one player's ``PlayerCasts``), worked out from the stored rows on each request that isn't a 304. Neither
calls WCL or stores anything.

The scene's ETag covers everything the body is built from: the pull's events, positions, facings and replay auras, the
report's actors and abilities, the pull's own metadata, the data types that were fetched and those cut short, each
section's version, the whole encounter file, with the fields ``encfile_hash`` leaves out, what it says of the pull's
day, the cooldown files, the replay's own spell list, how far those spells reach and the players' builds. The casts'
ETag covers the events, positions, actors, pull, cut-short types, its version and the player.
"""

from __future__ import annotations

import hashlib
from typing import Any

import orjson
from fastapi import Request, Response

from khadbot.api.cache_headers import revalidated_response
from khadbot.api.views import ApiContext, ApiError
from khadbot.encounter.config_files import (
    cooldowns_hash,
    load_encounter_view,
    load_replay_utility,
    load_replay_view,
    load_spell_reach,
    pull_day,
    replay_hash,
    replay_utility_hash,
    spell_reach_hash,
)
from khadbot.encounter.models import Pull
from khadbot.encounter.scene import (
    PLAYER_CASTS_VERSION,
    SceneSource,
    build_player_casts,
    build_scene,
    scene_versions,
)


def _pull(ctx: ApiContext, code: str, fight: int) -> Pull:
    pull = next((p for p in ctx.pulls(code) if p.fight_id == fight), None)
    if pull is None:
        raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
    return pull


def _etag(inputs: list[Any]) -> str:
    option = orjson.OPT_SORT_KEYS | orjson.OPT_NON_STR_KEYS
    return f'"{hashlib.sha256(orjson.dumps(inputs, option=option)).hexdigest()[:32]}"'


def scene_response(ctx: ApiContext, request: Request, code: str, fight: int) -> Response:
    """
    The pull's ``PullScene`` as JSON, gzipped when accepted, or a 304 when ``If-None-Match`` names its ETag. A pull
    without stored positions has a scene too. Raises ``report_not_found`` and ``pull_not_found``.
    """
    began = ctx.report_start_ms(code)
    with ctx.lock:
        pull = _pull(ctx, code, fight)
        store = ctx.data.store
        cooldowns = ctx.data.cooldown_registries(pull.encounter_id)
        replay_utility, reach = load_replay_utility(), load_spell_reach()
        root = ctx.data.encounter_root_for(pull.encounter_id)
        enc = load_encounter_view(pull.encounter_id, pull.difficulty, root)
        day = pull_day(began, pull.start_ms) if began is not None else None
        replay = load_replay_view(pull.encounter_id, pull.difficulty, root, day)
        manifest = ctx.raw.manifest(code, fight) if ctx.raw is not None else None
        fetched = sorted(s.key for s in manifest.fetch_specs()) if manifest is not None else []
        actors, abilities = store.actors(code), store.abilities(code)
        truncated = store.truncated(pull.pull_key)
        facing_hash = store.facing_hash(pull.pull_key)
        # Small, and added to a stored pull later on, so the ETag takes their rows.
        control_auras = store.replay_auras(pull.pull_key, "control")
        movement_auras = store.replay_auras(pull.pull_key, "movement")
        builds = store.builds(pull.pull_key)
        inputs = [
            scene_versions(),
            store.events_hash(pull.pull_key),
            store.positions_hash(pull.pull_key),
            pull.model_dump(mode="json"),
            [a.model_dump(mode="json") for a in actors],
            abilities,
            truncated,
            fetched,
            enc.model_dump(mode="json", by_alias=True) if enc is not None else None,
            [cooldowns_hash(r) for r in cooldowns],
            replay_utility_hash(replay_utility),
            replay_hash(replay),
            facing_hash,
            [t.rows() if t is not None else None for t in (control_auras, movement_auras)],
            spell_reach_hash(reach),
            [b.model_dump(mode="json") for b in builds] if builds is not None else None,
        ]
        etag = _etag(inputs)

        def build() -> bytes:
            src = SceneSource.of(
                pull,
                store.events(pull.pull_key),
                store.positions(pull.pull_key),
                actors,
                abilities,
                enc,
                truncated,
                cooldowns,
                replay_utility,
                replay=replay,
                fetched=fetched,
                facing=store.facing(pull.pull_key) if facing_hash is not None else None,
                control_auras=control_auras,
                movement_auras=movement_auras,
                reach=reach,
                builds=builds,
            )
            return build_scene(src).model_dump_json().encode()

        return revalidated_response(request, etag, build)


def player_casts_response(ctx: ApiContext, request: Request, code: str, fight: int, player: int) -> Response:
    """
    One player's ``PlayerCasts`` as JSON, gzipped when accepted, or a 304. Raises ``report_not_found``,
    ``pull_not_found`` and 400 ``unknown_actor`` when ``player`` is not one of the pull's players.
    """
    with ctx.lock:
        pull = _pull(ctx, code, fight)
        if player not in pull.friendly_player_ids:
            raise ApiError(400, "unknown_actor", f"No player with actor ID {player} is in pull {pull.pull_key}.")
        store = ctx.data.store
        actors = store.actors(code)
        truncated = store.truncated(pull.pull_key)
        etag = _etag(
            [
                PLAYER_CASTS_VERSION,
                player,
                store.events_hash(pull.pull_key),
                store.positions_hash(pull.pull_key),
                pull.model_dump(mode="json"),
                [a.model_dump(mode="json") for a in actors],
                truncated,
            ]
        )

        def build() -> bytes:
            events, positions = store.events(pull.pull_key), store.positions(pull.pull_key)
            src = SceneSource.of(pull, events, positions, actors, {}, None, truncated, cooldowns=())
            return build_player_casts(src, player).model_dump_json().encode()

        return revalidated_response(request, etag, build)
