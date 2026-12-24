"""
api/scene.py

The answer of ``GET /v1/reports/{code}/pulls/{fight}/scene``: the pull's ``encounter.scene.PullScene``, worked out from
its stored rows on each request that isn't a 304. It never calls WCL and stores nothing.

The ETag covers everything the body is built from: the pull's events and positions (which NPCs have a track), the
report's actors and abilities, the pull's own metadata, the data types that were cut short, each section's version, and
the whole encounter file, with the fields ``encfile_hash`` leaves out.
"""

from __future__ import annotations

import hashlib

import orjson
from fastapi import Request, Response

from khadbot.api.cache_headers import revalidated_response
from khadbot.api.views import ApiContext, ApiError
from khadbot.encounter.config_files import load_encounter_view
from khadbot.encounter.scene import SceneSource, build_scene, scene_versions


def scene_response(ctx: ApiContext, request: Request, code: str, fight: int) -> Response:
    """
    The pull's ``PullScene`` as JSON, gzipped when accepted, or a 304 when ``If-None-Match`` names its ETag. A pull
    without stored positions has a scene too. Raises ``report_not_found`` and ``pull_not_found``.
    """
    with ctx.lock:
        pull = next((p for p in ctx.pulls(code) if p.fight_id == fight), None)
        if pull is None:
            raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
        store = ctx.data.store
        enc = load_encounter_view(pull.encounter_id, pull.difficulty, ctx.data.encounter_root_for(pull.encounter_id))
        actors, abilities = store.actors(code), store.abilities(code)
        truncated = store.truncated(pull.pull_key)
        inputs = [
            scene_versions(),
            store.events_hash(pull.pull_key),
            store.positions_hash(pull.pull_key),
            pull.model_dump(mode="json"),
            [a.model_dump(mode="json") for a in actors],
            abilities,
            truncated,
            enc.model_dump(mode="json", by_alias=True) if enc is not None else None,
        ]
        option = orjson.OPT_SORT_KEYS | orjson.OPT_NON_STR_KEYS
        etag = f'"{hashlib.sha256(orjson.dumps(inputs, option=option)).hexdigest()[:32]}"'

        def build() -> bytes:
            src = SceneSource.of(
                pull, store.events(pull.pull_key), store.positions(pull.pull_key), actors, abilities, enc, truncated
            )
            return build_scene(src).model_dump_json().encode()

        return revalidated_response(request, etag, build)
