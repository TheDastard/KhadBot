"""
encounter/ingest/pipeline.py

Ingest orchestration in two halves:

- ``fetch_report``: report metadata and raw pages only. It fetches several pulls at once (``wcl_pull_concurrency``;
  every request still waits for the process-wide ``wcl_max_concurrency`` permits) and, once all of a pull's specs are
  complete, writes the pull's fetch manifest. The ingest job runs this; it never writes the event store.
- ``process.normalize_pull_into_store``: one pull's manifest pages normalized into the event store. The process job
  runs it (``process.process_pull_events``).

``ingest_report`` runs both in one call, for in-process callers that want a populated event store at once: ingest of
the recorded fixtures through WCL replay (tests, ``scripts/data/build_fixture_data.py``, the stack seed) and the smoke
scripts. It writes no manifest, so an offline ingest leaves a raw page cache it reads as it was.

Resumable through the raw page cache and idempotent: a repeated fetch with every page cached makes no request and
writes nothing (an unchanged manifest is not rewritten), and a pull whose recomputed hashes and metadata match the
stored ones is not rewritten.

``refresh_meta`` refetches only ``report.json``; the stored pulls' pages must already be cached (no event request),
and normalizing them again brings the new metadata to the stored pulls.

The two replay-only requests (``fetch.replay_specs``) are made for a pull when it is first loaded, with the rest. A pull
already loaded is never asked for them again by ``fetch_report``: a live watch's ingests leave them out, and
``add_replay_auras`` adds them to loaded pulls, when a watch ends or when a person runs it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from khadbot.config import EncounterConfig, get_config
from khadbot.encounter.ingest.fetch import (
    FETCHED_AT_KEY,
    FETCHED_WITH_KEY,
    OFFLINE_OPTIONAL_SPEC_KEYS,
    MissingFixtureError,
    ProgressFn,
    RawPageCache,
    TokenProvider,
    drop_cut_short,
    fetch_batches,
    fetch_pull,
    query_wcl,
    replay_specs,
    specs_for,
)
from khadbot.encounter.ingest.normalize import parse_abilities, parse_report_meta
from khadbot.encounter.ingest.process import normalize_pull_into_store, store_replay_auras
from khadbot.encounter.ingest.replay_auras import REPLAY_SPEC_KEYS, REPLAY_SPEC_KINDS
from khadbot.encounter.ingest.wcl_queries import GET_REPORT_META
from khadbot.encounter.models import Actor, FetchManifest, FetchSpec, IngestResult, ManifestEntry, Pull
from khadbot.encounter.store import EventStore
from khadbot.wcl.client import WarcraftLogsAPIError, WarcraftLogsClient

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Report metadata and points
# ---------------------------------------------------------------------------


async def _report_meta(
    client: WarcraftLogsClient | None,
    cache: RawPageCache,
    code: str,
    *,
    offline: bool,
    refresh: bool = False,
    token_provider: TokenProvider | None = None,
) -> dict:
    if not refresh and (meta := cache.report_meta(code)) is not None:
        return meta
    if offline or client is None:
        raise MissingFixtureError(f"Report metadata for '{code}' is not in the raw cache.")
    data = await query_wcl(client, GET_REPORT_META, {"code": code}, token_provider)
    report = (data.get("reportData") or {}).get("report")
    if report is None:
        raise WarcraftLogsAPIError(f"WarcraftLogs report '{code}' was not found.")
    # Which kind of token fetched it, never which user: a report fetched with a user token may be private.
    report = {
        **report,
        FETCHED_WITH_KEY: "user" if token_provider else "app",
        FETCHED_AT_KEY: datetime.now(UTC).isoformat(),
    }
    cache.write_report_meta(code, report)
    return report


async def _points_spent(client: WarcraftLogsClient, token_provider: TokenProvider | None = None) -> float | None:
    """Points spent this hour on the budget the ingest draws from: the user's with a provider, else the app's."""
    try:
        user_token = await token_provider() if token_provider else None
        return float((await client.rate_limit(user_token=user_token))["pointsSpentThisHour"])
    except Exception:  # noqa: BLE001 - cost reporting must never fail an ingest
        return None


class _PointsMeter:
    """
    Measures what one ``fetch_report`` call spent: ``pointsSpentThisHour`` read before it starts and again when it
    ends, also when it raises, so a failed or cancelled ingest still knows what it spent. An asyncio cancellation
    (the worker stopping) is not measured: it must not wait on another request.
    """

    def __init__(
        self,
        client: WarcraftLogsClient,
        token_provider: TokenProvider | None,
        on_spent: Callable[[float], None] | None,
    ) -> None:
        self._client = client
        self._token_provider = token_provider
        self._on_spent = on_spent
        self._before: float | None = None
        self.spent: float | None = None

    async def start(self) -> None:
        self._before = await _points_spent(self._client, self._token_provider)

    async def stop(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: object) -> bool:
        """An exit callback for the call's ``AsyncExitStack``; never swallows the exception."""
        if self._before is None or (exc_type is not None and issubclass(exc_type, asyncio.CancelledError)):
            return False
        after = await _points_spent(self._client, self._token_provider)
        if after is not None:
            self.spent = after - self._before
            if self._on_spent is not None:
                self._on_spent(self.spent)
        return False


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------


@dataclass
class FetchedReport:
    """
    What ``fetch_report`` left in the raw page cache. Every pull in ``pulls`` has complete pages for the specs its
    manifest names (``manifests``, by fight ID). ``written`` are the keys of the pulls whose manifest is new or
    changed (pages fetched now or by an interrupted run, or another filter); ``cached`` those whose manifest was
    already stored as is.
    """

    report_code: str
    meta: dict
    pulls: list[Pull] = field(default_factory=list)
    actors: list[Actor] = field(default_factory=list)
    manifests: dict[int, FetchManifest] = field(default_factory=dict)
    written: list[str] = field(default_factory=list)
    cached: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    points_spent: float | None = None


def _manifest(specs: Sequence[FetchSpec], truncated: Mapping[str, bool], carried: Sequence[str]) -> FetchManifest:
    return FetchManifest(
        specs=[
            ManifestEntry(**spec.model_dump(), truncated=bool(truncated.get(spec.key)) or spec.key in carried)
            for spec in specs
        ]
    )


def _replay_specs_of(
    cache: RawPageCache,
    pull: Pull,
    wanted: Sequence[FetchSpec],
    prior: FetchManifest | None,
    stored: bool,
) -> list[FetchSpec]:
    """
    The replay-only specs of one pull, out of ``wanted``. A pull with a manifest keeps exactly the ones it was fetched
    with, whatever the list says now; a stored pull without one takes only what is already cached; either way a loaded
    pull causes no new request.
    """
    if prior is not None:
        return [spec for spec in prior.fetch_specs() if spec.key in REPLAY_SPEC_KEYS]
    if stored:
        return [s for s in wanted if cache.is_complete(pull.report_code, pull.fight_id, s)]
    return list(wanted)


async def fetch_report(
    code: str,
    fight_ids: list[int] | None = None,
    *,
    cache: RawPageCache,
    store: EventStore,
    offline: bool = False,
    progress: ProgressFn | None = None,
    client: WarcraftLogsClient | None = None,
    defensive_spell_ids: Sequence[int] | None = None,
    enemy_cast_ids: Mapping[int, Sequence[int]] | None = None,
    refresh_meta: bool = False,
    offensive_spell_ids: Sequence[int] | None = None,
    token_provider: TokenProvider | None = None,
    write_manifests: bool = True,
    pull_concurrency: int | None = None,
    batch: bool = True,
    on_pulls: Callable[[Sequence[Pull]], None] | None = None,
    enemy_buffs: bool = True,
    on_points_spent: Callable[[float], None] | None = None,
    on_wcl_start: Callable[[], None] | None = None,
    control_spell_ids: Sequence[int] | None = None,
    movement_spell_ids: Sequence[int] | None = None,
    replay_auras: bool = True,
) -> FetchedReport:
    """
    Fetch the report metadata and the raw pages of the requested fights of ``code`` (all encounter fights when
    ``fight_ids`` is None). Writes nothing outside the raw page cache; ``store`` is only read.

    ``defensive_spell_ids`` and ``offensive_spell_ids`` filter the two Buffs fetches, one per cooldown file;
    ``enemy_cast_ids`` maps encounter_id -> ability IDs for the enemy-Casts filter; ``enemy_buffs=False`` leaves out
    the enemy Buffs request (``specs_for``). Offline, a pull whose cache lacks a spec in ``OFFLINE_OPTIONAL_SPEC_KEYS``
    (one added after it was fetched) is fetched and normalized without it, and so is a ``refresh_meta`` run's pull
    with no manifest. The small specs several pulls still need are fetched first, one request per spec across those pulls (``fetch_batches``); a failed batch falls
    back to per-pull requests. Then up to ``pull_concurrency`` pulls (default ``wcl_pull_concurrency``) are fetched
    at once. A failure in one pull is recorded in ``failed`` and the others go on. A cancellation (a
    ``BaseException`` that is not an ``Exception``, such as the queue's ``JobCancelled``) lets the running pulls
    reach their next page boundary, starts no new pull and is re-raised.

    Each pull that completes gets a manifest of the specs it was fetched with and their truncation flags, written to
    the cache with ``write_manifests`` unless the stored one is the same. A pull with no manifest yet that is already
    in the event store carries the store's ``truncated`` list over (it was fetched before manifests existed).

    ``refresh_meta`` refetches the report metadata and fetches no event page: the stored pulls' pages must be cached,
    with the specs of their manifest when they have one. Fights not stored yet fail. It cannot run ``offline``.

    ``token_provider`` makes every WCL request use a signed-in user's token and ``points_spent`` count the user's
    budget; the report metadata records that a user token fetched it. Without it ingest uses the app token.
    ``on_points_spent`` is called with the measured spend when the call ends, also when it raises (not on an asyncio
    cancellation), so a job can account for the points a failed or cancelled ingest spent. ``on_wcl_start`` is called
    once, just before the first WCL request (the meter's first read), so a job that fails without it knows it spent
    nothing; an offline call never calls it.

    ``batch=False`` fetches every spec per pull, with no cross-fight requests.

    ``control_spell_ids`` and ``movement_spell_ids`` filter the two replay-only requests, made for a pull that is not
    loaded yet. A pull loads without one that fails or is cut short. ``replay_auras=False`` (a live watch) makes
    neither and marks each newly loaded pull, for ``add_replay_auras`` to fill in later.

    ``on_pulls`` is called once with the pulls this call fetches, as soon as the report metadata names them and before
    any page is requested, so a job can describe its pulls (encounter, difficulty) while they load.
    """
    if refresh_meta and offline:
        raise ValueError("refresh_meta refetches report metadata from WCL and cannot run offline")
    cfg = EncounterConfig()
    async with contextlib.AsyncExitStack() as stack:
        if client is None and not offline:
            wcl = get_config().warcraftlogs
            client = await stack.enter_async_context(WarcraftLogsClient(wcl.client_id, wcl.client_secret))

        meter = _PointsMeter(client, token_provider, on_points_spent) if client and not offline else None
        if meter is not None:
            if on_wcl_start is not None:
                on_wcl_start()
            await meter.start()
            stack.push_async_exit(meter.stop)  # runs before the client it reads closes
        meta = await _report_meta(
            client, cache, code, offline=offline, refresh=refresh_meta, token_provider=token_provider
        )
        pulls, actors = parse_report_meta(code, meta)
        out = FetchedReport(report_code=code, meta=meta, actors=actors)

        wanted: list[Pull] = pulls
        failed: dict[str, str] = {}
        if fight_ids is not None:
            by_id = {p.fight_id: p for p in pulls}
            wanted = [by_id[i] for i in fight_ids if i in by_id]
            for i in fight_ids:
                if i not in by_id:
                    failed[f"{code}:{i}"] = "fight not found in report"

        if on_pulls is not None:
            on_pulls(wanted)

        stored = {p.fight_id for p in store.pulls(code)}
        if refresh_meta:
            for p in wanted:
                if fight_ids is not None and p.fight_id not in stored:
                    failed[p.pull_key] = "not ingested yet; a metadata refresh only updates stored pulls"
            wanted = [p for p in wanted if p.fight_id in stored]
        previous = {p.fight_id: cache.manifest(code, p.fight_id) for p in wanted}
        replay = replay_specs(control_spell_ids, movement_spell_ids) if replay_auras else []
        specs_by_fight: dict[int, list[FetchSpec]] = {}
        for p in wanted:
            prior = previous[p.fight_id]
            if refresh_meta and prior is not None:
                specs_by_fight[p.fight_id] = prior.fetch_specs()  # the pages it was fetched with
            else:
                specs = specs_for(
                    defensive_spell_ids,
                    (enemy_cast_ids or {}).get(p.encounter_id),
                    offensive_spell_ids,
                    enemy_buffs=enemy_buffs,
                )
                specs += _replay_specs_of(cache, p, replay, prior, p.fight_id in stored)
                if offline or refresh_meta:  # no page is requested: go on without a spec the cache lacks
                    specs = [
                        s
                        for s in specs
                        if s.key not in OFFLINE_OPTIONAL_SPEC_KEYS or cache.is_complete(code, p.fight_id, s)
                    ]
                specs_by_fight[p.fight_id] = specs

        batch_truncated: dict[int, set[str]] = {}
        if batch and client is not None and not offline and not refresh_meta:
            try:
                batch_truncated = await fetch_batches(
                    client, cache, code, wanted, specs_by_fight, token_provider=token_provider
                )
            except Exception as exc:  # noqa: BLE001 - one bad batch must never sink the report
                logger.warning("Batched fetch failed for %s, fetching per pull: %s", code, exc)

        slots = asyncio.Semaphore(max(1, pull_concurrency or cfg.wcl_pull_concurrency))
        stop = asyncio.Event()
        done: dict[int, tuple[FetchManifest, bool]] = {}
        errors: dict[int, str] = {}

        async def one(pull: Pull) -> None:
            async with slots:
                if stop.is_set():
                    return
                try:
                    specs = specs_by_fight[pull.fight_id]
                    # A metadata refresh never requests event pages: they come from the raw cache only.
                    flags = await fetch_pull(
                        client,
                        cache,
                        code,
                        pull,
                        specs,
                        offline=offline or refresh_meta,
                        progress=progress,
                        token_provider=token_provider,
                    )
                    in_batch = batch_truncated.get(pull.fight_id, set())
                    flags = {k: v or k in in_batch for k, v in flags.items()}
                    flags = drop_cut_short(cache, code, pull.fight_id, specs, flags)
                    prior = previous[pull.fight_id]
                    carried = store.truncated(pull.pull_key) if prior is None and pull.fight_id in stored else []
                    # A spec fetch_pull left out (an optional one WCL replay refused) is not in the manifest.
                    manifest = _manifest([s for s in specs if s.key in flags], flags, carried)
                    changed = manifest != prior
                    if write_manifests and not replay_auras and prior is None and pull.fight_id not in stored:
                        cache.mark_replay_pending(code, pull.fight_id)
                    if changed and write_manifests:
                        cache.write_manifest(code, pull.fight_id, manifest)
                    done[pull.fight_id] = (manifest, changed)
                except Exception as exc:  # noqa: BLE001 - one bad pull must not sink the report
                    logger.warning("Ingest failed for %s: %s", pull.pull_key, exc)
                    errors[pull.fight_id] = str(exc)
                except BaseException:
                    stop.set()  # a cancellation: start no further pull
                    raise

        outcomes = await asyncio.gather(*(one(p) for p in wanted), return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome

        for pull in wanted:
            if pull.fight_id in errors:
                failed[pull.pull_key] = errors[pull.fight_id]
            elif pull.fight_id in done:
                manifest, changed = done[pull.fight_id]
                out.pulls.append(pull)
                out.manifests[pull.fight_id] = manifest
                (out.written if changed else out.cached).append(pull.pull_key)
        out.failed = failed

    out.points_spent = meter.spent if meter is not None else None
    return out


# ---------------------------------------------------------------------------
# Fetch and normalize in one call
# ---------------------------------------------------------------------------


async def ingest_report(
    code: str,
    fight_ids: list[int] | None = None,
    *,
    store: EventStore,
    cache: RawPageCache,
    offline: bool = False,
    progress: ProgressFn | None = None,
    client: WarcraftLogsClient | None = None,
    defensive_spell_ids: Sequence[int] | None = None,
    enemy_cast_ids: Mapping[int, Sequence[int]] | None = None,
    refresh_meta: bool = False,
    offensive_spell_ids: Sequence[int] | None = None,
    token_provider: TokenProvider | None = None,
    enemy_buffs: bool = True,
    batch: bool = True,
    control_spell_ids: Sequence[int] | None = None,
    movement_spell_ids: Sequence[int] | None = None,
) -> IngestResult:
    """
    Fetch the requested fights of ``code`` (``fetch_report``, without writing manifests) and normalize each fetched
    pull into ``store`` (``normalize_pull_into_store``, in a worker thread), with the report's actors and abilities.
    The result's ``pulls`` are the pulls written and ``skipped`` those whose stored data already matched. A failure in
    one pull is recorded in ``failed`` and the rest continue.

    ``batch=False`` fetches every spec per pull (``fetch_report``). The jobs split this in two: the ingest job fetches,
    and a process job per pull normalizes from the manifest.
    """
    fetched = await fetch_report(
        code,
        fight_ids,
        cache=cache,
        store=store,
        offline=offline,
        progress=progress,
        client=client,
        defensive_spell_ids=defensive_spell_ids,
        enemy_cast_ids=enemy_cast_ids,
        refresh_meta=refresh_meta,
        offensive_spell_ids=offensive_spell_ids,
        token_provider=token_provider,
        write_manifests=False,
        enemy_buffs=enemy_buffs,
        batch=batch,
        control_spell_ids=control_spell_ids,
        movement_spell_ids=movement_spell_ids,
    )
    store.write_actors(code, fetched.actors)
    store.write_abilities(code, parse_abilities(fetched.meta))
    ingested: list[str] = []
    skipped: list[str] = []
    failed = dict(fetched.failed)
    for pull in fetched.pulls:
        key = pull.pull_key
        if progress:
            progress(key, "normalizing", 1.0)
        try:
            manifest = fetched.manifests[pull.fight_id]
            written = await asyncio.to_thread(normalize_pull_into_store, store, cache, pull, fetched.actors, manifest)
        except Exception as exc:  # noqa: BLE001 - one bad pull must not sink the report
            logger.warning("Normalize failed for %s: %s", key, exc)
            failed[key] = str(exc)
            continue
        (ingested if written else skipped).append(key)
    return IngestResult(
        report_code=code, pulls=ingested, skipped=skipped, failed=failed, points_spent=fetched.points_spent
    )


# ---------------------------------------------------------------------------
# Replay auras for pulls already loaded
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReplayGap:
    """A loaded pull that lacks a replay aura table: the kinds it lacks, and its fetch manifest if it has one."""

    pull: Pull
    kinds: tuple[str, ...]
    manifest: FetchManifest | None


@dataclass
class AddedReplayAuras:
    """What ``add_replay_auras`` did: the pull keys it wrote a table for, and the kinds each pull still lacks."""

    report_code: str
    added: list[str] = field(default_factory=list)
    missing: dict[str, list[str]] = field(default_factory=dict)
    points_spent: float | None = 0.0  # 0 when it sent no request, None when WCL's counter could not be read


def estimate_replay_points(pulls: int) -> float:
    """
    The WCL points ``add_replay_auras`` is expected to spend on ``pulls`` pulls, the two counter reads left out. A lone
    pull is two one-page requests (about 1.7 points each at most); several share one stream per request, about 4 points
    for a full batch of each (``docs/wcl/costs.md``).
    """
    if pulls <= 0:
        return 0.0
    if pulls == 1:
        return 3.5
    return 8.0 * math.ceil(pulls / EncounterConfig().wcl_batch_max_fights)


def replay_aura_gaps(
    code: str,
    fight_ids: Sequence[int] | None = None,
    *,
    cache: RawPageCache,
    store: EventStore,
    pending_only: bool = False,
) -> list[ReplayGap]:
    """
    The loaded pulls of ``code`` (among ``fight_ids``, else all) that lack a replay aura table, in fight order. Loaded
    means stored, or fetched and waiting for its process job. ``pending_only`` keeps the pulls a live watch's ingest
    marked. Reads the cache and the store only.
    """
    pulls = {p.fight_id: p for p in store.pulls(code)}
    if (meta := cache.report_meta(code)) is not None:
        for p in parse_report_meta(code, meta)[0]:
            if p.fight_id not in pulls and cache.manifest(code, p.fight_id) is not None:
                pulls[p.fight_id] = p
    gaps = []
    for fight in sorted(pulls if fight_ids is None else set(fight_ids) & pulls.keys()):
        if pending_only and not cache.is_replay_pending(code, fight):
            continue
        pull = pulls[fight]
        kinds = tuple(k for k in REPLAY_SPEC_KINDS.values() if not store.has_replay_auras(pull.pull_key, k))
        if kinds:
            gaps.append(ReplayGap(pull, kinds, cache.manifest(code, fight)))
    return gaps


async def add_replay_auras(
    code: str,
    fight_ids: Sequence[int] | None = None,
    *,
    cache: RawPageCache,
    store: EventStore,
    control_spell_ids: Sequence[int] | None,
    movement_spell_ids: Sequence[int] | None,
    client: WarcraftLogsClient | None = None,
    token_provider: TokenProvider | None = None,
    pending_only: bool = False,
    on_points_spent: Callable[[float], None] | None = None,
    on_wcl_start: Callable[[], None] | None = None,
) -> AddedReplayAuras:
    """
    Fetch only the two replay-only requests for the loaded pulls of ``code`` that lack them (``replay_aura_gaps``),
    batched across pulls, and write their tables. Events, positions, builds, ``pulls.json``, hashes and input
    fingerprints are not touched; a pull's fetch manifest, when it has one, gains the requests made. It never fetches
    report metadata, and with nothing to fetch it sends no request.

    Each call asks for a pull's missing tables once: a request that fails or is cut short leaves that kind missing,
    is listed in ``missing``, and is not tried again by this call. A pending mark is removed once its pull has been
    tried, so the automatic run (``pending_only``) never comes back to a pull that keeps failing.
    """
    current = {spec.key: spec for spec in replay_specs(control_spell_ids, movement_spell_ids)}
    gaps = replay_aura_gaps(code, fight_ids, cache=cache, store=store, pending_only=pending_only)
    specs_by_fight: dict[int, list[FetchSpec]] = {}
    for gap in gaps:
        fetched = {s.key: s for s in gap.manifest.fetch_specs()} if gap.manifest else {}
        specs_by_fight[gap.pull.fight_id] = [
            spec
            for key, kind in REPLAY_SPEC_KINDS.items()
            if kind in gap.kinds and (spec := fetched.get(key) or current.get(key)) is not None
        ]
    out = AddedReplayAuras(report_code=code)
    pulls = [gap.pull for gap in gaps if specs_by_fight[gap.pull.fight_id]]
    online = any(not cache.is_complete(code, p.fight_id, s) for p in pulls for s in specs_by_fight[p.fight_id])
    cfg = EncounterConfig()
    async with contextlib.AsyncExitStack() as stack:
        meter = None
        if online:
            if client is None:
                wcl = get_config().warcraftlogs
                client = await stack.enter_async_context(WarcraftLogsClient(wcl.client_id, wcl.client_secret))
            meter = _PointsMeter(client, token_provider, on_points_spent)
            if on_wcl_start is not None:
                on_wcl_start()
            await meter.start()
            stack.push_async_exit(meter.stop)
            try:
                batch_truncated = await fetch_batches(
                    client, cache, code, pulls, specs_by_fight, token_provider=token_provider
                )
            except Exception as exc:  # noqa: BLE001 - the per-pull requests below still run
                logger.warning("Batched fetch failed for %s, fetching per pull: %s", code, exc)
                batch_truncated = {}
        else:
            batch_truncated = {}

        slots = asyncio.Semaphore(max(1, cfg.wcl_pull_concurrency))

        async def one(gap: ReplayGap) -> None:
            pull, specs = gap.pull, specs_by_fight[gap.pull.fight_id]
            async with slots:
                try:
                    flags = await fetch_pull(client, cache, code, pull, specs, token_provider=token_provider)
                    in_batch = batch_truncated.get(pull.fight_id, set())
                    flags = {k: v or k in in_batch for k, v in flags.items()}
                    flags = drop_cut_short(cache, code, pull.fight_id, specs, flags)
                    got = [s for s in specs if s.key in flags]
                    if store_replay_auras(store, cache, pull, got):
                        out.added.append(pull.pull_key)
                    # Re-read: only an existing manifest is extended. One naming these requests alone would have the
                    # process job normalize a pull from nothing.
                    manifest = cache.manifest(code, pull.fight_id)
                    if manifest is not None:
                        named = {entry.key for entry in manifest.specs}
                        new = [ManifestEntry(**s.model_dump()) for s in got if s.key not in named]
                        if new:
                            cache.write_manifest(
                                code, pull.fight_id, manifest.model_copy(update={"specs": [*manifest.specs, *new]})
                            )
                except Exception as exc:  # noqa: BLE001 - one bad pull must not sink the others
                    logger.warning("Could not add the replay auras of %s: %s", pull.pull_key, exc)
                left = [k for k in gap.kinds if not store.has_replay_auras(pull.pull_key, k)]
                if left:
                    out.missing[pull.pull_key] = left
                cache.clear_replay_pending(code, pull.fight_id)

        tries = (one(gap) for gap in gaps if specs_by_fight[gap.pull.fight_id])
        outcomes = await asyncio.gather(*tries, return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException):  # a cancellation: the marks of the pulls not tried stay
                raise outcome

    # A mark left on a pull that has both tables by now has nothing to wait for.
    for fight in fight_ids or []:
        if cache.is_replay_pending(code, fight) and all(
            store.has_replay_auras(f"{code}:{fight}", kind) for kind in REPLAY_SPEC_KINDS.values()
        ):
            cache.clear_replay_pending(code, fight)
    out.added.sort()
    if meter is not None:
        out.points_spent = meter.spent
    return out


__all__ = [
    "AddedReplayAuras",
    "FetchedReport",
    "ReplayGap",
    "add_replay_auras",
    "estimate_replay_points",
    "fetch_report",
    "ingest_report",
    "replay_aura_gaps",
]
