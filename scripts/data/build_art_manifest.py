"""
scripts/data/build_art_manifest.py

Write the art manifest, ``config/registries/art_files.yaml``: the game client file ID (FileDataID) of every image
KhadBot draws, read from wago.tools' published client tables (``docs/game-art.md``, "The art manifest"). The file is
loaded by ``khadbot.api.art_files``.

The IDs looked up are a fixed set, so no visitor can drive a lookup:

- ``portraits``: every ``journal_encounter_id`` in ``config/registries/boss_art.yaml``, from
  ``JournalEncounterCreature`` (the encounter's one row with a non-zero ``FileDataID``);
- ``achievements``: every ``kill_achievement_id`` there, from ``Achievement.IconFileID``;
- ``spells``: every cooldown file's ``spell_id``, every dispel spell (``config/registries/dispel_spells.yaml``) and
  every encounter file mechanic's icon ability (``icon_id``), from ``SpellMisc.SpellIconFileDataID`` (the row with ``DifficultyID`` 0, else the lowest ``DifficultyID``).

Each ID is looked up in the live build (``wow``) first and, when live has no file for it, in the PTR (``wowxptr``). An
ID neither has stays in the manifest as null. The tables are downloaded once per build into
``KHADBOT_DATA_DIR/wago/<build>/`` and reused; the PTR's only when live leaves an ID without a file.

    uv run python scripts/data/build_art_manifest.py [--live-build 12.1.7.71401] [--ptr-build 12.2.0.71371]

Without a build flag it takes each product's newest build. It prints the counts and every ID left without a file.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: wago.py
from wago import Row, builds, client, download, rows  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "config" / "registries" / "art_files.yaml"
REGENERATE = "uv run python scripts/data/build_art_manifest.py"

SECTIONS = ("portraits", "achievements", "spells")
TABLES = {"portraits": "JournalEncounterCreature", "achievements": "Achievement", "spells": "SpellMisc"}

Manifest = dict[str, dict[int, int | None]]


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def wanted() -> dict[str, set[int]]:
    """The IDs KhadBot draws art for, by section, read from the repo's registries and encounter files."""
    from khadbot.api.boss_art import load_boss_art
    from khadbot.encounter.config_files import load_all_encounters, load_cooldowns, load_dispel_spells

    bosses = load_boss_art().values()
    spells = {c.spell_id for cat in ("defensive", "offensive", "utility") for c in load_cooldowns(cat).cooldowns}
    spells |= set(load_dispel_spells().spell_ids())
    spells |= {m.icon_id for enc in load_all_encounters().values() for m in enc.mechanics}
    return {
        "portraits": {b.journal_encounter_id for b in bosses if b.journal_encounter_id is not None},
        "achievements": {b.kill_achievement_id for b in bosses if b.kill_achievement_id is not None},
        "spells": spells,
    }


# ---------------------------------------------------------------------------
# Table lookups: each returns the IDs it finds a non-zero file for, ID -> file ID
# ---------------------------------------------------------------------------


def _int(value: str | None) -> int:
    return int(value) if value else 0


def portrait_files(table: Iterable[Row], ids: set[int]) -> dict[int, int]:
    """Journal encounter ID -> portrait file: the encounter's creature row with a file (lowest ``OrderIndex``)."""
    best: dict[int, tuple[int, int]] = {}
    for r in table:
        encounter, fdid = _int(r["JournalEncounterID"]), _int(r["FileDataID"])
        if encounter in ids and fdid > 0:
            order = _int(r["OrderIndex"])
            if encounter not in best or order < best[encounter][0]:
                best[encounter] = (order, fdid)
    return {k: v[1] for k, v in best.items()}


def achievement_files(table: Iterable[Row], ids: set[int]) -> dict[int, int]:
    """Achievement ID -> its ``IconFileID``."""
    found = {}
    for r in table:
        achievement, fdid = _int(r["ID"]), _int(r["IconFileID"])
        if achievement in ids and fdid > 0:
            found[achievement] = fdid
    return found


def spell_files(table: Iterable[Row], ids: set[int]) -> dict[int, int]:
    """
    Spell ID -> ``SpellIconFileDataID`` of its ``SpellMisc`` row with ``DifficultyID`` 0, else the lowest one.

    A spell whose chosen row has no icon (0) is left out.
    """
    best: dict[int, tuple[int, int]] = {}
    for r in table:
        spell = _int(r["SpellID"])
        if spell in ids:
            difficulty = _int(r["DifficultyID"])
            if spell not in best or difficulty < best[spell][0]:
                best[spell] = (difficulty, _int(r["SpellIconFileDataID"]))
    return {k: v[1] for k, v in best.items() if v[1] > 0}


LOOKUPS: dict[str, Callable[[Iterable[Row], set[int]], dict[int, int]]] = {
    "portraits": portrait_files,
    "achievements": achievement_files,
    "spells": spell_files,
}


# ---------------------------------------------------------------------------
# Resolving across builds
# ---------------------------------------------------------------------------


def resolve(ids: Mapping[str, set[int]], sources: Iterable[Callable[[str], Iterable[Row]]]) -> Manifest:
    """
    Look every ID up in each source in turn, asking a later source only for what the earlier ones lacked.

    Args:
        ids: The wanted IDs by section.
        sources: One per build, in order of preference; each gives a table's rows by table name. A source is called
            only for the tables still needed.

    Returns:
        Every wanted ID by section, sorted, mapped to its file ID or ``None``.
    """
    found: dict[str, dict[int, int]] = {s: {} for s in SECTIONS}
    for source in sources:
        for section in SECTIONS:
            missing = set(ids.get(section, ())) - found[section].keys()
            if missing:
                found[section].update(LOOKUPS[section](source(TABLES[section]), missing))
    return {s: {i: found[s].get(i) for i in sorted(ids.get(s, ()))} for s in SECTIONS}


def missing(manifest: Manifest) -> dict[str, list[int]]:
    """The IDs with no file, by section."""
    return {s: [i for i, f in manifest[s].items() if f is None] for s in SECTIONS}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

_SECTION_COMMENTS = {
    "portraits": "Journal encounter ID: journal portrait file ID (boss_art.yaml's journal_encounter_id)",
    "achievements": "Achievement ID: icon file ID (boss_art.yaml's kill_achievement_id, the boss thumbnail)",
    "spells": "Spell ID: icon file ID (cooldown files' spell_id, dispel_spells.yaml, encounter files' mechanic icon abilities)",
}


def render(manifest: Manifest, live_build: str, ptr_build: str) -> str:
    """The manifest as YAML text, one ID per line, sorted, so a rerun on the same builds gives no diff."""
    lines = [
        f"# Generated by scripts/data/build_art_manifest.py; do not edit. Regenerate: {REGENERATE}",
        "# Game client file IDs (FileDataIDs) of the art KhadBot draws, from wago.tools' client tables",
        "# (docs/game-art.md). Loaded by khadbot.api.art_files.load_art_files.",
        f"# Builds: wow {live_build}, then wowxptr {ptr_build} for IDs live has no file for.",
        "# null: neither build has a file for the ID.",
    ]
    for section in SECTIONS:
        lines += ["", f"# {_SECTION_COMMENTS[section]}"]
        entries = manifest[section]
        if not entries:
            lines.append(f"{section}: {{}}")
            continue
        lines.append(f"{section}:")
        lines += [f"  {i}: {'null' if f is None else f}" for i, f in entries.items()]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live-build", help="wow build, e.g. 12.1.7.71401 (default: the newest)")
    p.add_argument("--ptr-build", help="wowxptr build, e.g. 12.2.0.71371 (default: the newest)")
    p.add_argument("--cache", type=Path, help="table cache folder (default: KHADBOT_DATA_DIR/wago)")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="manifest to write (default: the shipped one)")
    args = p.parse_args(argv)
    load_dotenv()
    from khadbot.config import EncounterConfig

    cache = args.cache or Path(EncounterConfig().data_dir) / "wago"
    ids = wanted()
    with client() as http:
        live = args.live_build or builds(http, "wow")[0]
        ptr = args.ptr_build or builds(http, "wowxptr")[0]

        def source(build: str) -> Callable[[str], Iterable[Row]]:
            def table(name: str) -> Iterable[Row]:
                download(http, build, cache / build, [name])
                return rows(cache / build, name)

            return table

        manifest = resolve(ids, [source(live), source(ptr)])

    args.out.write_text(render(manifest, live, ptr), encoding="utf-8", newline="\n")

    for section in SECTIONS:
        entries = manifest[section]
        found = sum(1 for f in entries.values() if f is not None)
        print(f"{section}: {len(entries)} IDs, {found} with a file, {len(set(entries.values()) - {None})} files")
    for section, gone in missing(manifest).items():
        if gone:
            print(f"{section} with no file: {', '.join(map(str, gone))}")
    print(f"wrote {args.out} (wow {live}, wowxptr {ptr})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
