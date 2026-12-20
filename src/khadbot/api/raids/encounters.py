"""
api/raids/encounters.py

``GET /v1/encounters``: every season with encounter files, its raids and their bosses, for the character search's
Encounter list. Read through ``load_all_encounters`` and ``load_seasons`` from the encounter root the app's
``EncounterData`` uses (default ``config/encounters/``), so a malformed or misplaced file answers the loader's error,
as the names route does.

WarcraftLogs files a whole season's bosses under one zone; the game splits them into raids (a lair, the main raid, a
single-boss raid). The seasons registry says how, and in what order: seasons in the registry's order, raids and their
bosses in its order (Dungeon Journal order). A file no raid lists comes after its season's raids, by name, in a raid
named after the zone, and a zone no season claims comes last, by ID, as a season of its own named after the zone.
Every season is listed: nothing in the code marks one as current, and the search accepts any encounter ID.

The body is built once per set of loaded files (the loaders memoize each file on its modification time, so an edited
file is a new object and rebuilds it) and served with an hour's ``Cache-Control``, like the art listings, plus an ETag
of its content (304 on ``If-None-Match``). It reads only files and never calls WCL, so it is mounted in every mode.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Request

from khadbot.api.cache_headers import etag_response, memo_by_identity
from khadbot.api.deps import Ctx
from khadbot.api.schemas import EncounterList, EncounterRaid, EncounterSeason, RaidEncounter
from khadbot.encounter.config_files import EncounterFile, SeasonRegistry, load_all_encounters, load_seasons

ENCOUNTER_LIST_MAX_AGE_S = 3600  # the art listings' hour: a new or edited file shows within it


# ----------------------------------------------------------------------------
# The listing
# ----------------------------------------------------------------------------


def _entry(enc: EncounterFile) -> RaidEncounter:
    return RaidEncounter(encounter_id=enc.encounter_id, name=enc.name, difficulties=enc.difficulties())


def _by_name(files: list[EncounterFile]) -> list[RaidEncounter]:
    return [_entry(e) for e in sorted(files, key=lambda e: (e.name.casefold(), e.encounter_id))]


def encounter_list(encounters: dict[int, EncounterFile], seasons: SeasonRegistry) -> EncounterList:
    """The listing for these encounter files, grouped and ordered by ``seasons``; seasons with no file are left out."""
    by_zone: dict[int, list[EncounterFile]] = defaultdict(list)
    for enc in encounters.values():
        by_zone[enc.zone.id].append(enc)

    out: list[EncounterSeason] = []
    for season in seasons.seasons:
        files = by_zone.pop(season.zone_id, [])
        if not files:
            continue
        zone_name = files[0].zone.name
        listed: set[int] = set()
        raids: list[EncounterRaid] = []
        for raid in season.raids:
            bosses = [_entry(encounters[i]) for i in raid.encounters if i in encounters]
            listed.update(raid.encounters)
            if bosses:
                raids.append(EncounterRaid(name=raid.name, kind=raid.kind, encounters=bosses))
        rest = [e for e in files if e.encounter_id not in listed]
        if rest:
            raids.append(EncounterRaid(name=zone_name, kind="raid", encounters=_by_name(rest)))
        out.append(
            EncounterSeason(
                expansion=season.expansion, name=season.name, zone_id=season.zone_id, zone_name=zone_name, raids=raids
            )
        )

    for zone_id in sorted(by_zone):
        files = by_zone[zone_id]
        zone_name = files[0].zone.name
        raid = EncounterRaid(name=zone_name, kind="raid", encounters=_by_name(files))
        out.append(EncounterSeason(expansion=None, name=zone_name, zone_id=zone_id, zone_name=zone_name, raids=[raid]))
    return EncounterList(seasons=out)


def encounter_list_response(encounters: dict[int, EncounterFile], seasons: SeasonRegistry) -> tuple[bytes, str]:
    """The ``GET /v1/encounters`` body and its ETag, a hash of the body."""
    body = encounter_list(encounters, seasons).model_dump_json().encode()
    return body, '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


# ----------------------------------------------------------------------------
# The route
# ----------------------------------------------------------------------------

router = APIRouter(prefix="/v1", tags=["encounters"])


@router.get(
    "/encounters",
    response_model=EncounterList,
    responses={304: {"description": "Not modified: the list matches the If-None-Match ETag"}},
)
def list_encounters(request: Request, ctx: Ctx) -> Any:
    """
    Every season KhadBot has encounter files for (its expansion and name), with the raids the game splits it into and their bosses in Dungeon
    Journal order: for each boss the encounter ID (the character search's `encounter` parameter), its name and the
    difficulties its file covers. Each season names the WCL zone that files all its bosses. Public: the files are the
    same for everyone. Encounters without a file are not listed; a search may still name one. Cacheable for an hour;
    revalidate with its ETag.
    """
    encounters = load_all_encounters(ctx.data.enc_root)
    seasons = load_seasons(ctx.data.enc_root)
    inputs = [seasons, *encounters.values()]
    body, etag = memo_by_identity(
        request, "encounter_list", inputs, lambda: encounter_list_response(encounters, seasons)
    )
    return etag_response(request, body, etag, ENCOUNTER_LIST_MAX_AGE_S)


__all__ = [
    "ENCOUNTER_LIST_MAX_AGE_S",
    "encounter_list",
    "encounter_list_response",
    "router",
]
