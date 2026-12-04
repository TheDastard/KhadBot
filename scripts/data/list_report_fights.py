"""
scripts/data/list_report_fights.py

List a WarcraftLogs report's encounter fights before ingesting it (`docs/encounter/ptr-drafting.md`): per boss its
encounter ID, pulls, difficulties, kills, fight IDs, time and player count, plus the report's zone and any phases WCL
reports. Use it to pick the fights worth ingesting, spot reports that repeat another's pulls, and estimate the
ingest's cost.

It sends ingest's own metadata query (``GET_REPORT_META``) once per report, a few WCL points each, with the app's
client credentials, so the report must be public. It prints the points the queries cost and an ingest estimate at
``POINTS_PER_PULL``. Needs WARCRAFTLOGS_CLIENT_ID / WARCRAFTLOGS_CLIENT_SECRET (environment or nearest ``.env``).

    uv run python scripts/data/list_report_fights.py <code> [<code> ...]
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter
from typing import Any

from dotenv import load_dotenv

# WCL points one Heroic PTR pull cost to ingest with no encounter file (every enemy cast fetched): 232.5 points for
# the 34 pulls of report 26GPx4n7ChL9K8Tp, about 5 minutes each.
POINTS_PER_PULL = 7.0


def summarize(code: str, report: dict[str, Any]) -> list[str]:
    """Lines describing one report's metadata (``reportData.report`` of ``GET_REPORT_META``)."""
    zone = report.get("zone") or {}
    lines = [f"== {code}  {report.get('title')!r}  zone {zone.get('id')} {zone.get('name')!r}"]
    fights = [f for f in report.get("fights") or [] if f.get("encounterID")]
    groups: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for f in fights:
        groups.setdefault((f["encounterID"], f["name"]), []).append(f)
    for (enc, name), fs in sorted(groups.items()):
        diffs = dict(Counter(f.get("difficulty") for f in fs))
        kills = [f["id"] for f in fs if f.get("kill")]
        minutes = sum(f["endTime"] - f["startTime"] for f in fs) / 60000
        players = max(len(f.get("friendlyPlayers") or []) for f in fs)
        ids = ",".join(str(f["id"]) for f in fs)
        lines.append(
            f"  {enc} {name!r}: {len(fs)} pulls, difficulties {diffs}, kills {kills or '-'}, "
            f"{minutes:.1f} min, up to {players} players; fights {ids}"
        )
    for p in report.get("phases") or []:
        lines.append(f"  phases {p['encounterID']}: {[ph['name'] for ph in p.get('phases') or []]}")
    lines.append(
        f"  ingest estimate: {len(fights)} pulls x {POINTS_PER_PULL:g} = {len(fights) * POINTS_PER_PULL:.0f} points"
    )
    return lines


async def run(codes: list[str]) -> None:
    from khadbot.config import WarcraftLogsConfig
    from khadbot.encounter.ingest.wcl_queries import GET_REPORT_META
    from khadbot.wcl.client import WarcraftLogsClient

    cfg = WarcraftLogsConfig()
    async with WarcraftLogsClient(cfg.client_id, cfg.client_secret) as wcl:
        before = (await wcl.rate_limit())["pointsSpentThisHour"]
        for code in codes:
            report = (await wcl.query(GET_REPORT_META, {"code": code}))["reportData"]["report"]
            print("\n".join(summarize(code, report)))
        after = (await wcl.rate_limit())["pointsSpentThisHour"]
    print(f"points spent on these queries (with two rate-limit reads): {after - before:.2f}")


def main(argv: list[str] | None = None) -> int:
    codes = sys.argv[1:] if argv is None else argv
    if not codes or codes[0].startswith("-"):
        print(__doc__)
        return 2
    load_dotenv()
    asyncio.run(run(codes))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # report titles aren't cp1252
    sys.exit(main())
