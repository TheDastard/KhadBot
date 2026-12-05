"""
scripts/data/record_wcl_fixture.py

Record the raw WCL pages of a report's pulls into a fixture directory, in the shape production ingest asks for, so
WCL replay can answer a stock worker's ingest from it (``docs/wcl/replay.md``).

Needs WARCRAFTLOGS_CLIENT_ID / WARCRAFTLOGS_CLIENT_SECRET in the environment (or .env) for a live run.

    uv run python scripts/data/record_wcl_fixture.py <code> --fights 10,15 --out tests/fixtures/encounter/wcl --dry-run
    uv run python scripts/data/record_wcl_fixture.py <code> --fights 10,15 --out tests/fixtures/encounter/wcl --batch

Filters are the ones ingest jobs use: the cooldown registries and every authored encounter file. ``--defensive-ids``,
``--offensive-ids`` and ``--encounter-ids`` replace one of them each (a synthetic or hand-picked recording).

What it records, skipping whatever ``--out`` already holds, so a rerun or a recording added beside older ones costs
only what is missing:

- every spec of every pull, per pull (``fetch_pull``): what a one-pull ingest requests;
- with ``--batch``, one stream per batched spec and filter across the pulls (``fetch_batch``), kept under
  ``<code>/batch/`` instead of being split and deleted as ingest does: what an ingest of exactly those pulls
  requests. The per-pull pages are recorded first, so no pull's own entry is ever written from a stream.

This script SPENDS WCL POINTS. It prints the plan and its estimate (``--dry-run`` stops there, offline) and waits for
a typed ``yes`` before any request, unless ``--yes`` is given.

The output is a RawPageCache rooted at --out, so it can be used directly for offline ingest.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from khadbot.config import EncounterConfig, get_config
from khadbot.encounter.config_files import fetch_filter_inputs, load_all_encounters, load_cooldowns
from khadbot.encounter.ingest.fetch import (
    BATCHED_SPEC_KEYS,
    RawPageCache,
    fetch_batch,
    fetch_pull,
    filter_hash,
    specs_for,
)
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.ingest.pipeline import _report_meta
from khadbot.encounter.models import FetchSpec, Pull
from khadbot.wcl.client import WarcraftLogsClient

# ---------------------------------------------------------------------------
# The recording cache
# ---------------------------------------------------------------------------


class RecordingCache(RawPageCache):
    """A raw page cache that keeps batch streams: ingest deletes one once it is split, a recording keeps it."""

    def delete_batch(self, code: str, spec: FetchSpec, fight_ids: Sequence[int]) -> None:
        return None


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Stream:
    """One batch stream: a batched spec and filter across several pulls."""

    spec: FetchSpec
    pulls: tuple[Pull, ...]

    @property
    def fights(self) -> list[int]:
        return sorted(p.fight_id for p in self.pulls)


@dataclass
class Plan:
    """What a recording requests: per pull, the specs ``--out`` lacks, and the batch streams it lacks."""

    code: str
    pulls: list[Pull]
    specs: dict[int, list[FetchSpec]]
    missing: dict[int, list[FetchSpec]] = field(default_factory=dict)
    streams: list[Stream] = field(default_factory=list)
    missing_streams: list[Stream] = field(default_factory=list)

    @property
    def requests(self) -> int:
        """The least number of requests left; a spec or stream with more than one page takes one per page."""
        return sum(len(s) for s in self.missing.values()) + len(self.missing_streams)

    def lines(self) -> list[str]:
        out: list[str] = []
        for pull in self.pulls:
            missing = self.missing.get(pull.fight_id, [])
            length = (pull.end_ms - pull.start_ms) / 1000
            out.append(f"{pull.pull_key} ({pull.encounter_name}, {length:.0f} s): {len(missing)} specs to record")
            out.extend(f"  {_describe(s)}" for s in missing)
        for stream in self.streams:
            state = "to record" if stream in self.missing_streams else "recorded"
            out.append(f"batch {_describe(stream.spec)} fights {stream.fights}: {state}")
        out.append(
            f"at least {self.requests} requests, about 1 point each (a one-page request costs about 1, "
            "docs/wcl/costs.md); a spec with more pages costs about 1 per page"
        )
        return out


def _describe(spec: FetchSpec) -> str:
    return f"{spec.key} [{filter_hash(spec.filter_expression)}]"


def _recorded(cache: RawPageCache, code: str, fight: int, spec: FetchSpec) -> bool:
    if cache.is_complete(code, fight, spec):
        return True
    pages = cache.pages(code, fight, spec)
    return bool(pages) and pages[-1].get("nextPageTimestamp") is None


def configured_filters() -> dict[str, Any]:
    """The fetch filters ingest jobs use: the cooldown registries and every authored encounter file."""
    return fetch_filter_inputs(
        load_cooldowns("defensive"),
        load_cooldowns("offensive"),
        load_all_encounters(),
        utility=load_cooldowns("utility"),
    )


def plan_recording(
    cache: RawPageCache,
    code: str,
    meta: dict,
    fights: list[int] | None,
    filters: dict[str, Any],
    *,
    batch: bool,
    max_fights: int,
) -> Plan:
    """
    The recording of ``fights`` (every encounter pull when None) with ``filters``, against what ``cache`` holds.

    Batch streams group the batched specs by key and filter and chunk the pulls by fight ID, as ``fetch_batches``
    does, so a stream recorded here is the one an ingest of the same pulls asks for.

    Raises:
        ValueError: A requested fight is not an encounter pull of the report.
    """
    pulls, _ = parse_report_meta(code, meta)
    if fights is not None:
        by_id = {p.fight_id: p for p in pulls}
        unknown = [f for f in fights if f not in by_id]
        if unknown:
            raise ValueError(f"{code} has no encounter pull {unknown[0]}")
        pulls = [by_id[f] for f in sorted(set(fights))]
    enemy_cast_ids = filters.get("enemy_cast_ids") or {}
    specs = {
        p.fight_id: specs_for(
            filters.get("defensive_spell_ids"),
            enemy_cast_ids.get(p.encounter_id),
            filters.get("offensive_spell_ids"),
        )
        for p in pulls
    }
    plan = Plan(code, pulls, specs)
    for pull in pulls:
        missing = [s for s in specs[pull.fight_id] if not _recorded(cache, code, pull.fight_id, s)]
        if missing:
            plan.missing[pull.fight_id] = missing
    if batch:
        groups: dict[tuple[str, str | None], tuple[FetchSpec, list[Pull]]] = {}
        for pull in pulls:
            for spec in specs[pull.fight_id]:
                if spec.key in BATCHED_SPEC_KEYS:
                    groups.setdefault((spec.key, spec.filter_expression), (spec, []))[1].append(pull)
        size = max(1, max_fights)
        for spec, group in groups.values():
            ordered = sorted(group, key=lambda p: p.fight_id)
            for i in range(0, len(ordered), size):
                chunk = tuple(ordered[i : i + size])
                if len(chunk) < 2:
                    continue
                stream = Stream(spec, chunk)
                plan.streams.append(stream)
                if not cache.is_batch_complete(code, spec, stream.fights):
                    plan.missing_streams.append(stream)
    return plan


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------


async def record(
    client: WarcraftLogsClient, cache: RecordingCache, plan: Plan, *, echo: Callable[[str], None] = print
) -> None:
    """
    Record ``plan``: every pull's specs per pull, then the batch streams, which are kept under ``batch/``.

    Raises:
        WarcraftLogsAPIError: A request failed after its retries; what was recorded before it stays recorded.
    """
    cfg = EncounterConfig()
    for pull in plan.pulls:
        if not plan.missing.get(pull.fight_id):
            continue
        echo(f"recording {pull.pull_key}")
        truncated = await fetch_pull(client, cache, plan.code, pull, plan.specs[pull.fight_id])
        for key, flag in truncated.items():
            if flag:
                echo(f"  WARNING: {key} truncated")
    for stream in plan.missing_streams:
        echo(f"recording batch {_describe(stream.spec)} fights {stream.fights}")
        flags = await fetch_batch(
            client, cache, plan.code, stream.pulls, stream.spec, cfg=cfg, max_retries=cfg.wcl_max_retries
        )
        if any(flags.values()):
            echo(f"  WARNING: stream stalled; truncated fights {sorted(f for f, t in flags.items() if t)}")


async def points_spent(client: WarcraftLogsClient) -> float | None:
    """``pointsSpentThisHour`` from ``rateLimitData`` (the read itself costs 1 point); None when it can't be read."""
    try:
        return float((await client.rate_limit())["pointsSpentThisHour"])
    except Exception:  # noqa: BLE001 - reporting the cost must never lose a recording
        return None


def points_line(before: float | None, after: float | None) -> str:
    """
    The recording's points, from counter reads taken before and after it. A read shows the count before its own
    point (``docs/wcl/probes.md``), so the recording cost ``after - before - 1``; a reset in between makes it wrong.
    """
    if before is None or after is None:
        return "points spent: unknown (rateLimitData could not be read)"
    return f"points spent: {after - before - 1:g} (counter {before:g} -> {after:g}; a reset in between voids this)"


def confirm(question: str) -> bool:
    """Wait for a typed ``yes``. No input available (a closed pipe) counts as no."""
    try:
        answer = input(f"{question} Type 'yes' to run: ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _ids(text: str | None) -> list[int] | None:
    return [int(p) for p in text.split(",") if p.strip()] if text else None


def filters_from_args(args: argparse.Namespace) -> dict[str, Any]:
    """The configured filters, with each ID flag given replacing its own."""
    filters = configured_filters()
    if (ids := _ids(args.defensive_ids)) is not None:
        filters["defensive_spell_ids"] = ids
    if (ids := _ids(args.offensive_ids)) is not None:
        filters["offensive_spell_ids"] = ids
    if (ids := _ids(args.encounter_ids)) is not None:
        filters["enemy_cast_ids"] = EveryEncounter(ids)
    return filters


class EveryEncounter(dict):
    """An ``enemy_cast_ids`` mapping that gives every encounter the same ability IDs (``--encounter-ids``)."""

    def __init__(self, ids: list[int]) -> None:
        super().__init__()
        self.ids = ids

    def get(self, key: Any, default: Any = None) -> list[int]:
        return self.ids


async def run(args: argparse.Namespace) -> int:
    cache = RecordingCache(args.out)
    filters = filters_from_args(args)
    max_fights = EncounterConfig().wcl_batch_max_fights
    meta = cache.report_meta(args.code)
    if meta is not None:
        plan = plan_recording(
            cache, args.code, meta, _ids(args.fights), filters, batch=args.batch, max_fights=max_fights
        )
        for line in plan.lines():
            print(line)
        if args.dry_run or plan.requests == 0:
            return 0
    elif args.dry_run:
        print(f"{args.code}/report.json is not under {args.out}: a live run fetches it first (1 request).")
        return 1
    question = "Record these from WCL?" if meta is not None else f"Fetch {args.code}'s metadata (1 request)?"
    if not args.yes and not confirm(question):
        return 1
    wcl = get_config().warcraftlogs
    async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as client:
        if meta is None:
            meta = await _report_meta(client, cache, args.code, offline=False)
            plan = plan_recording(
                cache, args.code, meta, _ids(args.fights), filters, batch=args.batch, max_fights=max_fights
            )
            for line in plan.lines():
                print(line)
            if plan.requests == 0 or (not args.yes and not confirm("Record these from WCL?")):
                return 0
        before = await points_spent(client)
        try:
            await record(client, cache, plan)
        finally:
            after = await points_spent(client)
            print(points_line(before, after))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("code")
    parser.add_argument("--fights", help="Comma-separated fight IDs (default: every encounter pull)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--batch", action="store_true", help="Also record the batch streams across the pulls")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and stop; makes no request")
    parser.add_argument("--yes", action="store_true", help="Record without asking")
    parser.add_argument("--defensive-ids", help="Replace the defensive Buffs filter's spell IDs")
    parser.add_argument("--offensive-ids", help="Replace the offensive Buffs filter's spell IDs")
    parser.add_argument("--encounter-ids", help="Replace every encounter's enemy Casts filter with these ability IDs")
    args = parser.parse_args()
    load_dotenv()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
