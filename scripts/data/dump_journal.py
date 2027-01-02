"""
scripts/data/dump_journal.py

Dump a raid's Dungeon Journal from the installed game's data tables into one Markdown file per encounter, for
drafting encounter files (`docs/encounter/ptr-drafting.md`). The output holds Blizzard's full journal text, so it goes
under ``KHADBOT_DATA_DIR/journal/<build>/`` (gitignored) and is deleted once the raid's files are drafted (DATA-9 in
`docs/decisions/game-data.md`).

Each file has the encounter's IDs (``DungeonEncounterID`` is the live WCL encounter ID), its creatures, then the
section tree: per section its spell ID, difficulties, icon flags (tank, deadly, interruptible, ...) and text, with
spell links and ``$@spellname`` references resolved to "Name (ID)". ``$s1``-style tooltip values stay unresolved.
``index.tsv`` lists the encounters.

    uv run python scripts/data/dump_journal.py --builds
    uv run python scripts/data/dump_journal.py --instance 1327 [--instance 1328] [--build 12.2.0.71601] [--product wowxptr]
    uv run python scripts/data/dump_journal.py --list-instances [--build ...]

Without ``--build`` it takes the product's installed build (``wowxptr`` is the PTR; ``wow`` is live); with it, an
installed build or one whose tables are all cached. ``--builds`` lists the installed ones. The tables are read once per
build into ``KHADBOT_DATA_DIR/client/<build>/`` and reused (``client_data.py``). Spell names come from ``Spell``, or
from ``SpellName`` for a build whose ``Spell`` has none.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: client_data.py
from client_data import (  # noqa: E402
    PRODUCTS,
    ClientDataError,
    export_tables,
    installed_builds,
    load,
    rows,
)

TABLES = (
    "JournalInstance",
    "JournalEncounter",
    "JournalEncounterSection",
    "JournalEncounterCreature",
    "JournalSectionXDifficulty",
    "Difficulty",
    "Spell",
)

# Icon flags in the order Blizzard's Encounter Journal UI indexes them (bit i = 1 << i).
ICON_FLAGS = (
    "tank", "dps", "healer", "heroic", "deadly", "important", "interruptible",
    "magic", "curse", "poison", "disease", "enrage", "mythic",
)  # fmt: skip

LINK = re.compile(r"\|c[0-9A-Fa-f]{8}\|Hspell:(\d+)\|h\[(.*?)\]\|h\|r")
SPELLNAME = re.compile(r"\$@spellname(\d+)")


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def clean(text: str, names: dict[str, str]) -> str:
    """Resolve spell links and ``$@spellname`` references to "Name (ID)", bullets to "- ", CRLF to LF."""
    text = LINK.sub(lambda m: f"{m.group(2)} ({m.group(1)})", text)
    text = SPELLNAME.sub(lambda m: f"{names.get(m.group(1), '?')} ({m.group(1)})", text)
    return text.replace("$bullet;", "- ").replace("\r\n", "\n")


def flags(value: str) -> str:
    v = int(value or 0)
    names = [n for i, n in enumerate(ICON_FLAGS) if v & (1 << i)]
    return f"{', '.join(names) or '-'} (raw {v})"


def slug(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_")


def spell_has_names(raw: Path) -> bool:
    """Whether this build's ``Spell`` table holds the names itself, rather than ``SpellName``."""
    return "Name_lang" in next(rows(raw, "Spell"), {})


def spell_rows(raw: Path) -> dict[str, dict[str, str]]:
    """The ``Spell`` rows by ID, each with its ``Name_lang`` wherever the build keeps it."""
    spells = {r["ID"]: r for r in load(raw, "Spell")}
    if not spell_has_names(raw):
        for r in rows(raw, "SpellName"):
            if r["ID"] in spells:
                spells[r["ID"]]["Name_lang"] = r["Name_lang"]
    return spells


def render(raw: Path, out: Path, instance_ids: set[str]) -> list[str]:
    """Write one Markdown file per encounter of the instances and ``index.tsv``; return the index rows."""
    out.mkdir(parents=True, exist_ok=True)
    diff_name = {r["ID"]: r["Name_lang"] for r in load(raw, "Difficulty")}
    sec_diffs: dict[str, list[str]] = defaultdict(list)
    for r in load(raw, "JournalSectionXDifficulty"):
        sec_diffs[r["JournalEncounterSectionID"]].append(diff_name.get(r["DifficultyID"], r["DifficultyID"]))
    sections = load(raw, "JournalEncounterSection")
    by_id = {s["ID"]: s for s in sections}
    spells = spell_rows(raw)
    names = {k: v["Name_lang"] for k, v in spells.items() if "Name_lang" in v}
    creatures = load(raw, "JournalEncounterCreature")
    encounters = sorted(
        (e for e in load(raw, "JournalEncounter") if e["JournalInstanceID"] in instance_ids),
        key=lambda e: (e["JournalInstanceID"], int(e["OrderIndex"])),
    )
    index = []
    for e in encounters:
        lines = [
            f"# {e['Name_lang']}",
            "",
            f"Journal encounter {e['ID']}, DungeonEncounterID {e['DungeonEncounterID']} (WCL encounter ID), "
            f"journal instance {e['JournalInstanceID']}, order {e['OrderIndex']}.",
            "",
            clean(e["Description_lang"], names),
            "",
        ]
        cs = sorted((c for c in creatures if c["JournalEncounterID"] == e["ID"]), key=lambda c: int(c["OrderIndex"]))
        if cs:
            lines += ["Creatures: " + "; ".join(c["Name_lang"] for c in cs), ""]

        def walk(sid: str, depth: int, lines: list[str] = lines) -> None:
            seen: set[str] = set()
            while sid and sid != "0" and sid in by_id and sid not in seen:
                seen.add(sid)
                s = by_id[sid]
                spell_id = s["SpellID"] if s["SpellID"] not in ("", "0") else ""
                sp = spells.get(spell_id, {})
                title = sp.get("Name_lang") or s["Title_lang"] or "(untitled)"
                internal = f" (journal title: {s['Title_lang']})" if sp and s["Title_lang"] else ""
                lines.append(f"{'#' * min(depth + 2, 6)} {title}{internal}")
                lines.append(
                    f"section {sid}, type {s['Type']}{f' spell {spell_id}' if spell_id else ''}; "
                    f"difficulties: {', '.join(sec_diffs.get(sid, [])) or 'all'}; "
                    f"icon flags: {flags(s['IconFlags'])}; flags {s['Flags']}"
                )
                body = s["BodyText_lang"] or sp.get("Description_lang", "")
                if body:
                    lines.extend(["", clean(body, names)])
                if sp.get("AuraDescription_lang"):
                    lines.extend(["", "Aura: " + clean(sp["AuraDescription_lang"], names)])
                lines.append("")
                walk(s["FirstChildSectionID"], depth + 1)
                sid = s["NextSiblingSectionID"]

        walk(e["FirstSectionID"], 0)
        name = f"{e['JournalInstanceID']}-{int(e['OrderIndex']):02d}-{slug(e['Name_lang'])}.md"
        (out / name).write_text("\n".join(lines), encoding="utf-8")
        n = sum(1 for s in sections if s["JournalEncounterID"] == e["ID"])
        index.append(
            f"{e['JournalInstanceID']}\t{e['OrderIndex']}\t{e['ID']}\t{e['DungeonEncounterID']}\t{n}\t"
            f"{e['Name_lang']}\t{name}"
        )
    header = "instance\torder\tjournal_id\twcl_encounter_id\tsections\tname\tfile\n"
    (out / "index.tsv").write_text(header + "\n".join(index) + "\n", encoding="utf-8")
    return index


def instances(raw: Path) -> list[str]:
    """Every journal instance with at least one encounter, as "ID<TAB>name", highest ID (newest) first."""
    used = {e["JournalInstanceID"] for e in load(raw, "JournalEncounter")}
    listed = [r for r in load(raw, "JournalInstance") if r["ID"] in used]
    return [f"{r['ID']}\t{r['Name_lang']}" for r in sorted(listed, key=lambda r: -int(r["ID"]))]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--product", default="wowxptr", help="game product: wowxptr (PTR) or wow (live)")
    p.add_argument("--build", help="client build, e.g. 12.2.0.71601 (default: the product's installed one)")
    p.add_argument("--builds", action="store_true", help="list the installed builds and exit")
    p.add_argument("--list-instances", action="store_true", help="list journal instances and exit")
    p.add_argument("--instance", action="append", default=[], help="journal instance ID to dump (repeatable)")
    p.add_argument("--out", type=Path, help="output folder (default: KHADBOT_DATA_DIR/journal/<build>)")
    args = p.parse_args(argv)
    load_dotenv()
    from khadbot.config import EncounterConfig

    try:
        if args.builds:
            print("\n".join(str(b) for product, b in installed_builds().items() if product in PRODUCTS))
            return 0
        tables = export_tables(TABLES, product=args.product, build=args.build)
        if not spell_has_names(tables.raw):
            export_tables(["SpellName"], product=args.product, build=tables.build)
    except ClientDataError as exc:
        print(exc, file=sys.stderr)
        return 1
    raw = tables.raw
    out = args.out or Path(EncounterConfig().data_dir) / "journal" / tables.build
    if args.list_instances or not args.instance:
        print("\n".join(instances(raw)))
        return 0
    print("\n".join(render(raw, out, set(args.instance))))
    print(f"wrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
