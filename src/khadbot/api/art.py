"""
api/art.py

The game art routes, public in every mode (the art is the same for everyone). Every image is a game client file named
by the art manifest (``config/registries/art_files.yaml``, ``api/art_files.py``), converted to PNG and stored in the
blob store as ``art/files/<fdid>.png`` by the upload script:

- ``GET /v1/art/encounters``: every boss in ``config/registries/boss_art.yaml`` with its portrait URL (the manifest's
  file for its journal encounter) and its thumbnail URL (the file for its kill achievement), each null until that file
  is uploaded, plus the attribution line. Cacheable for an hour.
- ``GET /v1/art/spells``: the icon URL of every manifest spell (the cooldown files' spells, the dispel spells and the
  encounter files' mechanic icon abilities) whose file is uploaded, plus the attribution line. Cacheable for an hour.
- ``GET /v1/art/floors``: every floor of the floor registry (``api/floors.py``) with its world bounds and the paths of
  its two stitched images, the minimap and the world map, each null until uploaded (a blank minimap is never
  uploaded), plus the attribution line. Cacheable for an hour.
- ``GET /v1/art/floors/{uimap}-{minimap|world}.png``: one stitched floor image with the same immutable cache. Only
  images of registry floors that the floors index names are served.
- ``GET /v1/art/floors`` also lists the arena backgrounds (``api/arenas.py``) whose image is uploaded: the arenas index must
  hold the hash the background's file names, so an image of other settings is never drawn.
- ``GET /v1/art/arenas/{name}.webp``: one arena background with the same immutable cache. Only listed
  ones are served.
- ``GET /v1/art/files/{fdid}.png``: one stored PNG with a year-long immutable cache. Only manifest file IDs are served,
  so no visitor can read an arbitrary blob.

The bucket is private, so every image goes out through the file route. What is uploaded, and each file's hash, come
from the upload script's index (``art/index.json``), read at most every five minutes (``HASH_TTL_S``), so an upload
shows without a restart; the routes never hash PNGs themselves. A missing or malformed index means nothing is stored,
with one warning logged. An index that lacks some manifest files (a file the upload script couldn't fetch) logs one
warning naming how many and which, once per distinct index. Each URL ends in ``?v=<hash>``, so a re-upload of changed
bytes changes the URL. The floors index (``art/floors/index.json``) is read the same way, and versions floor URLs.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from khadbot.api.arenas import Arenas
from khadbot.api.art_files import (
    ARENAS_INDEX_KEY,
    ART_INDEX_KEY,
    FLOOR_KINDS,
    FLOORS_INDEX_KEY,
    ArtFiles,
    arena_key,
    file_key,
    floor_key,
    floor_name,
)
from khadbot.api.boss_art import BossArt
from khadbot.api.floors import Floors
from khadbot.api.responses import bad_request
from khadbot.api.schemas import (
    ArenaArt,
    EncounterArt,
    EncounterArtList,
    ErrorBody,
    FloorArt,
    FloorBounds,
    FloorList,
    SpellIconList,
)
from khadbot.api.views import ApiError
from khadbot.storage import BlobStore

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ATTRIBUTION = (
    "Game art is the property of Blizzard Entertainment, Inc. KhadBot is not affiliated with or endorsed by Blizzard "
    "Entertainment."
)

LISTING_MAX_AGE_S = 3600
FILE_CACHE_CONTROL = "public, max-age=31536000, immutable"

HASH_TTL_S = 300  # the index is re-read this often, so an upload shows within five minutes
MISSING_LISTED = 20  # file IDs a partial-index warning names; the rest are counted

_FILENAME = re.compile(r"^([0-9]{1,12})\.png$")
_FLOOR_FILENAME = re.compile(r"^([0-9]{1,12})-(minimap|world)\.png$")
_HASH = re.compile(r"^[0-9a-f]{1,64}$")  # the index's hashes go into URLs, so only hex digits are accepted

# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------


def parse_index(data: bytes | None) -> dict[int, str] | None:
    """
    The upload index as file ID -> hash, or None when it is missing or malformed.

    Entries whose key is not a decimal file ID or whose value is not a lowercase hex string are dropped: a hash goes
    into a URL, and a bad entry should not hide the rest.
    """
    if data is None:
        return None
    try:
        raw = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    return {
        int(key): value
        for key, value in raw.items()
        if isinstance(key, str) and key.isascii() and key.isdigit() and isinstance(value, str) and _HASH.match(value)
    }


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ArtService:
    """
    The art listings and files: the boss registry, the art manifest, and the blob store the PNGs and their index are
    in. The index is cached for ``ttl_s`` by ``clock``.
    """

    def __init__(
        self,
        registry: Mapping[int, BossArt],
        files: ArtFiles,
        blobs: BlobStore,
        *,
        floors: Floors | None = None,
        arenas: Arenas | None = None,
        ttl_s: float = HASH_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.registry = registry
        self.files = files
        self.blobs = blobs
        self.floors = floors if floors is not None else Floors(by_id={})
        self.arenas = arenas if arenas is not None else Arenas(by_name={})
        self.file_ids = files.file_ids()
        self._ttl_s = ttl_s
        self._clock = clock
        self._lock = threading.Lock()
        self._index: dict[int, str] = {}
        self._expires: float | None = None
        self._last_read: tuple[dict[int, str] | None] | None = None  # the last index read, boxed; None before any read
        self._named: dict[str, tuple[float, dict[str, str]]] = {}  # index key -> (expiry, name -> hash)

    def index(self) -> Mapping[int, str]:
        """Uploaded file ID -> content hash, re-read from the blob store at most every ``ttl_s``. Blocking."""
        with self._lock:
            now = self._clock()
            if self._expires is not None and now < self._expires:
                return self._index
            parsed = parse_index(self.blobs.get(ART_INDEX_KEY))
            if self._last_read != (parsed,):  # a re-read of the same index stays quiet; a changed one is checked again
                self._last_read = (parsed,)
                self._check(parsed)
            self._index = parsed if parsed is not None else {}
            self._expires = now + self._ttl_s
            return self._index

    def _check(self, parsed: Mapping[int, str] | None) -> None:
        """Warn about a newly read index that is missing, malformed, or lacks some manifest files."""
        if parsed is None:
            log.warning("Art index %s is missing or malformed; no game art is served", ART_INDEX_KEY)
            return
        missing = sorted(self.file_ids - parsed.keys())
        if not missing:
            return
        listed = ", ".join(str(fdid) for fdid in missing[:MISSING_LISTED])
        more = f" and {len(missing) - MISSING_LISTED} more" if len(missing) > MISSING_LISTED else ""
        log.warning(
            "Art index %s lacks %d of %d manifest files, which the dashboard draws as fallbacks; rerun "
            "scripts/data/upload_art.py. Missing file IDs: %s%s",
            ART_INDEX_KEY,
            len(missing),
            len(self.file_ids),
            listed,
            more,
        )

    def named_index(self, key: str) -> Mapping[str, str]:
        """
        An index of images stored by name (``FLOORS_INDEX_KEY``, ``ARENAS_INDEX_KEY``): name -> content hash, re-read at
        most every ``ttl_s``. A missing or malformed one is empty, and a bad entry is dropped. Blocking.
        """
        with self._lock:
            now = self._clock()
            if key in self._named and now < self._named[key][0]:
                return self._named[key][1]
            try:
                data = json.loads(self.blobs.get(key) or b"{}")
            except (ValueError, UnicodeDecodeError):
                data = None
            entries = data.items() if isinstance(data, dict) else ()
            parsed = {k: v for k, v in entries if isinstance(v, str) and _HASH.match(v)}
            self._named[key] = (now + self._ttl_s, parsed)
            return parsed

    def stored_arenas(self) -> dict[str, str]:
        """Each background whose own image is uploaded -> its hash. An index entry for another image doesn't count."""
        index = self.named_index(ARENAS_INDEX_KEY)
        wanted = {name: arena.image[:16] for name, arena in self.arenas.by_name.items() if arena.image}
        return {name: version for name, version in wanted.items() if index.get(name) == version}

    async def floor_listing(self) -> FloorList:
        """Every registry floor with the images that are uploaded now, by ``UiMap`` ID, and the uploaded arenas."""
        index = await run_in_threadpool(self.named_index, FLOORS_INDEX_KEY)
        arenas = await run_in_threadpool(self.stored_arenas)

        def url(ui_map_id: int, kind: str) -> str | None:
            name = floor_name(ui_map_id, kind)
            return f"/v1/art/floors/{name}.png?v={index[name]}" if name in index else None

        return FloorList(
            attribution=ATTRIBUTION,
            floors=[
                FloorArt(
                    uimap_id=ui_map_id,
                    name=floor.name,
                    bounds=FloorBounds(**floor.bounds.model_dump()),
                    minimap_url=url(ui_map_id, "minimap"),
                    world_map_url=url(ui_map_id, "world"),
                )
                for ui_map_id, floor in sorted(self.floors.by_id.items())
            ],
            arenas=[
                ArenaArt(
                    encounter_id=arena.encounter_id,
                    uimap_id=arena.uimap_id,
                    phases=arena.phases,
                    bounds=FloorBounds(**arena.bounds.model_dump()),
                    url=f"/v1/art/arenas/{name}.webp?v={arenas[name]}",
                )
                for name, arena in self.arenas.by_name.items()
                if name in arenas
            ],
        )

    def floor_png(self, filename: str) -> bytes | None:
        """The stored image for ``<uimap>-<kind>.png``: None for a bad name, a floor outside the registry, an image
        the floors index does not name, or no blob."""
        match = _FLOOR_FILENAME.match(filename)
        if match is None:
            return None
        ui_map_id, kind = int(match.group(1)), match.group(2)
        if self.floors.get(ui_map_id) is None or kind not in FLOOR_KINDS:
            return None
        if floor_name(ui_map_id, kind) not in self.named_index(FLOORS_INDEX_KEY):
            return None
        return self.blobs.get(floor_key(ui_map_id, kind))

    def arena_webp(self, filename: str) -> bytes | None:
        """The stored image for ``<name>.webp``: None for a background that isn't listed, or no blob. Blocking."""
        name = filename.removesuffix(".webp")
        if name == filename or name not in self.stored_arenas():
            return None
        return self.blobs.get(arena_key(name))

    @staticmethod
    def file_url(fdid: int | None, index: Mapping[int, str]) -> str | None:
        """The versioned path of one client file, None when there is none or it is not uploaded."""
        if fdid is None or fdid not in index:
            return None
        return f"/v1/art/files/{fdid}.png?v={index[fdid]}"

    async def listing(self) -> EncounterArtList:
        """Every registry entry with the art that is uploaded now."""
        index = await run_in_threadpool(self.index)
        encounters = []
        for boss in self.registry.values():
            portrait = self.files.portraits.get(boss.journal_encounter_id) if boss.journal_encounter_id else None
            thumbnail = self.files.achievements.get(boss.kill_achievement_id) if boss.kill_achievement_id else None
            encounters.append(
                EncounterArt(
                    encounter_id=boss.encounter_id,
                    name=boss.name,
                    portrait_url=self.file_url(portrait, index),
                    thumbnail_url=self.file_url(thumbnail, index),
                )
            )
        return EncounterArtList(attribution=ATTRIBUTION, encounters=encounters)

    async def spell_listing(self) -> SpellIconList:
        """Every manifest spell whose icon is uploaded now, by spell ID in ascending order."""
        index = await run_in_threadpool(self.index)
        icons = {spell: self.file_url(fdid, index) for spell, fdid in sorted(self.files.spells.items())}
        return SpellIconList(attribution=ATTRIBUTION, icons={s: u for s, u in icons.items() if u})

    def png(self, filename: str) -> bytes | None:
        """The stored PNG for ``<fdid>.png``, None for a malformed name, a file ID outside the manifest, or no blob."""
        match = _FILENAME.match(filename)
        if match is None:
            return None
        fdid = int(match.group(1))
        return self.blobs.get(file_key(fdid)) if fdid in self.file_ids else None


def get_art(request: Request) -> ArtService:
    """The art service ``create_app`` built."""
    art: ArtService = request.app.state.art
    return art


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

router = APIRouter(
    prefix="/v1/art",
    tags=["art"],
    responses=bad_request("Invalid path parameter"),
)


@router.get("/encounters", response_model=EncounterArtList)
async def list_encounter_art(request: Request, response: Response) -> EncounterArtList:
    """
    The art of every raid boss in the registry, in registry order, with the attribution line to show beside it. Public:
    the art is the same for everyone, and signed-out visitors see it too. Each boss's `portrait_url` and
    `thumbnail_url` are paths on this API's origin (`GET /v1/art/files/{filename}`), each null until that image is
    uploaded; the web app draws its fallback for a null. Cacheable for an hour.
    """
    response.headers["Cache-Control"] = f"public, max-age={LISTING_MAX_AGE_S}"
    return await get_art(request).listing()


@router.get("/spells", response_model=SpellIconList)
async def list_spell_icons(request: Request, response: Response) -> SpellIconList:
    """
    Icon paths, by spell ID, of the spells KhadBot draws icons for: the cooldown files' spells (`GET /v1/cooldowns`),
    the spells logs name as dispels (`spell_id` of the timeline's dispels) and the abilities whose icons stand for
    encounter mechanics (`icon_ability_id` in `GET /v1/encounters/{id}/names`), boss spells included, with the attribution line to show beside them. Public. Each value is a path on this API's
    origin (`GET /v1/art/files/{filename}`); a spell is left out until its icon is uploaded, and the web app draws its
    fallback for a missing spell. Cacheable for an hour.
    """
    response.headers["Cache-Control"] = f"public, max-age={LISTING_MAX_AGE_S}"
    return await get_art(request).spell_listing()


@router.get("/floors", response_model=FloorList)
async def list_floor_art(request: Request, response: Response) -> FloorList:
    """
    The floors of the raids with encounter files, in `UiMap` order, for drawing positions: each floor's `uimap_id` (the
    `map_id` of its position samples), `name`, world `bounds` in yards and the paths of its two images, with the
    attribution line to show beside them. Both images are cropped to exactly `bounds`, so one placement serves either:
    with world X = `wcl_y / 100` and world Y = `-wcl_x / 100`, a position sits `(max_y - Y) / (max_y - min_y)` of the
    way from the left edge and `(max_x - X) / (max_x - min_x)` from the top. `minimap_url` is null until uploaded and
    for a floor whose minimap holds no ground where people fought; draw `world_map_url` then. `arenas` lists the bosses'
    own arena backgrounds that are uploaded, drawn instead of the floor's images in that boss's pulls: take the entry
    of the encounter and floor whose `phases` holds the current phase, else the one whose `phases` is null. Public.
    Cacheable for an hour.
    """
    response.headers["Cache-Control"] = f"public, max-age={LISTING_MAX_AGE_S}"
    return await get_art(request).floor_listing()


@router.get(
    "/floors/{filename}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The image, a PNG"},
        404: {
            "model": ErrorBody,
            "description": "Not `<uimap>-minimap.png` or `<uimap>-world.png`, a floor outside the registry, or not "
            "uploaded (art_not_found)",
        },
    },
)
def get_floor_image(filename: str, request: Request) -> Response:
    """
    One stitched floor image (`<uimap>-minimap.png` or `<uimap>-world.png`, as in the paths `GET /v1/art/floors`
    lists), a PNG. Public. Served with a year-long immutable cache: the `v` hash in a listed path changes when the
    image does.
    """
    data = get_art(request).floor_png(filename)
    if data is None:
        raise ApiError(404, "art_not_found", "No such image.")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": FILE_CACHE_CONTROL})


@router.get(
    "/arenas/{filename}",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}, "description": "The image, a WebP"},
        404: {
            "model": ErrorBody,
            "description": "Not a listed arena background's `<name>.webp`, or not uploaded (art_not_found)",
        },
    },
)
def get_arena_image(filename: str, request: Request) -> Response:
    """
    One arena background (as in the `arenas` paths `GET /v1/art/floors` lists), a WebP. Public. Served with a year-long
    immutable cache: the `v` hash in a listed path changes when the image does.
    """
    data = get_art(request).arena_webp(filename)
    if data is None:
        raise ApiError(404, "art_not_found", "No such image.")
    return Response(content=data, media_type="image/webp", headers={"Cache-Control": FILE_CACHE_CONTROL})


@router.get(
    "/files/{filename}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The image, a PNG"},
        404: {
            "model": ErrorBody,
            "description": "Not `<file ID>.png`, a file ID no art listing names, or not uploaded (art_not_found)",
        },
    },
)
def get_art_file(filename: str, request: Request) -> Response:
    """
    One game image by client file ID (`<file ID>.png`, as in the paths `GET /v1/art/encounters` and
    `GET /v1/art/spells` list), a PNG. Public. Served with a year-long immutable cache: the `v` hash in a listed path
    changes when the image does.
    """
    data = get_art(request).png(filename)
    if data is None:
        raise ApiError(404, "art_not_found", "No such image.")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": FILE_CACHE_CONTROL})


__all__ = [
    "ATTRIBUTION",
    "HASH_TTL_S",
    "MISSING_LISTED",
    "ArtService",
    "get_art",
    "parse_index",
    "router",
]
