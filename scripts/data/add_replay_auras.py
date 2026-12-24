"""
scripts/data/add_replay_auras.py

Add the replay's aura tables (crowd control on enemies, movement buffs on players) to pulls already loaded without
them. Loading a pull never does this on its own.

It fetches only those two requests, batched across pulls, and writes only their tables (and the two entries in a pull's
fetch manifest, when it has one). Events, positions, builds, hashes and stored reviews are not touched, and nothing is
normalized again. A kind whose request fails or is cut short stays missing; running the script again asks again.

This script SPENDS WCL POINTS, on the app's own token (so the report must be public). It lists the pulls, prints an
estimate and waits for a typed ``yes`` unless ``--yes`` is given. ``--dry-run`` lists and estimates and sends nothing.
It takes no share of the hosted job queue's point budget. It reads and writes the configured stores (the data
directory, or the bucket in hosted mode). Needs WARCRAFTLOGS_CLIENT_ID and WARCRAFTLOGS_CLIENT_SECRET (environment or
nearest ``.env``).

    uv run python scripts/data/add_replay_auras.py --report <report code> --dry-run
    uv run python scripts/data/add_replay_auras.py --report <report code> [--fights 3,4]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence

from dotenv import find_dotenv, load_dotenv

from khadbot import wiring
from khadbot.encounter.config_files import load_replay_auras
from khadbot.encounter.ingest import add_replay_auras, estimate_replay_points, replay_aura_gaps
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import EventStore
from khadbot.wcl.client import WarcraftLogsClient


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--report", required=True, help="report code")
    parser.add_argument(
        "--fights", type=lambda s: [int(f) for f in s.split(",")], help="fight IDs, e.g. 3,4; all loaded by default"
    )
    parser.add_argument("--dry-run", action="store_true", help="list the pulls and the estimate; send nothing")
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
    """List what the report's loaded pulls lack and, once confirmed, fetch it. Returns the exit status."""
    gaps = replay_aura_gaps(args.report, args.fights, cache=cache, store=store)
    if not gaps:
        echo(f"{args.report}: no loaded pull lacks a replay aura table.")
        return 0
    echo(f"{args.report}: {len(gaps)} loaded pulls lack a replay aura table.")
    for gap in gaps:
        echo(f"  fight {gap.pull.fight_id}: {', '.join(gap.kinds)}")
    echo(f"Estimate: about {estimate_replay_points(len(gaps)):g} WCL points, and 2 to read the counter.")
    if args.dry_run:
        return 0
    if not args.yes and ask("Type yes to spend them: ").strip() != "yes":
        echo("Stopped.")
        return 1
    auras = load_replay_auras()
    added = await add_replay_auras(
        args.report,
        args.fights,
        cache=cache,
        store=store,
        control_spell_ids=auras.control_ids(),
        movement_spell_ids=auras.movement_ids(),
        client=client,
    )
    spent = "unknown" if added.points_spent is None else f"{added.points_spent:g}"
    echo(f"Added to {len(added.added)} pulls. Points spent: {spent}.")
    for key, kinds in added.missing.items():
        echo(f"  still missing on {key}: {', '.join(kinds)}")
    return 1 if added.missing else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    load_dotenv(find_dotenv(usecwd=True))
    return asyncio.run(run(args, wiring.raw_cache(), wiring.event_store()))


if __name__ == "__main__":
    sys.exit(main())
