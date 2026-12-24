"""
scripts/wcl/probe_utility_auras.py

Measure what crowd-control debuffs on enemies and ally movement buffs on players cost to fetch from WCL.

For one recorded pull (fight times from its ``report.json``, so the metadata costs nothing) it sends two filtered
events requests: Debuffs with ``hostilityType: Enemies`` and Buffs with ``hostilityType: Friendlies``. Each filter is
built from spell IDs the repo already has: the crowd-control and ally movement entries of
``config/registries/utility_cooldowns.yaml`` (casts and auras), plus every ID of the same name in the ability tables
of the recorded reports and of the pulls under ``--data-dir``. It takes one page per request, never a second,
and reports each request's points, rows, bytes and what the rows hold.

A ``rateLimitData`` read costs 1 point, so only the first and last reads are their own requests: each events query asks
for the counter and WCL's ``currentRequest`` breakdown after its events, which gives that request's own cost. With
one-page requests that is about 4 points. A step that could pass ``--cap`` is not sent.

This script SPENDS WCL POINTS. It prints what it will fetch and waits for a typed ``yes`` unless ``--yes`` is given.
``--dry-run`` prints the filters and the estimate and sends nothing. ``--dump DIR`` is required to fetch: both raw
responses go there (keep it out of the repo), and ``--from-dump`` reports on them again for free. Needs
WARCRAFTLOGS_CLIENT_ID and WARCRAFTLOGS_CLIENT_SECRET (environment or nearest ``.env``).

    uv run python scripts/wcl/probe_utility_auras.py --dry-run
    uv run python scripts/wcl/probe_utility_auras.py --dump <dir outside the repo>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from khadbot.config import get_config
from khadbot.wcl.client import RATE_LIMIT_QUERY, WarcraftLogsClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "encounter" / "wcl"
REGISTRY = REPO_ROOT / "config" / "registries" / "utility_cooldowns.yaml"

CONTROL_ROLES = frozenset({"stun", "incapacitate", "knockback", "grip", "root", "slow"})
MOVEMENT_ROLES = frozenset({"movement", "freedom"})
ALLY_TARGETS = frozenset({"raid", "external"})
# Ally movement spells the registry doesn't list, by the name the ability tables give them.
EXTRA_MOVEMENT_NAMES = (
    "Angelic Feather",
    "Blessing of Freedom",
    "Body and Soul",
    "Time Spiral",
    "Wind Rush",
    "Wind Rush Totem",
    "Zephyr",
)
PAGE_LIMIT = 10000

# ----------------------------------------------------------------------------
# Query
# ----------------------------------------------------------------------------

# GET_EVENTS_PAGE with rateLimitData after the events, so both figures include this request's own cost.
EVENTS_QUERY = """
query UtilityAuraEvents(
  $code: String!, $fight: Int!, $start: Float!, $end: Float!,
  $dataType: EventDataType!, $hostility: HostilityType, $filter: String, $limit: Int
) {
  reportData { report(code: $code) {
    events(fightIDs: [$fight], startTime: $start, endTime: $end, dataType: $dataType, hostilityType: $hostility,
           filterExpression: $filter, includeResources: true, limit: $limit) {
      data nextPageTimestamp
    }
  } }
  rateLimitData { pointsSpentThisHour currentRequest }
}
"""

# ----------------------------------------------------------------------------
# Filters
# ----------------------------------------------------------------------------


def ability_names(fixtures: Path, data_dir: Path) -> dict[str, set[int]]:
    """Ability IDs by name, from every recorded ``report.json`` and every ``abilities.json`` under ``data_dir``."""
    names: dict[str, set[int]] = defaultdict(set)
    for path in sorted(fixtures.glob("*/report.json")):
        for ability in json.loads(path.read_text(encoding="utf-8"))["masterData"]["abilities"]:
            if ability["name"]:
                names[ability["name"]].add(int(ability["gameID"]))
    for path in sorted(data_dir.glob("events/*/abilities.json")):
        for ability_id, ability in json.loads(path.read_text(encoding="utf-8")).items():
            name = ability.get("name") if isinstance(ability, dict) else ability
            if name:
                names[name].add(int(ability_id))
    return names


def build_ids(names: dict[str, set[int]]) -> tuple[list[int], list[int], list[str]]:
    """
    The crowd-control and ally movement spell IDs, and the registry IDs and extra names no ability table confirms.
    """
    entries = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["cooldowns"]
    seen = {i for ids in names.values() for i in ids}
    control: set[int] = set()
    movement: set[int] = set()
    unconfirmed: list[str] = []
    for entry in entries:
        if entry["role"] in CONTROL_ROLES:
            wanted = control
        elif entry["role"] in MOVEMENT_ROLES and entry["target"] in ALLY_TARGETS:
            wanted = movement
        else:
            continue
        listed = [entry["spell_id"], *entry.get("aura_spell_ids", [])]
        wanted.update(listed, names.get(entry["name"], ()))
        unconfirmed += [f"{entry['name']} {i}" for i in listed if i not in seen]
    for name in EXTRA_MOVEMENT_NAMES:
        movement.update(names.get(name, ()))
        if name not in names:
            unconfirmed.append(f"{name} (no ID)")
    return sorted(control), sorted(movement), unconfirmed


def expression(ids: Sequence[int]) -> str:
    return f"ability.id IN ({','.join(str(i) for i in ids)})"


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------


def describe(label: str, page: dict[str, Any], names: dict[str, set[int]]) -> None:
    rows: list[dict[str, Any]] = page["data"]
    by_id = {i: name for name, ids in names.items() for i in ids}
    size = len(json.dumps(page, separators=(",", ":")).encode())
    print(f"\n== {label}: {len(rows)} rows, {size} bytes, next page: {page['nextPageTimestamp']}")
    print(f"  types: {dict(Counter(r['type'] for r in rows))}")
    print(f"  keys: {sorted({k for r in rows for k in r})}")
    print(f"  rows with targetInstance: {sum('targetInstance' in r for r in rows)}")

    # An aura is one (spell, source, target, target instance); count applies and removes that don't alternate.
    up: set[tuple[Any, ...]] = set()
    applies = removes_without_apply = 0
    for row in rows:
        kind = row["type"]
        key = (row["abilityGameID"], row.get("sourceID"), row.get("targetID"), row.get("targetInstance"))
        if kind.startswith("apply") and not kind.endswith("stack"):
            applies += 1
            up.add(key)
        elif kind.startswith("remove") and not kind.endswith("stack"):
            removes_without_apply += key not in up
            up.discard(key)
    print(f"  applies: {applies}, never removed: {len(up)}, removes with no apply: {removes_without_apply}")

    for ability, count in Counter(r["abilityGameID"] for r in rows).most_common():
        mine = [r for r in rows if r["abilityGameID"] == ability]
        # Applications of one spell by one source within 200 ms of the first are one use.
        uses: list[tuple[int, int, set[tuple[Any, Any]]]] = []
        for row in (r for r in mine if r["type"].startswith("apply") and not r["type"].endswith("stack")):
            target = (row.get("targetID"), row.get("targetInstance"))
            for start, source, targets in uses:
                if source == row.get("sourceID") and row["timestamp"] - start <= 200:
                    targets.add(target)
                    break
            else:
                uses.append((row["timestamp"], row.get("sourceID", -1), {target}))
        reached = sorted(len(targets) for _, _, targets in uses)
        print(f"  {ability} {by_id.get(ability, '?')}: {count} rows, {len(uses)} uses, targets per use {reached}")


# ----------------------------------------------------------------------------
# Run
# ----------------------------------------------------------------------------


async def fetch(variables: list[tuple[str, dict[str, Any]]], cap: float, dump: Path) -> None:
    wcl = get_config().warcraftlogs
    async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as client:

        async def read() -> float:
            return float((await client.query(RATE_LIMIT_QUERY))["rateLimitData"]["pointsSpentThisHour"])

        counters = [await read()]
        print(f"Counter before: {counters[0]:g}")
        dump.mkdir(parents=True, exist_ok=True)
        for label, request in variables:
            spent = counters[-1] - counters[0] + 1  # 1 for the first read itself
            if spent + 1 > cap:
                print(f"Stopped before {label}: {spent:g} points spent, cap {cap:g}.")
                return
            data = await client.query(EVENTS_QUERY, request)
            limit = data["rateLimitData"]
            counters.append(float(limit["pointsSpentThisHour"]))
            page = data["reportData"]["report"]["events"]
            (dump / f"{label}.json").write_text(json.dumps(page), encoding="utf-8")
            print(f"Counter with {label}: {counters[-1]:g}. This request: {json.dumps(limit['currentRequest'])}")
        spent = counters[-1] - counters[0] + 1
        if spent + 1 > cap:
            print(f"Last read skipped: {spent:g} points spent, cap {cap:g}.")
            return
        counters.append(await read())
        print(f"Counter after: {counters[-1]:g}. Total spent: {counters[-1] - counters[0] + 1:g}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--code", default="H7z1fqDXjRTFnbtg")
    parser.add_argument("--fight", type=int, default=15, help="a recorded pull; the default is 618 s long")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURE_ROOT)
    parser.add_argument("--data-dir", type=Path, help="read ability tables here (default: KHADBOT_DATA_DIR)")
    parser.add_argument("--dump", type=Path, help="write both raw responses here")
    parser.add_argument("--from-dump", type=Path, help="report on responses dumped earlier; sends nothing")
    parser.add_argument("--cap", type=float, default=4, help="most points to spend")
    parser.add_argument("--dry-run", action="store_true", help="print the filters and the estimate; send nothing")
    parser.add_argument("--yes", action="store_true", help="skip the typed confirmation")
    args = parser.parse_args(argv)

    report = json.loads((args.fixtures / args.code / "report.json").read_text(encoding="utf-8"))
    pull = next((f for f in report["fights"] if f["id"] == args.fight), None)
    if pull is None:
        raise SystemExit(f"fight {args.fight} is not in {args.code}'s report.json")
    names = ability_names(args.fixtures, args.data_dir or Path(get_config().encounter.data_dir))
    control, movement, unconfirmed = build_ids(names)
    requests = [
        ("enemy-control-debuffs", "Debuffs", "Enemies", control),
        ("friendly-movement-buffs", "Buffs", "Friendlies", movement),
    ]

    if args.from_dump is None:
        seconds = (pull["endTime"] - pull["startTime"]) / 1000
        print(f"{args.code}:{args.fight} ({seconds:.0f} s), one page per request, cap {args.cap:g} points.")
        for label, data_type, hostility, ids in requests:
            print(f"\n{label}: {data_type}, {hostility}, {len(ids)} IDs\n  {expression(ids)}")
        print(f"\nNot in any ability table: {', '.join(unconfirmed) or 'none'}")
        print("Estimate: about 4 points (2 one-page requests and 2 counter reads).")
        if args.dry_run:
            return 0
        if args.dump is None:
            parser.error("--dump is required to fetch")
        if not args.yes and input("Type yes to go on: ").strip() != "yes":
            print("Stopped.")
            return 1
        variables = [
            (
                label,
                {
                    "code": args.code,
                    "fight": args.fight,
                    "start": pull["startTime"],
                    "end": pull["endTime"],
                    "dataType": data_type,
                    "hostility": hostility,
                    "filter": expression(ids),
                    "limit": PAGE_LIMIT,
                },
            )
            for label, data_type, hostility, ids in requests
        ]
        asyncio.run(fetch(variables, args.cap, args.dump))

    for label, *_ in requests:
        path = (args.from_dump or args.dump) / f"{label}.json"
        if path.exists():
            describe(label, json.loads(path.read_text(encoding="utf-8")), names)
    return 0


if __name__ == "__main__":
    sys.exit(main())
