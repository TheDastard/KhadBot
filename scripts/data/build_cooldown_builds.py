"""
scripts/data/build_cooldown_builds.py

Generate config/registries/cooldown_builds.yaml from SimulationCraft's client data: for every spell in the three
cooldown files, its base cooldown and charges, the talents that teach it, the specs that have it without one, and
every talent, set bonus and class or spec spell that changes its cooldown or charges. Beside it, from the same data,
config/registries/cooldown_specs.yaml: the specs that can have each raid and external defensive; and
config/registries/spell_reach.yaml: the radius, range and duration of the replay's spells and of those defensives, and
what changes them.

    uv run python scripts/data/build_cooldown_builds.py --fetch 920d7abf0b8f3ad9374e6cdcf6dcee674df866f0
    uv run python scripts/data/build_cooldown_builds.py --simc-dir path/to/simc/<commit>

--fetch downloads SimC's tables and data_enums.hh at that branch, tag or commit into
$KHADBOT_DATA_DIR/simc/<commit>/ (once per commit); pass a commit, so the file names the data it came from.
--simc-dir reads a directory holding the same files. Either way the codes in khadbot.simc.codes are checked
against that data_enums.hh first, and the script stops on any mismatch. The format is in
docs/encounter/cooldown-registries.md.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from khadbot.config import get_config
from khadbot.encounter.config_files import (
    DEFAULT_COOLDOWN_BUILDS_PATH,
    DEFAULT_COOLDOWN_SPECS_PATH,
    DEFAULT_DEFENSIVE_COOLDOWNS_PATH,
    DEFAULT_OFFENSIVE_COOLDOWNS_PATH,
    DEFAULT_SPELL_REACH_PATH,
    DEFAULT_UTILITY_COOLDOWNS_PATH,
    CooldownCategory,
    CooldownRegistry,
    ReplayUtility,
    load_cooldowns,
    load_replay_utility,
    parse_cooldown_builds,
    parse_cooldown_specs,
    parse_spell_reach,
)
from khadbot.simc import codes
from khadbot.simc.client_data import CLASS_NAMES, ClientData, load_client_data
from khadbot.simc.fetch import ENUM_HEADER, fetch_tables
from khadbot.simc.modifiers import (
    Modifier,
    area_spell,
    cooldown_hasted,
    cooldown_modifiers,
    reach_modifiers,
    spell_class,
)

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_CLASS_IDS = {name: class_id for class_id, name in CLASS_NAMES.items()}

# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _modifier_row(data: ClientData, m: Modifier) -> dict[str, Any]:
    t = m.touch
    row: dict[str, Any] = {
        "spell_id": t.source_spell_id,
        "name": data.spells[t.source_spell_id].name,
        "source": m.source,
    }
    if m.source == "talent":
        row["node_entry"] = m.node_entry
        if m.max_ranks and m.max_ranks > 1:
            row["ranks"] = m.max_ranks
    if m.source == "set":
        row["set_id"], row["pieces"] = m.set_id, m.pieces
    if m.spec_ids:
        row["spec_ids"] = list(m.spec_ids)
    row["via"], row["kind"] = t.via, t.kind
    if t.value is not None:
        row["value"] = _number(t.value)
    row["proc"] = t.proc
    if t.effect_spell_id != t.source_spell_id:
        row["effect_spell_id"] = t.effect_spell_id
    return row


def _sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        ("talent", "set", "baseline").index(row["source"]),
        row.get("node_entry") or row.get("set_id") or 0,
        row.get("pieces") or 0,
        row["spell_id"],
        row.get("spec_ids", []),
        row.get("effect_spell_id") or 0,
        row["kind"],
        row.get("value") or 0,
    )


def build_entry(
    data: ClientData, category: CooldownCategory, spell_id: int, name: str, class_name: str, cast_ids: list[int]
) -> dict[str, Any]:
    """One spell's row; ``cast_ids`` are the other IDs its casts are logged under, whose modifiers count too."""
    ids = [spell_id, *cast_ids]
    class_id = spell_class(data, spell_id) or _CLASS_IDS.get(class_name)
    spell = data.spells.get(spell_id)
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}
    hasted: bool | None = None
    if class_id is not None:
        for target in ids:
            for m in cooldown_modifiers(data, target, class_id):
                if m.touch.source_spell_id in ids:  # one of the entry's own IDs, not a modifier of it
                    continue
                row = _modifier_row(data, m)
                rows.setdefault(tuple(sorted((k, str(v)) for k, v in row.items())), row)
        hasted = cooldown_hasted(data, spell_id, class_id)
    baseline: list[int] | None = None
    for target in ids:
        if target in data.baseline_spells:
            specs = data.baseline_spells[target][1]
            baseline = [] if not specs or baseline == [] else sorted(set(baseline or []) | specs)
    return {
        "spell_id": spell_id,
        "name": name,
        "category": category,
        "class": class_name,
        "cooldown_ms": max(spell.cooldown_ms, spell.category_cooldown_ms) if spell else None,
        "charge_cooldown_ms": spell.charge_cooldown_ms if spell else None,
        "charges": max(spell.charges, 1) if spell else None,
        "hasted": hasted,
        "talents": sorted({t.node_entry for t in data.traits if t.spell_id in ids or t.overridden_by in ids}),
        "replaced_by": sorted({t.node_entry for t in data.traits if t.replaces in ids}),
        "baseline_spec_ids": baseline,
        "modifiers": sorted(rows.values(), key=_sort_key),
    }


def build_file(data: ClientData, registries: list[CooldownRegistry], commit: str) -> dict[str, Any]:
    """The whole file's data, spells sorted by ID."""
    spells = [
        build_entry(data, r.category, c.spell_id, c.name, c.class_name, c.cast_spell_ids)
        for r in registries
        for c in r.cooldowns
    ]
    return {"simc_commit": commit, "wow_build": data.build, "spells": sorted(spells, key=lambda s: s["spell_id"])}


def build_specs(data: ClientData, defensive: CooldownRegistry, commit: str) -> dict[str, Any]:
    """
    The specs file's data: for each raid and external defensive, the specs that have it or can take a talent for it.

    ``spec_ids`` is None when any ID the spell is cast under is missing from the data or belongs to another class.
    Personal cooldowns are left out: the data gives Celestial Conduit's logged ID to Mistweavers alone, and
    Windwalkers' casts are logged under it too.
    """
    rows = []
    for c in sorted(defensive.cooldowns, key=lambda c: c.spell_id):
        if c.target == "personal":
            continue
        known = [data.player_spells.get(i) for i in (c.spell_id, *c.cast_spell_ids)]
        owners = [k for k in known if k is not None and k[0] == _CLASS_IDS.get(c.class_name)]
        specs: list[int] | None = None
        if len(owners) == len(known):
            specs = [] if any(not s for _, s in owners) else sorted({i for _, s in owners for i in s})
        rows.append({"spell_id": c.spell_id, "name": c.name, "class": c.class_name, "spec_ids": specs})
    return {"simc_commit": commit, "wow_build": data.build, "spells": rows}


def build_reach_entry(data: ClientData, spell_id: int, name: str, class_name: str | None) -> dict[str, Any]:
    """One spell's reach row. Its base values are None when it has none or is missing from the data."""
    spell = data.spells.get(spell_id)
    class_id = _CLASS_IDS.get(class_name or "") or spell_class(data, spell_id)
    area = area_spell(data, spell_id)
    base = {
        "range": spell.range_yd if spell and spell.range_yd > 0 else None,
        "duration": spell.duration_ms if spell and spell.duration_ms > 0 else None,
        "radius": area[1] if area else None,
    }
    rows: dict[str, dict[str, Any]] = {}
    for m in reach_modifiers(data, spell_id, area[0] if area else None, class_id) if class_id else ():
        if base[m.touch.kind.split("_")[0]] is not None:  # nothing to change otherwise
            row = _modifier_row(data, m)
            rows.setdefault(str(row), row)
    return {
        "spell_id": spell_id,
        "name": name,
        "class": class_name or CLASS_NAMES.get(class_id or 0, "Unknown"),
        "range_yd": _number(base["range"]) if base["range"] is not None else None,
        "duration_ms": int(base["duration"]) if base["duration"] is not None else None,
        "radius_yd": _number(base["radius"]) if base["radius"] is not None else None,
        "area_spell_id": area[0] if area else None,
        "modifiers": sorted(rows.values(), key=_sort_key),
    }


def build_spec_spells(data: ClientData, classes: set[str]) -> list[dict[str, Any]]:
    """The spells only some specs of each class have, grouped by those specs."""
    groups: dict[tuple[str, tuple[int, ...]], list[int]] = {}
    for spell_id, (class_id, specs) in sorted(data.player_spells.items()):
        if specs and CLASS_NAMES[class_id] in classes:
            groups.setdefault((CLASS_NAMES[class_id], tuple(sorted(specs))), []).append(spell_id)
    return [
        {"class": name, "spec_ids": list(specs), "spell_ids": spells}
        for (name, specs), spells in sorted(groups.items())
    ]


def build_reach(data: ClientData, utility: ReplayUtility, defensive: CooldownRegistry, commit: str) -> dict[str, Any]:
    """
    The reach file's data: the replay's placed spells, grips and announced spells, and the raid and external
    defensives, sorted by ID. ``spec_spells`` covers the classes with a placed spell that some of their specs change.
    """
    listed: dict[int, tuple[str, str | None]] = {}
    for entry in (*utility.placed, *(c for c in defensive.cooldowns if c.target != "personal")):
        listed.setdefault(entry.spell_id, (entry.name, entry.class_name))
    for other in (*utility.grips, *utility.announce):
        listed.setdefault(other.spell_id, (other.name, None))
    spells = [build_reach_entry(data, spell_id, *names) for spell_id, names in sorted(listed.items())]
    placed = {e.spell_id for e in utility.placed}
    by_spec = {s["class"] for s in spells if s["spell_id"] in placed and any(m.get("spec_ids") for m in s["modifiers"])}
    return {
        "simc_commit": commit,
        "wow_build": data.build,
        "spells": spells,
        "spec_spells": build_spec_spells(data, by_spec),
    }


def reach_header(commit: str, build: str) -> str:
    return (
        "# Generated by scripts/data/build_cooldown_builds.py; do not edit. Regenerate:\n"
        f"#   uv run python scripts/data/build_cooldown_builds.py --fetch {commit}\n"
        f"# From SimC commit {commit} (WoW build {build}).\n"
        "# How far the replay's spells and the raid and external defensives reach, how long they last, and what changes\n"
        "# that. Only the replay's ETag hashes it. Format: docs/encounter/cooldown-registries.md. Values are before\n"
        "# modifiers and unverified in game; a modifier with proc: true can't be valued exactly.\n"
    )


def specs_header(commit: str, build: str) -> str:
    return (
        "# Generated by scripts/data/build_cooldown_builds.py; do not edit. Regenerate:\n"
        f"#   uv run python scripts/data/build_cooldown_builds.py --fetch {commit}\n"
        f"# From SimC commit {commit} (WoW build {build}).\n"
        "# The specs that can have each raid and external defensive: [] every spec of the class, null not in the\n"
        "# data. In no hash, so changing it leaves reviews current. Format: docs/encounter/cooldown-registries.md.\n"
    )


def header(commit: str, build: str) -> str:
    return (
        "# Generated by scripts/data/build_cooldown_builds.py; do not edit. Regenerate:\n"
        f"#   uv run python scripts/data/build_cooldown_builds.py --fetch {commit}\n"
        f"# From SimC commit {commit} (WoW build {build}).\n"
        "# Format: docs/encounter/cooldown-registries.md. Values are SimC's client data, before modifiers and\n"
        "# unverified in game; a modifier with proc: true can't be valued exactly.\n"
    )


def summary(file: dict[str, Any]) -> str:
    mods = [m for s in file["spells"] for m in s["modifiers"]]
    proc = sum(m["proc"] for m in mods)
    return (
        f"{len(file['spells'])} spells ({sum(s['cooldown_ms'] is None for s in file['spells'])} not in the data), "
        f"{len(mods)} modifiers: {len(mods) - proc} static, {proc} proc"
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fetch", metavar="REF", help="SimC branch, tag or commit to download (pass a commit)")
    source.add_argument("--simc-dir", type=Path, help="Directory holding SimC's tables and data_enums.hh")
    parser.add_argument("--commit", help="The SimC commit --simc-dir holds (default: the directory's name)")
    parser.add_argument("--defensive", type=Path, default=DEFAULT_DEFENSIVE_COOLDOWNS_PATH)
    parser.add_argument("--offensive", type=Path, default=DEFAULT_OFFENSIVE_COOLDOWNS_PATH)
    parser.add_argument("--utility", type=Path, default=DEFAULT_UTILITY_COOLDOWNS_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_COOLDOWN_BUILDS_PATH)
    parser.add_argument("--specs-out", type=Path, default=DEFAULT_COOLDOWN_SPECS_PATH)
    parser.add_argument("--reach-out", type=Path, default=DEFAULT_SPELL_REACH_PATH)
    args = parser.parse_args()
    load_dotenv()

    if args.fetch:
        root = Path(get_config().encounter.data_dir) / "simc"
        simc_dir, commit = fetch_tables(args.fetch, root, progress=lambda name: print(f"downloading {name}"))
    else:
        simc_dir, commit = args.simc_dir, args.commit or args.simc_dir.resolve().name
    if not _COMMIT.match(commit):
        raise SystemExit(f"{commit!r} is not a SimC commit; pass --commit")
    problems = codes.check_codes((simc_dir / ENUM_HEADER).read_text(encoding="utf-8"))
    if problems:
        raise SystemExit("khadbot.simc.codes disagrees with data_enums.hh:\n" + "\n".join(problems))

    data = load_client_data(simc_dir)
    registries = [
        load_cooldowns("defensive", args.defensive),
        load_cooldowns("offensive", args.offensive),
        load_cooldowns("utility", args.utility),
    ]
    file = build_file(data, registries, commit)
    parse_cooldown_builds(file, registries)  # what the loader will read back
    specs = build_specs(data, registries[0], commit)
    parse_cooldown_specs(specs, registries[0])
    utility = load_replay_utility()
    reach = build_reach(data, utility, registries[0], commit)
    parse_spell_reach(reach, utility)
    for out, head, content, flow in (
        (args.out, header(commit, data.build), file, False),
        (args.specs_out, specs_header(commit, data.build), specs, False),
        (args.reach_out, reach_header(commit, data.build), reach, None),  # None: a row's modifiers one to a line
    ):
        text = head + yaml.safe_dump(content, sort_keys=False, allow_unicode=True, width=120, default_flow_style=flow)
        out.write_text(text, encoding="utf-8")
    print(summary(file))
    print(f"wrote {args.out}, {args.specs_out} and {args.reach_out}")


if __name__ == "__main__":
    main()
