"""
scripts/data/add_builds.py

Add the players' builds (spec, talents, set pieces) to pulls stored without them. Loading a report again would
fetch every request added since it was loaded; this fetches the builds alone.

It writes only the builds and their hash: events and positions are not touched and nothing is normalized again. Stored
reviews of these pulls go out of date, because the builds are part of what a review reads.

This script SPENDS WCL POINTS, on the app's own token (so the reports must be public), unless every pull's rows are
cached. It lists the pulls and the requests and waits for a typed ``yes`` unless ``--yes`` is given; ``--dry-run`` sends
nothing. It reads WCL's counter around each report and stops before one that could pass ``--max-points``. It takes no
share of the hosted job queue's point budget. It reads and writes the configured stores (the data directory, or the
bucket in hosted mode). Needs WARCRAFTLOGS_CLIENT_ID and WARCRAFTLOGS_CLIENT_SECRET (environment or nearest ``.env``).

    uv run python scripts/data/add_builds.py --dry-run
    uv run python scripts/data/add_builds.py --max-points 200 [--report <report code>]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence

from dotenv import find_dotenv, load_dotenv

from khadbot import wiring
from khadbot.config import get_config
from khadbot.encounter.ingest.add_builds import add_builds, builds_requests, pulls_without_builds
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import EventStore
from khadbot.wcl.client import WarcraftLogsClient

# What one request is taken to cost until the run has measured more.
POINTS_PER_REQUEST = 5.0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--report", action="append", help="report code, repeatable; every stored report by default")
    parser.add_argument("--max-points", type=float, default=0.0, help="the most WCL points to spend (default 0)")
    parser.add_argument("--dry-run", action="store_true", help="list the pulls and requests; send nothing")
    parser.add_argument("--yes", action="store_true", help="skip the typed confirmation")
    return parser.parse_args(argv)


async def run(
    args: argparse.Namespace,
    cache: RawPageCache,
    store: EventStore,
    *,
    client: WarcraftLogsClient | None = None,
    ask: Callable[[str], str] = input,
    echo: Callable[[str], None] = print,
) -> int:
    """List what lacks builds and, once confirmed, fetch and store them. Returns the exit status."""
    todo = {code: pulls for code in args.report or store.reports() if (pulls := pulls_without_builds(code, store))}
    if not todo:
        echo("No stored pull lacks builds.")
        return 0
    requests = {code: builds_requests(code, pulls, cache) for code, pulls in todo.items()}
    for code, pulls in todo.items():
        echo(f"{code}: {len(pulls)} pulls without builds, {requests[code]} requests")
    total = sum(requests.values())
    echo(f"{sum(map(len, todo.values()))} pulls, {total} requests; at most {args.max_points:g} WCL points.")
    if args.dry_run:
        return 0
    if total and not args.yes and ask("Type yes to go on: ").strip() != "yes":
        echo("Stopped.")
        return 1
    if total and client is None:
        wcl = get_config().warcraftlogs
        async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as own:
            return await _load(args.max_points, todo, requests, cache, store, own, echo)
    return await _load(args.max_points, todo, requests, cache, store, client, echo)


async def _load(max_points, todo, requests, cache, store, client, echo) -> int:
    spent, per_request, incomplete = 0.0, POINTS_PER_REQUEST, False
    before = await _counter(client) if any(requests.values()) else 0.0
    for code, pulls in todo.items():
        # One request more than counted, for reading the counter.
        if requests[code] and spent + per_request * (requests[code] + 1) > max_points:
            echo(f"{code}: left out, it could pass {max_points:g} points ({spent:g} spent)")
            incomplete = True
            continue
        out = await add_builds(code, pulls, cache=cache, store=store, client=client)
        cost = 0.0
        if requests[code]:
            after = await _counter(client)
            # The counter starts again every hour; then count what the report could have cost.
            cost = after - before if after >= before else max(after, per_request * (requests[code] + 1))
            before = after
            per_request = max(per_request, cost / requests[code])
            spent += cost
        echo(f"{code}: builds added to {len(out.added)} of {len(pulls)} pulls, {cost:g} points ({spent:g} in all)")
        for key, why in out.missing.items():
            echo(f"  {key} still has none: {why}")
        incomplete = incomplete or bool(out.missing)
    return 1 if incomplete else 0


async def _counter(client: WarcraftLogsClient) -> float:
    return float((await client.rate_limit())["pointsSpentThisHour"])


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    load_dotenv(find_dotenv(usecwd=True))
    return asyncio.run(run(args, wiring.raw_cache(), wiring.event_store()))


if __name__ == "__main__":
    sys.exit(main())
