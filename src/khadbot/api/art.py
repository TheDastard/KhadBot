"""
api/art.py

The game art routes, public in every mode (the art is the same for everyone):

- ``GET /v1/art/encounters``: every boss in ``config/registries/boss_art.yaml`` with its portrait URL (when the PNG is in
  the blob store) and its thumbnail URL (when Blizzard answered), plus the attribution line. Cacheable for an hour.
- ``GET /v1/art/portraits/{name}.png``: one stored portrait (``art/portraits/<name>.png``) with a year-long immutable
  cache. The listing puts a hash of the bytes in each portrait URL (``?v=``), so a re-export changes the URL.
- ``GET /v1/art/spells``: the icon URL of every spell in the cooldown files, plus the attribution line. Cacheable for
  an hour. Only cooldown-file spells are looked up: Blizzard's Game Data API has player spells only (boss spells
  answer 404), and a fixed list means no visitor can make the API ask Blizzard about arbitrary IDs.

The bucket is private, so portraits go out through this route. Thumbnail URLs and spell icon URLs come from
Blizzard's Game Data API (``khadbot.blizzard``) and are kept here, in memory and per process, for a day
(``IconUrlCache``, one for achievements and one for spells): there is no table and no refresh job, and the API terms'
30-day limit holds because a process's cache never lives that long. A failed lookup leaves that one image out, is
remembered for a few minutes so Blizzard is not asked on every request, and never fails the route. Without Blizzard
credentials there are no thumbnails and no spell icons at all.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Protocol
from urllib.parse import quote

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from khadbot.api.boss_art import BossArt, portrait_key
from khadbot.api.schemas import EncounterArt, EncounterArtList, ErrorBody, SpellIconList
from khadbot.api.views import ApiError
from khadbot.blizzard import BlizzardError, BlizzardRateLimitedError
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
PORTRAIT_CACHE_CONTROL = "public, max-age=31536000, immutable"

ICON_TTL_S = 86400  # a resolved URL is kept a day; Blizzard's terms allow 30 days
ICON_MISS_TTL_S = 300  # a failed or empty lookup is not repeated for five minutes
ICON_RATE_LIMIT_MAX_S = 3600  # a Retry-After longer than this is not honoured further
THUMBNAIL_CONCURRENCY = 4  # achievement lookups to Blizzard in flight at once
SPELL_ICON_CONCURRENCY = 8  # spell lookups in flight at once: the first listing asks about every cooldown spell

HASH_TTL_S = 300  # a portrait's hash is re-read this often, so an upload shows within five minutes
HASH_LENGTH = 16

# ---------------------------------------------------------------------------
# Icon URLs
# ---------------------------------------------------------------------------


class IconSource(Protocol):
    """What the icon caches need of Blizzard's client (``BlizzardClient`` satisfies it)."""

    async def achievement_icon_url(self, achievement_id: int) -> str | None: ...

    async def spell_icon_url(self, spell_id: int) -> str | None: ...


class IconUrlCache:
    """
    Icon URLs by ID (an achievement's or a spell's), resolved lazily through ``resolve`` and kept in memory.

    A URL is kept for ``ttl_s``. A lookup that fails, or that finds no icon, is kept as a miss for ``miss_ttl_s`` (a
    429's ``Retry-After`` extends that, up to an hour). At most ``concurrency`` lookups run at once, and requests for
    the same ID share one lookup. Without ``resolve`` every URL is None.

    Args:
        resolve: Looks one ID up (``BlizzardClient.achievement_icon_url`` or ``spell_icon_url``); None for no art.
        kind: What the IDs are (``thumbnail``, ``spell icon``), for the log line of a failed lookup.
    """

    def __init__(
        self,
        resolve: Callable[[int], Awaitable[str | None]] | None,
        *,
        kind: str = "icon",
        ttl_s: float = ICON_TTL_S,
        miss_ttl_s: float = ICON_MISS_TTL_S,
        concurrency: int = THUMBNAIL_CONCURRENCY,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resolve_one = resolve
        self._kind = kind
        self._ttl_s = ttl_s
        self._miss_ttl_s = miss_ttl_s
        self._clock = clock
        self._slots = asyncio.Semaphore(concurrency)
        self._entries: dict[int, tuple[float, str | None]] = {}
        self._inflight: dict[int, asyncio.Future[str | None]] = {}

    async def urls(self, ids: Iterable[int]) -> dict[int, str | None]:
        """The icon URL of each ID, None where there is none. Never raises for a Blizzard failure."""
        unique = list(dict.fromkeys(ids))
        if self._resolve_one is None:
            return dict.fromkeys(unique)
        results = await asyncio.gather(*(self._url(i) for i in unique))
        return dict(zip(unique, results, strict=True))

    async def _url(self, icon_id: int) -> str | None:
        entry = self._entries.get(icon_id)
        if entry is not None and self._clock() < entry[0]:
            return entry[1]
        pending = self._inflight.get(icon_id)
        if pending is None:
            pending = asyncio.ensure_future(self._resolve(icon_id))
            self._inflight[icon_id] = pending
            pending.add_done_callback(functools.partial(self._forget, icon_id))
        return await asyncio.shield(pending)  # one caller going away does not cancel the others' lookup

    def _forget(self, icon_id: int, _done: asyncio.Future[str | None]) -> None:
        self._inflight.pop(icon_id, None)

    async def _resolve(self, icon_id: int) -> str | None:
        assert self._resolve_one is not None
        async with self._slots:
            try:
                url = await self._resolve_one(icon_id)
            except BlizzardError as exc:
                wait = self._miss_ttl_s
                if isinstance(exc, BlizzardRateLimitedError) and exc.retry_after_s:
                    wait = max(wait, min(exc.retry_after_s, ICON_RATE_LIMIT_MAX_S))
                log.warning("Blizzard %s lookup failed: %s (status %s)", self._kind, type(exc).__name__, exc.status)
                self._entries[icon_id] = (self._clock() + wait, None)
                return None
        if not url or not url.startswith("https://"):  # the browser loads this URL, so only a secure one is served
            self._entries[icon_id] = (self._clock() + self._miss_ttl_s, None)
            return None
        self._entries[icon_id] = (self._clock() + self._ttl_s, url)
        return url


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ArtService:
    """
    The art listings: the boss registry, the blob store the portraits are in, the thumbnail cache, and the spell icon
    cache with the spell IDs it may look up (``spell_ids``, called on every spell listing: the cooldown files' spells).
    """

    def __init__(
        self,
        registry: Mapping[int, BossArt],
        blobs: BlobStore,
        thumbnails: IconUrlCache,
        *,
        spell_icons: IconUrlCache | None = None,
        spell_ids: Callable[[], Iterable[int]] = tuple,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.registry = registry
        self.blobs = blobs
        self.thumbnails = thumbnails
        self.spell_icons = spell_icons if spell_icons is not None else IconUrlCache(None)
        self.spell_ids = spell_ids
        self._clock = clock
        self._hashes: dict[str, tuple[float, str | None]] = {}
        self.portraits = frozenset(b.portrait for b in registry.values() if b.portrait)

    def portrait_hashes(self) -> dict[str, str | None]:
        """Each registered portrait's content hash, None when its PNG is not in the blob store. Blocking."""
        now = self._clock()
        out: dict[str, str | None] = {}
        for name in sorted(self.portraits):
            cached = self._hashes.get(name)
            if cached is None or now >= cached[0]:
                data = self.blobs.get(portrait_key(name))
                digest = hashlib.sha256(data).hexdigest()[:HASH_LENGTH] if data is not None else None
                cached = (now + HASH_TTL_S, digest)
                self._hashes[name] = cached
            out[name] = cached[1]
        return out

    async def listing(self) -> EncounterArtList:
        """Every registry entry with the art that is available now."""
        hashes, thumbnails = await asyncio.gather(
            run_in_threadpool(self.portrait_hashes),
            self.thumbnails.urls(b.kill_achievement_id for b in self.registry.values() if b.kill_achievement_id),
        )
        encounters = []
        for boss in self.registry.values():
            digest = hashes.get(boss.portrait) if boss.portrait else None
            portrait_url = (
                f"/v1/art/portraits/{quote(boss.portrait)}.png?v={digest}" if boss.portrait and digest else None
            )
            thumbnail_url = thumbnails.get(boss.kill_achievement_id) if boss.kill_achievement_id else None
            encounters.append(
                EncounterArt(
                    encounter_id=boss.encounter_id,
                    name=boss.name,
                    portrait_url=portrait_url,
                    thumbnail_url=thumbnail_url,
                )
            )
        return EncounterArtList(attribution=ATTRIBUTION, encounters=encounters)

    async def spell_listing(self) -> SpellIconList:
        """Every allowed spell that has an icon now, by spell ID in ascending order."""
        urls = await self.spell_icons.urls(sorted(set(self.spell_ids())))
        return SpellIconList(attribution=ATTRIBUTION, icons={i: u for i, u in urls.items() if u})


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
    responses={422: {"model": ErrorBody, "description": "Invalid path parameter (bad_request)"}},
)


@router.get("/encounters", response_model=EncounterArtList)
async def list_encounter_art(request: Request, response: Response) -> EncounterArtList:
    """
    The art of every raid boss in the registry, in registry order, with the attribution line to show beside it. Public:
    the art is the same for everyone, and signed-out visitors see it too. Each boss's `portrait_url` is a path on this
    API's origin (null until its portrait is uploaded) and `thumbnail_url` a Blizzard image URL (null without Blizzard
    credentials or when Blizzard could not answer); the web app draws its fallback for a null. Cacheable for an hour.
    """
    response.headers["Cache-Control"] = f"public, max-age={LISTING_MAX_AGE_S}"
    return await get_art(request).listing()


@router.get("/spells", response_model=SpellIconList)
async def list_spell_icons(request: Request, response: Response) -> SpellIconList:
    """
    Icon URLs of the spells in the cooldown files (`GET /v1/cooldowns`), by spell ID, with the attribution line to
    show beside them. Public. A spell is left out while it has no icon (Blizzard has none, or could not answer), and
    without Blizzard credentials the map is empty; the web app draws its fallback for a missing spell. Boss spells are
    never listed: Blizzard serves no media for them. The first call after the API starts can take a few seconds while
    the icons are looked up. Cacheable for an hour.
    """
    response.headers["Cache-Control"] = f"public, max-age={LISTING_MAX_AGE_S}"
    return await get_art(request).spell_listing()


@router.get(
    "/portraits/{filename}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The portrait, a PNG"},
        404: {"model": ErrorBody, "description": "No such portrait in the registry, or not uploaded (art_not_found)"},
    },
)
def get_portrait(filename: str, request: Request) -> Response:
    """
    One boss portrait by file name (`<portrait>.png`, as in a `portrait_url`), the PNG stored in the blob store. Public.
    Served with a year-long immutable cache: the `v` hash in the listing's URL changes when the image does.
    """
    art = get_art(request)
    name = filename.removesuffix(".png") if filename.endswith(".png") else None
    data = art.blobs.get(portrait_key(name)) if name in art.portraits else None
    if data is None:
        raise ApiError(404, "art_not_found", "No such portrait.")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": PORTRAIT_CACHE_CONTROL})


__all__ = [
    "ATTRIBUTION",
    "ArtService",
    "IconSource",
    "IconUrlCache",
    "get_art",
    "router",
]
