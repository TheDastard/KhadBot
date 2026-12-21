"""
scripts/wcl/probe_positions.py

Measure friendly DamageDone on one long pull and survey which event channels carry unit positions.

Three subcommands:

    uv run python scripts/wcl/probe_positions.py enums
        List WCL's EventDataType and HostilityType values (schema introspection) and the points it cost.

    uv run python scripts/wcl/probe_positions.py fetch <code> <fight> <out_dir> [--survey-start 180]
            [--survey-seconds 60] [--max-points 150]
        Spend WCL points. Requests every EventDataType x hostility once for a short window of the pull (the survey),
        then fetches DamageDone (Friendlies) over the whole pull, then DamageTaken (Enemies) over the whole pull if
        the budget allows. Every page is written under <out_dir>; the points before and after each request come from
        ``rate_limit()``. Stops before a request when the points spent so far plus the largest request so far would
        pass ``--max-points``.

    uv run python scripts/wcl/probe_positions.py analyze <code> <fight> <out_dir>
        No network. Prints the markdown tables: what each channel carries, DamageDone's fields and cost, DamageDone
        against DamageTaken (Enemies), and each NPC's sample gaps before (the recorded pages of the pull, from
        ``tests/fixtures/encounter/wcl/`` or ``$KHADBOT_DATA_DIR/raw``) and after adding DamageDone.

Needs WARCRAFTLOGS_CLIENT_ID / WARCRAFTLOGS_CLIENT_SECRET for ``enums`` and ``fetch``. The report must have its
metadata recorded (the pull's start and end, the actor roster).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import orjson
from dotenv import load_dotenv

from khadbot.config import get_config
from khadbot.encounter.ingest.wcl_queries import GET_EVENTS_PAGE
from khadbot.wcl.client import WarcraftLogsClient

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "encounter" / "wcl"

ENUMS_QUERY = """
{
  dataTypes: __type(name: "EventDataType") { enumValues { name } }
  hostility: __type(name: "HostilityType") { enumValues { name } }
}
"""

# Types the survey leaves out: the full requests below cover them, or they are not events of units.
FULL_REQUESTS = [("DamageDone", "Friendlies"), ("DamageTaken", "Enemies")]

Event = dict[str, Any]

# A gap between two samples of one unit longer than this (s) counts as the unit being untracked.
IDLE_GAP_S = 2.0


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


async def _points(client: WarcraftLogsClient) -> float:
    return float((await client.rate_limit())["pointsSpentThisHour"])


def _load_meta(code: str) -> dict[str, Any]:
    """The recorded ``report.json``: the fixtures first, then the local data directory."""
    candidates = [FIXTURES / code / "report.json"]
    if data_dir := os.environ.get("KHADBOT_DATA_DIR"):
        candidates.append(Path(data_dir) / "raw" / code / "report.json")
    candidates.append(REPO.parents[2] / ".khadbot_data" / "raw" / code / "report.json")
    for path in candidates:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    raise SystemExit(f"No recorded report.json for {code}; looked in {[str(p) for p in candidates]}")


def _fight(meta: dict[str, Any], fight: int) -> dict[str, Any]:
    for f in meta["fights"]:
        if f["id"] == fight:
            return f
    raise SystemExit(f"Fight {fight} is not in the report")


async def _enums(client: WarcraftLogsClient) -> tuple[list[str], list[str]]:
    data = await client.query(ENUMS_QUERY)
    return (
        [v["name"] for v in data["dataTypes"]["enumValues"]],
        [v["name"] for v in data["hostility"]["enumValues"]],
    )


async def _request_pages(
    client: WarcraftLogsClient,
    code: str,
    fight: int,
    data_type: str,
    hostility: str,
    start: int,
    end: int,
    *,
    first_page_only: bool,
    out: Path,
    before: float,
) -> dict[str, Any]:
    """
    Fetch one channel over [start, end], write each page to ``out``, and return its cost and size.

    ``before`` is the last ``pointsSpentThisHour`` reading. Reading it costs 1 point itself, so the request's cost is
    the new reading minus ``before`` minus 1, and one reading per request serves as the next one's ``before``.
    """
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    pages = 0
    events = 0
    size = 0
    cursor = start
    while True:
        variables = {
            "code": code,
            "fightIDs": [fight],
            "startTime": cursor,
            "endTime": end,
            "dataType": data_type,
            "hostility": hostility,
            "filter": None,
            "limit": get_config().encounter.wcl_page_limit,
        }
        data = await client.query(GET_EVENTS_PAGE, variables)
        page = data["reportData"]["report"]["events"]
        blob = orjson.dumps(page)
        (out / f"page_{pages:03d}.json").write_bytes(blob)
        pages += 1
        size += len(blob)
        events += len(page.get("data") or [])
        nxt = page.get("nextPageTimestamp")
        if nxt is None or first_page_only or int(nxt) <= cursor:
            break
        cursor = int(nxt)
    wall = time.perf_counter() - t0
    after = await _points(client)
    spent = after - before - 1
    return {
        "after": after,
        "data_type": data_type,
        "hostility": hostility,
        "start": start,
        "end": end,
        "points": round(spent, 2),
        "wall_s": round(wall, 1),
        "pages": pages,
        "events": events,
        "bytes": size,
    }


async def fetch(
    code: str,
    fight: int,
    out_dir: Path,
    survey_start: int,
    survey_seconds: int,
    max_points: float,
    *,
    survey: bool,
    full: list[tuple[str, str]],
) -> None:
    f = _fight(_load_meta(code), fight)
    wcl = get_config().warcraftlogs
    stats_path = out_dir / "stats.json"
    stats: list[dict[str, Any]] = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else []
    async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as client:
        start_points = await _points(client)
        print(f"points spent this hour at start: {start_points:.1f}", flush=True)
        t0 = time.perf_counter()
        data_types, hostilities = await _enums(client)
        last = await _points(client)
        print(f"enums cost {last - start_points - 1:.2f} points: {data_types} x {hostilities}", flush=True)
        largest = 0.0

        def record(row: dict[str, Any], label: str) -> None:
            nonlocal largest, last
            last = row.pop("after")
            largest = max(largest, row["points"])
            stats.append({**row, "label": label})
            print(
                f"{label} {row['data_type']} {row['hostility']}: {row['points']} points, {row['pages']} pages, "
                f"{row['events']} events, {row['bytes']} bytes, {row['wall_s']} s",
                flush=True,
            )
            (out_dir / "stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")

        survey_from = f["startTime"] + survey_start * 1000
        survey_to = min(survey_from + survey_seconds * 1000, f["endTime"])
        for data_type in data_types if survey else []:
            for hostility in hostilities:
                if (data_type, hostility) in FULL_REQUESTS:
                    continue
                if last - start_points + largest > max_points:
                    print(f"stopping: {last - start_points:.1f} spent, next could pass {max_points}", flush=True)
                    return
                try:
                    row = await _request_pages(
                        client,
                        code,
                        fight,
                        data_type,
                        hostility,
                        survey_from,
                        survey_to,
                        first_page_only=True,
                        out=out_dir / "survey" / f"{data_type}-{hostility}",
                        before=last,
                    )
                except Exception as exc:  # noqa: BLE001 - a rejected combination is a survey result
                    print(f"survey {data_type} {hostility}: {type(exc).__name__}: {exc}", flush=True)
                    stats.append({"label": "survey", "data_type": data_type, "hostility": hostility, "error": str(exc)})
                    continue
                record(row, "survey")

        for data_type, hostility in full:
            if last - start_points > max_points * 0.6 and (data_type, hostility) != full[0]:
                print("skipping the remaining full requests: most of the budget is spent", flush=True)
                break
            row = await _request_pages(
                client,
                code,
                fight,
                data_type,
                hostility,
                f["startTime"],
                f["endTime"],
                first_page_only=False,
                out=out_dir / "full" / f"{data_type}-{hostility}",
                before=last,
            )
            record(row, "full")
        print(
            f"total points spent (rate-limit reads included): {last - start_points:.1f} in {time.perf_counter() - t0:.0f} s",
            flush=True,
        )


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def _read_events(directory: Path) -> list[Event]:
    events: list[Event] = []
    for page in sorted(directory.glob("page_*.json")):
        events.extend(orjson.loads(page.read_bytes()).get("data") or [])
    return events


def _recorded_dir(code: str, fight: int) -> Path:
    for root in (FIXTURES / code, REPO.parents[2] / ".khadbot_data" / "raw" / code):
        if (root / str(fight)).is_dir():
            return root / str(fight)
    raise SystemExit(f"No recorded pages for {code}:{fight}")


def _position_unit(ev: Event) -> tuple[int, int | None, str] | None:
    """(actor, instance, which end) of the unit an event's ``x``/``y`` belong to, or None without a position."""
    if "x" not in ev or "y" not in ev:
        return None
    if ev.get("resourceActor") == 2:
        return ev.get("targetID", -1), ev.get("targetInstance"), "target"
    return ev.get("sourceID", -1), ev.get("sourceInstance"), "source"


def _actors(meta: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {a["id"]: a for a in meta["masterData"]["actors"]}


def _kind(actors: dict[int, dict[str, Any]], actor_id: int) -> str:
    actor = actors.get(actor_id)
    if actor is None:
        return "unknown"
    if actor["type"] == "Player":
        return "player"
    if actor["type"] == "Pet":
        return "pet"
    return "npc"


def _channel_row(label: str, events: list[Event], minutes: float, actors: dict[int, dict[str, Any]]) -> list[str]:
    positioned = [(ev, u) for ev in events if (u := _position_unit(ev))]
    kinds: Counter[str] = Counter(_kind(actors, u[0]) for _, u in positioned)
    ends: Counter[str] = Counter(u[2] for _, u in positioned)
    ras: Counter[Any] = Counter(ev.get("resourceActor") for ev in events)
    npcs = sorted({actors[u[0]]["name"] for _, u in positioned if _kind(actors, u[0]) == "npc" and u[0] in actors})
    types = Counter(ev.get("type") for ev in events)
    cell = ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "none"
    npc_cell = ", ".join(npcs[:6]) + (f" (+{len(npcs) - 6})" if len(npcs) > 6 else "") if npcs else ""
    return [
        label,
        str(len(events)),
        f"{len(events) / minutes:.0f}",
        f"{100 * len(positioned) / len(events):.0f}%" if events else "",
        cell,
        ", ".join(f"{k} {v}" for k, v in sorted(ends.items())),
        npc_cell,
        ", ".join(f"{k} {v}" for k, v in types.most_common(4)),
        ", ".join(f"{k} {v}" for k, v in sorted(ras.items(), key=lambda kv: str(kv[0]))),
    ]


def _unit_times(events: list[Event], actors: dict[int, dict[str, Any]]) -> dict[tuple[int, int | None], list[int]]:
    """Per NPC unit (actor, instance): its distinct position-sample times in ms, ascending."""
    times: dict[tuple[int, int | None], set[int]] = defaultdict(set)
    for ev in events:
        unit = _position_unit(ev)
        if unit and _kind(actors, unit[0]) == "npc" and unit[0] >= 0:
            times[(unit[0], unit[1])].add(int(ev["timestamp"]))
    return {unit: sorted(stamps) for unit, stamps in times.items()}


def _gaps(events: list[Event], actors: dict[int, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """
    Per NPC name: units, samples, the gaps (s) between a unit's consecutive distinct sample times, and the seconds
    of the units' first-to-last spans that lie inside a gap over ``IDLE_GAP_S`` (``idle``) out of the span total.
    """
    by_name: dict[str, dict[str, Any]] = {}
    for (actor_id, _), ordered in _unit_times(events, actors).items():
        entry = by_name.setdefault(
            actors[actor_id]["name"], {"units": 0, "samples": 0, "gaps": [], "idle": 0.0, "span": 0.0}
        )
        gaps = [(y - x) / 1000 for x, y in zip(ordered, ordered[1:], strict=False)]
        entry["units"] += 1
        entry["samples"] += len(ordered)
        entry["gaps"].extend(gaps)
        entry["idle"] += sum(g for g in gaps if g > IDLE_GAP_S)
        entry["span"] += sum(gaps)
    return by_name


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def _table(header: list[str], rows: list[list[str]]) -> None:
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for row in rows:
        print("| " + " | ".join(row) + " |")
    print()


def _event_key(ev: Event) -> tuple[Any, ...]:
    return (
        ev.get("timestamp"),
        ev.get("type"),
        ev.get("sourceID"),
        ev.get("sourceInstance"),
        ev.get("targetID"),
        ev.get("targetInstance"),
        ev.get("abilityGameID"),
        ev.get("amount"),
        ev.get("hitType"),
    )


def analyze(code: str, fight: int, out_dir: Path) -> None:
    meta = _load_meta(code)
    f = _fight(meta, fight)
    actors = _actors(meta)
    stats = json.loads((out_dir / "stats.json").read_text(encoding="utf-8"))
    window = {(s["data_type"], s["hostility"]): s for s in stats if s.get("label") == "survey" and "events" in s}

    print("## Survey (one window per channel)\n")
    rows = []
    for (data_type, hostility), s in sorted(window.items()):
        events = _read_events(out_dir / "survey" / f"{data_type}-{hostility}")
        # A full first page ends before the window does: its span runs to the page's next timestamp.
        page = orjson.loads((out_dir / "survey" / f"{data_type}-{hostility}" / "page_000.json").read_bytes())
        span_end = min(int(page["nextPageTimestamp"]), s["end"]) if page.get("nextPageTimestamp") else s["end"]
        minutes = (span_end - s["start"]) / 60000
        rows.append([*_channel_row(f"{data_type} {hostility}", events, minutes, actors), str(s["points"])])
    _table(
        [
            "Channel",
            "Rows",
            "Rows/min",
            "With x/y",
            "Position of",
            "End",
            "NPCs placed",
            "Row types",
            "resourceActor",
            "Points",
        ],
        rows,
    )
    for s in stats:
        if "error" in s:
            print(f"- {s['data_type']} {s['hostility']} failed: {s['error']}")
    print()

    full_stats = {(s["data_type"], s["hostility"]): s for s in stats if s.get("label") == "full"}
    print("## Full pull requests\n")
    _table(
        ["Channel", "Points", "Pages", "Events", "Bytes", "Wall s"],
        [
            [f"{k[0]} {k[1]}", str(s["points"]), str(s["pages"]), str(s["events"]), str(s["bytes"]), str(s["wall_s"])]
            for k, s in full_stats.items()
        ],
    )

    dd_dir = out_dir / "full" / "DamageDone-Friendlies"
    dt_dir = out_dir / "full" / "DamageTaken-Enemies"
    dd = _read_events(dd_dir) if dd_dir.exists() else []
    dt = _read_events(dt_dir) if dt_dir.exists() else []
    minutes = (f["endTime"] - f["startTime"]) / 60000
    for label, events in (("DamageDone Friendlies", dd), ("DamageTaken Enemies", dt)):
        if not events:
            continue
        print(f"### {label}: fields and rows\n")
        fields: Counter[str] = Counter()
        for ev in events:
            fields.update(ev.keys())
        print("Fields (rows carrying each): " + ", ".join(f"`{k}` {v}" for k, v in sorted(fields.items())) + "\n")
        _table(
            [
                "Channel",
                "Rows",
                "Rows/min",
                "With x/y",
                "Position of",
                "End",
                "NPCs placed",
                "Row types",
                "resourceActor",
            ],
            [_channel_row(label, events, minutes, actors)],
        )
        targets = Counter(_kind(actors, ev.get("targetID", -1)) for ev in events)
        sources = Counter(_kind(actors, ev.get("sourceID", -1)) for ev in events)
        print(f"Source kinds: {dict(sources)}; target kinds: {dict(targets)}\n")

    if dd and dt:
        a = Counter(_event_key(ev) for ev in dd)
        b = Counter(_event_key(ev) for ev in dt)
        only_dd = sum((a - b).values())
        only_dt = sum((b - a).values())
        print("### DamageDone Friendlies against DamageTaken Enemies\n")
        print(f"Rows {len(dd)} vs {len(dt)}; only in DamageDone {only_dd}; only in DamageTaken {only_dt}.")
        for name, diff in (("DamageDone only", a - b), ("DamageTaken only", b - a)):
            sample = list(diff.elements())[:3]
            print(f"- {name} examples: {sample}")
        print()

    recorded = _recorded_dir(code, fight)
    before: list[Event] = []
    for channel in sorted(p for p in recorded.iterdir() if p.is_dir() and p.name != "CombatantInfo"):
        for variant in channel.iterdir():
            if variant.is_dir():
                before.extend(_read_events(variant))
    print("## NPC sample gaps (seconds between a unit's consecutive samples)\n")
    gaps_before = _gaps(before, actors)
    gaps_after = _gaps(before + dd, actors) if dd else {}
    names = sorted(
        set(gaps_before) | set(gaps_after), key=lambda n: -gaps_after.get(n, gaps_before.get(n, {})).get("samples", 0)
    )

    def cells(e: dict[str, Any] | None) -> list[str]:
        if not e:
            return ["", "", "", "", "", ""]
        if not e["gaps"]:
            return [str(e["units"]), str(e["samples"]), "", "", "", ""]
        idle = f"{100 * e['idle'] / e['span']:.0f}%" if e["span"] else ""
        return [
            str(e["units"]),
            str(e["samples"]),
            f"{statistics.median(e['gaps']):.2f}",
            f"{_quantile(e['gaps'], 0.95):.1f}",
            f"{max(e['gaps']):.0f}",
            idle,
        ]

    _table(
        ["NPC"]
        + [
            f"{c} {k}"
            for c in ("Today", "With DamageDone")
            for k in ("units", "samples", "median s", "p95 s", "max s", "idle")
        ],
        [[n, *cells(gaps_before.get(n)), *cells(gaps_after.get(n))] for n in names],
    )
    print(f"idle: share of the units' first-to-last sample spans inside gaps over {IDLE_GAP_S:.0f} s.\n")

    print("## NPC units seen anywhere against units placed\n")
    seen: dict[str, set[tuple[int, int | None]]] = defaultdict(set)
    for ev in before:
        for end in ("source", "target"):
            actor_id = ev.get(f"{end}ID", -1)
            if actor_id >= 0 and _kind(actors, actor_id) == "npc":
                seen[actors[actor_id]["name"]].add((actor_id, ev.get(f"{end}Instance")))
    placed_before = set(_unit_times(before, actors))
    placed_after = set(_unit_times(before + dd, actors))
    _table(
        ["NPC", "Units seen in the recorded pages", "Placed today", "Placed with DamageDone", "Never placed"],
        [
            [
                name,
                str(len(units)),
                str(len(units & placed_before)),
                str(len(units & placed_after)),
                str(len(units - placed_after)),
            ]
            for name, units in sorted(seen.items(), key=lambda kv: -len(kv[1]))
        ],
    )
    print("A unit is an (actor, instance) pair. Seen counts every row of every recorded channel naming it.\n")

    deaths_dir = out_dir / "full" / "Deaths-Enemies"
    if deaths_dir.exists():
        deaths = [ev for ev in _read_events(deaths_dir) if ev.get("type") == "death"]
        threat_deaths = [ev for ev in before if ev.get("type") == "death" and _kind(actors, ev["targetID"]) == "npc"]
        have = {(e["timestamp"], e["targetID"], e.get("targetInstance")) for e in threat_deaths}
        got = {(e["timestamp"], e["targetID"], e.get("targetInstance")) for e in deaths}
        print("## Enemy deaths\n")
        print(
            f"Deaths Enemies rows {len(deaths)}; NPC deaths already in the recorded Threat pages {len(have)}; "
            f"in both {len(have & got)}; only Deaths Enemies {len(got - have)}; only Threat {len(have - got)}.\n"
        )
        t_before = _unit_times(before, actors)
        t_after = _unit_times(before + dd, actors)
        rows = []
        for label, table in (("Today", t_before), ("With DamageDone", t_after)):
            near = {1: 0, 2: 0, 10: 0}
            ever = 0
            for e in deaths:
                stamps = table.get((e["targetID"], e.get("targetInstance")), [])
                if stamps:
                    ever += 1
                    d = min(abs(t - e["timestamp"]) for t in stamps) / 1000
                    for limit in near:
                        near[limit] += d <= limit
            rows.append([label, str(len(deaths)), str(ever), *(str(near[k]) for k in near)])
        _table(
            ["Position source", "Deaths", "Unit ever positioned", "Sample within 1 s", "within 2 s", "within 10 s"],
            rows,
        )
        by_name = Counter(actors[e["targetID"]]["name"] for e in deaths if e["targetID"] in actors)
        print("Deaths by NPC: " + ", ".join(f"{k} {v}" for k, v in by_name.most_common()) + "\n")
    for name in ("Summons-Friendlies", "Threat-Friendlies", "Deaths-Enemies"):
        directory = out_dir / "full" / name
        if directory.exists():
            events = _read_events(directory)
            row = _channel_row(name, events, minutes, actors)
            print(f"{name}: {row[1]} rows, with x/y {row[3]}, position of {row[4]}, row types {row[7]}")
            if name == "Summons-Friendlies":
                kinds = Counter(_kind(actors, e["targetID"]) for e in events)
                print(
                    f"  summoned unit kinds: {dict(kinds)}; summoners: {dict(Counter(_kind(actors, e['sourceID']) for e in events))}"
                )
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("enums")
    p = sub.add_parser("fetch")
    p.add_argument("code")
    p.add_argument("fight", type=int)
    p.add_argument("out_dir", type=Path)
    p.add_argument("--survey-start", type=int, default=180, help="Seconds into the pull where the survey window starts")
    p.add_argument("--survey-seconds", type=int, default=60)
    p.add_argument("--max-points", type=float, default=150.0)
    p.add_argument("--no-survey", action="store_true", help="Skip the survey windows (a rerun for more full requests)")
    p.add_argument(
        "--full",
        default=",".join(f"{t}:{h}" for t, h in FULL_REQUESTS),
        help="Comma-separated Type:Hostility requests over the whole pull",
    )
    a = sub.add_parser("analyze")
    a.add_argument("code")
    a.add_argument("fight", type=int)
    a.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    load_dotenv()
    if args.command == "enums":

        async def run_enums() -> None:
            wcl = get_config().warcraftlogs
            async with WarcraftLogsClient(wcl.client_id, wcl.client_secret) as client:
                before = await _points(client)
                print(await _enums(client))
                print(f"cost {await _points(client) - before:.2f} points; spent this hour {await _points(client):.1f}")
                print(await client.rate_limit())

        asyncio.run(run_enums())
    elif args.command == "fetch":
        args.out_dir.mkdir(parents=True, exist_ok=True)
        full = [(t, h) for t, _, h in (item.partition(":") for item in args.full.split(",") if item)]
        asyncio.run(
            fetch(
                args.code,
                args.fight,
                args.out_dir,
                args.survey_start,
                args.survey_seconds,
                args.max_points,
                survey=not args.no_survey,
                full=full,
            )
        )
    else:
        analyze(args.code, args.fight, args.out_dir)


if __name__ == "__main__":
    main()
