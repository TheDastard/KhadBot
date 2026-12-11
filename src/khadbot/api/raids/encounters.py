"""
api/raids/encounters.py

``GET /v1/encounters``: every raid with encounter files and its encounters, for the character search's Encounter
select. Read through ``load_all_encounters`` from the encounter root the app's ``EncounterData`` uses (default
``config/encounters/``), so a malformed or misplaced file answers the loader's error, as the names route does.

Every raid is listed: nothing in the code marks one raid as current, and the search accepts any encounter ID. Zones
come by ID, encounters within a zone by name. The body is built once per set of loaded files (the loader memoizes
each file on its modification time, so an edited file is a new object and rebuilds it) and served with an hour's
``Cache-Control``, like the art listings, plus an ETag of its content (304 on ``If-None-Match``). It reads only
files and never calls WCL, so it is mounted in every mode.
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Request, Response

from khadbot.api.routes import Ctx
from khadbot.api.schemas import EncounterList, RaidEncounter, RaidZone
from khadbot.encounter.config_files import EncounterFile, load_all_encounters

ENCOUNTER_LIST_MAX_AGE_S = 3600  # the art listings' hour: a new or edited file shows within it


def encounter_list(encounters: dict[int, EncounterFile]) -> EncounterList:
    """The listing for these encounter files: zones by ID, each zone's encounters by name (then ID)."""
    zones: dict[int, RaidZone] = {}
    for enc in sorted(encounters.values(), key=lambda e: (e.zone.id, e.name.casefold(), e.encounter_id)):
        zone = zones.setdefault(enc.zone.id, RaidZone(id=enc.zone.id, name=enc.zone.name, encounters=[]))
        zone.encounters.append(
            RaidEncounter(encounter_id=enc.encounter_id, name=enc.name, difficulties=enc.difficulties())
        )
    return EncounterList(zones=list(zones.values()))


def encounter_list_response(encounters: dict[int, EncounterFile]) -> tuple[bytes, str]:
    """The ``GET /v1/encounters`` body and its ETag, a hash of the body."""
    body = encounter_list(encounters).model_dump_json().encode()
    return body, '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


router = APIRouter(prefix="/v1", tags=["encounters"])


@router.get(
    "/encounters",
    response_model=EncounterList,
    responses={304: {"description": "Not modified: the list matches the If-None-Match ETag"}},
)
def list_encounters(request: Request, ctx: Ctx) -> Any:
    """
    Every raid KhadBot has encounter files for, by WCL zone ID, each with its encounters by name: the encounter ID
    (the character search's `encounter` parameter), its name and the difficulties its file covers. Public: the files
    are the same for everyone. Encounters without a file are not listed; a search may still name one. Cacheable for an
    hour; revalidate with its ETag.
    """
    encounters = load_all_encounters(ctx.data.enc_root)
    cached: tuple[list[EncounterFile], bytes, str] | None = getattr(request.app.state, "encounter_list", None)
    files = list(encounters.values())
    if cached is None or len(cached[0]) != len(files) or any(a is not b for a, b in zip(cached[0], files, strict=True)):
        cached = (files, *encounter_list_response(encounters))
        request.app.state.encounter_list = cached
    _, body, etag = cached
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={ENCOUNTER_LIST_MAX_AGE_S}"}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


__all__ = [
    "ENCOUNTER_LIST_MAX_AGE_S",
    "encounter_list",
    "encounter_list_response",
    "router",
]
