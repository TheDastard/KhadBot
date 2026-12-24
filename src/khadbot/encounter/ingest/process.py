"""
encounter/ingest/process.py

The per-pull half of ingest: a pull's fetched raw pages normalized into the event store. The ingest job only
fetches (``pipeline.fetch_report``); the process job calls ``process_pull_events`` before it builds records, and the
in-process ``ingest_report`` calls ``normalize_pull_into_store`` right after fetching.

``normalize_pull_into_store`` is the one place that reads a pull's pages, normalizes them, compares the result with
the stored events and writes it. A pull whose input fingerprint (``fetch.input_fingerprint``: normalize version,
pull metadata, actors, and each spec's page names and sizes) and metadata match the stored ones is skipped before any
page is read (unless it lacks a current facing table); otherwise one whose events, positions and builds hashes and metadata all match is left alone (only a
missing or stale fingerprint or facing table is recorded), so running it twice writes nothing. It normalizes exactly
the specs in the fetch manifest it is given, never specs derived from the authored files, which may have changed since
the fetch. The players' builds come from the manifest's ``CombatantInfo`` pages; a manifest without that spec stores
none.

``add_facing`` gives an already stored pull its facing table from its cached pages. It writes that table and nothing
else of the pull, whatever its other hashes say, so no records or cached review go stale; it takes no WCL client.
``normalize_pull_into_store`` does the same for a pull it otherwise skips. ``scripts/data/add_facing.py`` runs it over
every stored pull.

The replay-only specs a manifest names (``replay_auras.REPLAY_SPEC_KEYS``) become tables of their own
(``store_replay_auras``), written once per pull and kind, outside every hash and the input fingerprint.

``process_pull_events`` adds what a process job meets in a cache it did not fill itself: raw pages that expired
(hosted mode keeps ``raw/`` for 14 days) or a pull fetched before manifests existed. With stored events those are
final; with neither raw pages nor events the pull cannot be processed (``PullNotFetchedError``).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from enum import StrEnum

from khadbot.encounter.ingest.fetch import RawPageCache, input_fingerprint
from khadbot.encounter.ingest.normalize import (
    BUILDS_SPEC_KEY,
    events_hash,
    normalize_builds,
    normalize_facing,
    normalize_pull_with_positions,
    parse_abilities,
    parse_report_meta,
)
from khadbot.encounter.ingest.replay_auras import REPLAY_SPEC_KEYS, REPLAY_SPEC_KINDS, replay_aura_table
from khadbot.encounter.models import Actor, FetchManifest, FetchSpec, Pull
from khadbot.encounter.store import FACING_VERSION, EventStore, builds_hash, facing_hash, positions_hash, split_pull_key

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Outcomes and errors
# ---------------------------------------------------------------------------


class EventsOutcome(StrEnum):
    """What processing did to a pull's stored events."""

    WRITTEN = "written"  # normalized and stored: new, or changed
    UNCHANGED = "unchanged"  # normalized; the stored events, positions, builds and metadata already matched
    KEPT = "kept"  # no fetched pages to normalize (expired, or fetched before manifests); stored events are final


class FacingOutcome(StrEnum):
    """What ``add_facing`` did to a stored pull's facing table."""

    WRITTEN = "written"  # worked out from the cached pages and stored
    CURRENT = "current"  # already stored by this FACING_VERSION; no page read
    NO_PAGES = "no_pages"  # no manifest or incomplete pages (expired); any stored table is kept


class PullNotFetchedError(KeyError):
    """A pull has neither complete raw pages with a fetch manifest nor stored events, so there is nothing to process."""

    def __init__(self, pull_key: str) -> None:
        super().__init__(
            f"{pull_key} has neither fetched raw pages nor stored events; ingest the report again "
            "(raw pages expire after 14 days in hosted mode)."
        )
        self.pull_key = pull_key

    def __str__(self) -> str:  # KeyError's own str() quotes the message
        return str(self.args[0])


# ---------------------------------------------------------------------------
# Replay-only auras
# ---------------------------------------------------------------------------


def _review_specs(manifest: FetchManifest) -> list[FetchSpec]:
    """
    The manifest's specs that events, positions, builds and facings are made from: all but the replay-only ones, whose
    missing pages so never hold a pull, or its facings, back.
    """
    return [spec for spec in manifest.fetch_specs() if spec.key not in REPLAY_SPEC_KEYS]


def store_replay_auras(store: EventStore, cache: RawPageCache, pull: Pull, specs: Sequence[FetchSpec]) -> list[str]:
    """
    Write the table of each replay-only spec in ``specs`` whose pages are complete and that the pull has no table for
    yet. Returns the kinds written.
    """
    written = []
    for spec in specs:
        kind = REPLAY_SPEC_KINDS.get(spec.key)
        if kind is None or store.has_replay_auras(pull.pull_key, kind):
            continue
        if not cache.is_complete(pull.report_code, pull.fight_id, spec):
            continue
        table = replay_aura_table(cache.pages(pull.report_code, pull.fight_id, spec), pull.start_ms)
        store.write_replay_auras(pull.pull_key, kind, table)
        written.append(kind)
    return written


# ---------------------------------------------------------------------------
# Normalize one pull
# ---------------------------------------------------------------------------


def normalize_pull_into_store(
    store: EventStore, cache: RawPageCache, pull: Pull, actors: list[Actor], manifest: FetchManifest
) -> bool:
    """
    Read the pages ``manifest`` names, normalize them and store the pull unless it is unchanged. Returns True when it
    wrote the pull; False when the input fingerprint matched (no page read, unless the pull lacks a current facing
    table) or the normalized events, positions, builds and metadata matched the stored ones (then only a missing or stale
    fingerprint or facing table is recorded). ``truncated`` comes from the manifest.
    """
    code, key = pull.report_code, pull.pull_key
    store_replay_auras(store, cache, pull, manifest.fetch_specs())
    specs = _review_specs(manifest)
    record = store.stored_pull(key)
    stored = record.pull if record is not None else None
    # Unchanged inputs skip the pull before any page is read.
    fingerprint = input_fingerprint(cache, pull, specs, actors)
    if fingerprint is not None and fingerprint == store.input_fingerprint(key) and stored == pull:
        add_facing(store, cache, key, manifest)
        return False
    pages = {spec.key: cache.pages(code, pull.fight_id, spec) for spec in specs}
    df, positions = normalize_pull_with_positions(pull, actors, pages)
    new_hash = events_hash(df)
    pos_hash = positions_hash(positions)
    builds = normalize_builds(pages[BUILDS_SPEC_KEY]) if BUILDS_SPEC_KEY in pages else None
    b_hash = builds_hash(builds) if builds is not None else None
    facing = normalize_facing(pages, actors, pull.start_ms)
    # Pull metadata can change without the events (a field added to the report query), a pull stored before
    # positions were kept has no positions_hash, and builds come from a spec of their own, so all four must match.
    if (
        store.events_hash(key) == new_hash
        and store.positions_hash(key) == pos_hash
        and store.builds_hash(key) == b_hash
        and stored == pull
    ):
        if fingerprint is not None and store.input_fingerprint(key) != fingerprint:
            store.set_input_fingerprint(key, fingerprint)
        if record is None or (record.facing_hash, record.facing_version) != (facing_hash(facing), FACING_VERSION):
            store.set_facing(key, facing)
        return False
    store.write_pull(
        pull,
        df,
        new_hash,
        manifest.truncated(),
        positions,
        input_fingerprint=fingerprint,
        positions_hash=pos_hash,
        builds=builds,
        builds_hash=b_hash,
        facing=facing,
    )
    return True


def add_facing(
    store: EventStore, cache: RawPageCache, pull_key: str, manifest: FetchManifest | None = None
) -> FacingOutcome:
    """
    Store a stored pull's facing table from the pages its fetch manifest names (``manifest``, default the cached one),
    unless it has a current one. The events, positions, builds, fingerprint and every hash of theirs stay as they are.

    Raises:
        KeyError: The pull is not stored.
    """
    record = store.stored_pull(pull_key)
    if record is None:
        raise KeyError(f"pull {pull_key} is not stored")
    if record.facing_hash is not None and record.facing_version == FACING_VERSION:
        return FacingOutcome.CURRENT
    code, fight = split_pull_key(pull_key)
    manifest = manifest or cache.manifest(code, fight)
    specs = _review_specs(manifest) if manifest is not None else []
    if not specs or not all(cache.is_complete(code, fight, spec) for spec in specs):
        return FacingOutcome.NO_PAGES
    pages = {spec.key: cache.pages(code, fight, spec) for spec in specs}
    if not all(pages.values()):  # a fetched spec has at least one page, so these are expiring
        return FacingOutcome.NO_PAGES
    store.set_facing(pull_key, normalize_facing(pages, store.actors(code), record.pull.start_ms))
    return FacingOutcome.WRITTEN


def process_pull_events(store: EventStore, cache: RawPageCache, pull_key: str) -> EventsOutcome:
    """
    Bring a pull's stored events up to date with its fetched raw pages, for the process job.

    The pages are the ones its fetch manifest names, and the pull and actors come from the cached ``report.json``
    (so a metadata refresh reaches the stored pull). The report's actors and abilities are rewritten only when they
    differ from the stored ones. Without a manifest, ``report.json`` or a complete spec, stored events are kept as
    final (``KEPT``).

    Raises:
        PullNotFetchedError: Nothing to normalize and no stored events.
    """
    code, fight = split_pull_key(pull_key)
    manifest = cache.manifest(code, fight)
    meta = cache.report_meta(code) if manifest is not None else None
    pull: Pull | None = None
    actors: list[Actor] = []
    if manifest is not None and meta is not None:
        pulls, actors = parse_report_meta(code, meta)
        pull = next((p for p in pulls if p.fight_id == fight), None)
    if (
        manifest is None
        or meta is None
        or pull is None
        or not all(cache.is_complete(code, fight, spec) for spec in _review_specs(manifest))
    ):
        if store.events_hash(pull_key) is not None:
            logger.info("No fetched pages to normalize for %s; keeping its stored events", pull_key)
            return EventsOutcome.KEPT
        raise PullNotFetchedError(pull_key)
    assert meta is not None and manifest is not None  # narrowed above
    if store.actors(code) != actors:
        store.write_actors(code, actors)
    abilities = parse_abilities(meta)
    if store.abilities(code) != abilities:
        store.write_abilities(code, abilities)
    written = normalize_pull_into_store(store, cache, pull, actors, manifest)
    return EventsOutcome.WRITTEN if written else EventsOutcome.UNCHANGED


__all__ = [
    "EventsOutcome",
    "FacingOutcome",
    "PullNotFetchedError",
    "add_facing",
    "normalize_pull_into_store",
    "process_pull_events",
    "store_replay_auras",
]
