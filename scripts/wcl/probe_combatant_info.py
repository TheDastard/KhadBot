"""
scripts/wcl/probe_combatant_info.py

Find out what WCL records about each player's build at a pull's start: talents, gear (tier set pieces) and auras.

Two sources in the live schema both claim to carry it: ``events(dataType: CombatantInfo)`` and
``playerDetails(includeCombatantInfo: true)``. For one recorded pull (fight times from its ``report.json``, so the
metadata costs nothing) it fetches each, reads ``rateLimitData`` before and after each fetch, and prints:

  - the points each fetch cost;
  - the shape of the response: every key, with its type, a list's length and the keys of its elements, and one
    sample value per leaf;
  - for the events: how many players have one, and whether each has exactly one.

``--dump DIR`` writes both raw responses there as JSON for a closer look. They hold player names, so keep the
directory out of the repo (the scratchpad, or ``.khadbot_data/``, which is ignored).

This script SPENDS WCL POINTS (a few, for a short pull). It prints what it will fetch and waits for a typed ``yes``
unless ``--yes`` is given. Needs WARCRAFTLOGS_CLIENT_ID and WARCRAFTLOGS_CLIENT_SECRET (environment or nearest
``.env``).

    uv run python scripts/wcl/probe_combatant_info.py [--code H7z1fqDXjRTFnbtg --fight 10] [--dump DIR] [--yes]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from khadbot.config import get_config
from khadbot.wcl.client import RATE_LIMIT_QUERY, WarcraftLogsClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "encounter" / "wcl"

# ----------------------------------------------------------------------------
# Queries
# ----------------------------------------------------------------------------

EVENTS_QUERY = """
query CombatantInfoEvents($code: String!, $fight: Int!, $start: Float!, $end: Float!) {
  reportData { report(code: $code) {
    events(fightIDs: [$fight], dataType: CombatantInfo, startTime: $start, endTime: $end, limit: 10000) {
      data nextPageTimestamp
    }
  } }
}
"""

DETAILS_QUERY = """
query CombatantPlayerDetails($code: String!, $fight: Int!) {
  reportData { report(code: $code) {
    playerDetails(fightIDs: [$fight], includeCombatantInfo: true)
  } }
}
"""

# ----------------------------------------------------------------------------
# Shape
# ----------------------------------------------------------------------------


def shape(value: Any, path: str = "", out: dict[str, str] | None = None) -> dict[str, str]:
    """
    Every path in ``value`` with a short description: a dict's keys, a list's length and its first element's shape
    (paths ending ``[]``), or a leaf's type and value, truncated.
    """
    out = {} if out is None else out
    if isinstance(value, dict):
        out[path or "."] = f"object, keys: {', '.join(value)}"
        for key, item in value.items():
            shape(item, f"{path}.{key}", out)
    elif isinstance(value, list):
        kinds = Counter(type(v).__name__ for v in value)
        out[path] = f"list of {len(value)} ({', '.join(f'{n} {k}' for k, n in kinds.items())})"
        if value:
            shape(value[0], f"{path}[]", out)
    else:
        text = json.dumps(value)
        out[path] = f"{type(value).__name__}: {text[:80]}{'...' if len(text) > 80 else ''}"
    return out


def print_shape(title: str, value: Any) -> None:
    print(f"\n== {title}")
    for path, desc in shape(value).items():
        print(f"  {path}: {desc}")


# ----------------------------------------------------------------------------
# Run
# ----------------------------------------------------------------------------


def fight_times(root: Path, code: str, fight: int) -> tuple[float, float]:
    report = json.loads((root / code / "report.json").read_text(encoding="utf-8"))
    for f in report["fights"]:
        if f["id"] == fight:
            return float(f["startTime"]), float(f["endTime"])
    raise SystemExit(f"fight {fight} is not in {code}'s report.json")


async def spent(client: WarcraftLogsClient) -> float:
    return float((await client.query(RATE_LIMIT_QUERY))["rateLimitData"]["pointsSpentThisHour"])


async def run(code: str, fight: int, start: float, end: float, dump: Path | None) -> None:
    wcl = get_config().warcraftlogs
    async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as client:
        before = await spent(client)
        events = await client.query(EVENTS_QUERY, {"code": code, "fight": fight, "start": start, "end": end})
        mid = await spent(client)
        details = await client.query(DETAILS_QUERY, {"code": code, "fight": fight})
        after = await spent(client)

    page = events["reportData"]["report"]["events"]
    rows: list[dict[str, Any]] = page["data"]
    table = details["reportData"]["report"]["playerDetails"]
    # Each rateLimitData read costs about 1 point itself (probes.md), so it is taken off each fetch.
    print(f"Points: events {mid - before - 1:g}, playerDetails {after - mid - 1:g} (reads excluded)")
    print(f"Events: {len(rows)}, next page: {page['nextPageTimestamp']}")
    per_source = Counter(r.get("sourceID") for r in rows)
    print(
        f"Players with an event: {len(per_source)}; events per player: {sorted(Counter(per_source.values()).items())}"
    )
    print(f"Event types: {dict(Counter(r.get('type') for r in rows))}")
    if rows:
        print_shape("CombatantInfo event (first)", rows[0])
    print_shape("playerDetails", table)

    if dump is not None:
        dump.mkdir(parents=True, exist_ok=True)
        (dump / f"{code}-{fight}-combatantinfo-events.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (dump / f"{code}-{fight}-playerdetails.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
        print(f"\nRaw responses written to {dump}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--code", default="H7z1fqDXjRTFnbtg")
    parser.add_argument("--fight", type=int, default=10, help="a recorded pull; the default is 37 s long")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURE_ROOT)
    parser.add_argument("--dump", type=Path, help="write both raw responses here (they hold player names)")
    parser.add_argument("--yes", action="store_true", help="skip the typed confirmation")
    args = parser.parse_args(argv)

    start, end = fight_times(args.fixtures, args.code, args.fight)
    print(
        f"Fetches CombatantInfo events and playerDetails for {args.code}:{args.fight} ({(end - start) / 1000:.0f} s)."
    )
    print("This spends a few WCL points.")
    if not args.yes and input("Type yes to go on: ").strip() != "yes":
        print("Stopped.")
        return 1
    asyncio.run(run(args.code, args.fight, start, end, args.dump))
    return 0


if __name__ == "__main__":
    sys.exit(main())
