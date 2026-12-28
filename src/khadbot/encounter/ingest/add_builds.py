"""
encounter/ingest/add_builds.py

Players' builds for pulls stored without them (loaded before ``CombatantInfo`` was fetched). Only that request is made,
one stream for up to ``wcl_batch_max_fights`` pulls, and only the builds, their hash and the pull's fetch manifest are
written: events, positions and facings stay as they are. ``builds_hash`` is part of every review's cache key, so a
stored review of such a pull goes out of date.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from khadbot.config import EncounterConfig
from khadbot.encounter.ingest.fetch import RawPageCache, fetch_batch, fetch_pull, input_fingerprint
from khadbot.encounter.ingest.normalize import BUILDS_SPEC_KEY, normalize_builds
from khadbot.encounter.models import FetchSpec, ManifestEntry, Pull
from khadbot.encounter.store import EventStore
from khadbot.wcl.client import WarcraftLogsClient

logger = logging.getLogger(__name__)

BUILDS_SPEC = FetchSpec(data_type=BUILDS_SPEC_KEY)


@dataclass
class AddedBuilds:
    """What ``add_builds`` did: the pull keys it wrote builds for, and why each other pull still has none."""

    report_code: str
    added: list[str] = field(default_factory=list)
    missing: dict[str, str] = field(default_factory=dict)


def pulls_without_builds(code: str, store: EventStore) -> list[Pull]:
    """The report's stored pulls that have no builds, in fight order."""
    return [s.pull for _, s in sorted(store.stored_pulls(code).items()) if s.builds_hash is None]


def builds_requests(code: str, pulls: Sequence[Pull], cache: RawPageCache) -> int:
    """How many requests ``add_builds`` sends for ``pulls`` when each stream is one page: none for a cached pull."""
    open_ = [p for p in pulls if not cache.is_complete(code, p.fight_id, BUILDS_SPEC)]
    return math.ceil(len(open_) / max(1, EncounterConfig().wcl_batch_max_fights))


async def add_builds(
    code: str, pulls: Sequence[Pull], *, cache: RawPageCache, store: EventStore, client: WarcraftLogsClient | None
) -> AddedBuilds:
    """
    Fetch (unless cached) and store the builds of ``pulls``, stored pulls of ``code`` without them. A stream that fails
    is not split into a request per pull, which would multiply its cost: its pulls are listed in ``missing``, as is a
    pull whose rows were cut short or name no player.
    """
    out = AddedBuilds(report_code=code)
    cfg = EncounterConfig()
    open_ = [p for p in pulls if not cache.is_complete(code, p.fight_id, BUILDS_SPEC)]
    size = max(1, cfg.wcl_batch_max_fights)
    for i in range(0, len(open_), size):
        chunk = open_[i : i + size]
        try:
            if client is None:
                raise RuntimeError("no WarcraftLogs client to fetch with")
            if len(chunk) == 1:
                await fetch_pull(client, cache, code, chunk[0], [BUILDS_SPEC])
            else:
                await fetch_batch(client, cache, code, chunk, BUILDS_SPEC, cfg=cfg, max_retries=cfg.wcl_max_retries)
        except Exception as exc:  # noqa: BLE001 - one bad stream must not sink the others
            logger.warning("Could not fetch the builds of %s, %d pulls: %s", code, len(chunk), exc)
            out.missing |= {p.pull_key: str(exc) for p in chunk}
    for pull in pulls:
        if pull.pull_key in out.missing:
            continue
        if why := _store_builds(store, cache, pull):
            out.missing[pull.pull_key] = why
        else:
            out.added.append(pull.pull_key)
    return out


def _store_builds(store: EventStore, cache: RawPageCache, pull: Pull) -> str | None:
    """Store one pull's builds from its cached pages; returns why not, when it has none to store."""
    code, fight = pull.report_code, pull.fight_id
    builds = normalize_builds(cache.pages(code, fight, BUILDS_SPEC))
    if cache.completion(code, fight, BUILDS_SPEC) is not False or not builds:
        cache.discard(code, fight, BUILDS_SPEC)
        return "the log names no player's build" if not builds else "the rows were cut short"
    # Only an existing manifest is extended: one naming this request alone would have the process job normalize a pull
    # from nothing. A current fingerprint moves along, so that job still finds nothing to do.
    manifest = cache.manifest(code, fight)
    fingerprint = None
    if manifest is not None and BUILDS_SPEC_KEY not in {entry.key for entry in manifest.specs}:
        actors = store.actors(code)
        old = input_fingerprint(cache, pull, manifest.fetch_specs(), actors)
        manifest = manifest.model_copy(update={"specs": [*manifest.specs, ManifestEntry(**BUILDS_SPEC.model_dump())]})
        cache.write_manifest(code, fight, manifest)
        if old is not None and old == store.input_fingerprint(pull.pull_key):
            fingerprint = input_fingerprint(cache, pull, manifest.fetch_specs(), actors)
    store.set_builds(pull.pull_key, builds)
    if fingerprint is not None:
        store.set_input_fingerprint(pull.pull_key, fingerprint)
    return None


__all__ = ["BUILDS_SPEC", "AddedBuilds", "add_builds", "builds_requests", "pulls_without_builds"]
