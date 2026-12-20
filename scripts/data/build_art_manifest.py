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

It also writes the floor registry, ``config/registries/floors.yaml`` (loaded by ``khadbot.api.floors``): every floor
(``UiMap``) of the raids that have encounter files, found by the raid's name, with its world bounds
(``UiMapAssignment``), its 12 world map tiles (``UiMapXMapArt``, ``UiMapArtTile``) and the minimap textures under the
bounds, read from the ``MAID`` chunk of the raid map's WDT file (``Map.WdtFileDataID``), fetched from wago.tools into
``KHADBOT_DATA_DIR/wago/wdt/``. A floor is taken from the live build, else the PTR. ``docs/wcl/positions.md``,
"Map coordinates and floor art", explains the tables.
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: wago.py
from wago import Row, builds, client, download, rows  # noqa: E402

from khadbot.api.floors import GRID, WORLD_MAP_TILES, tile_span  # noqa: E402
from khadbot.errors import ConfigurationError  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "config" / "registries" / "art_files.yaml"
DEFAULT_FLOORS_OUT = REPO / "config" / "registries" / "floors.yaml"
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
# Floors
# ---------------------------------------------------------------------------

# Floors a raid's bosses are fought on that the raid's name does not find: Nymrissa Wavecaller's pull (encounter 3379)
# is recorded on UiMap 2632, "The Tidebound Grotto". The ID is the ``mapID`` of those recorded position samples;
# everything else about the floor is read from the client tables like the rest.
EXTRA_FLOORS = (2632,)

Source = Callable[[str], Iterable[Row]]
FetchFile = Callable[[int], bytes]


def _float(value: str | None) -> float:
    return float(value) if value else 0.0


def _num(value: float) -> int | float:
    """A whole number as an int, so ``980.0`` is written ``980``."""
    return int(value) if value == int(value) else value


def raid_names(zone_names: Iterable[str]) -> list[str]:
    """The raids' in-game names from WCL zone names: a trailing ``(PTR)`` and the like is dropped."""
    return sorted({re.sub(r"\s*\([^)]*\)\s*$", "", n) for n in zone_names})


def maid_minimaps(wdt: bytes) -> dict[tuple[int, int], int]:
    """
    (row, col) -> minimap file ID of every terrain tile with a minimap, from a WDT file's ``MAID`` chunk.

    ``MAID`` holds eight file IDs per tile of the 64 x 64 grid, row-major; the eighth is the minimap texture, 0 for
    a tile without one.

    Raises:
        ConfigurationError: The file has no ``MAID`` chunk of the right size.
    """
    pos = 0
    while pos + 8 <= len(wdt):
        tag = wdt[pos : pos + 4][::-1]
        (size,) = struct.unpack_from("<I", wdt, pos + 4)
        if tag == b"MAID":
            if size != GRID * GRID * 8 * 4 or pos + 8 + size > len(wdt):
                raise ConfigurationError(f"WDT MAID chunk has {size} bytes, expected {GRID * GRID * 32}")
            ids = struct.unpack_from(f"<{GRID * GRID * 8}I", wdt, pos + 8)
            return {(i // GRID, i % GRID): ids[i * 8 + 7] for i in range(GRID * GRID) if ids[i * 8 + 7]}
        pos += 8 + size
    raise ConfigurationError("WDT file has no MAID chunk")


def floors_from(
    source: Source, names: Iterable[str], fetch: FetchFile, skip: Iterable[int] = (), extra: Iterable[int] = ()
) -> dict[int, dict]:
    """
    The floors of the raids called ``names`` in one build's tables, by ``UiMap`` ID, without those in ``skip``.

    A floor is a ``UiMap`` named after the raid that has a ``UiMapAssignment``, or one of the ``extra`` IDs (floors a
    raid's bosses are fought on that carry another name). Its bounds and ``MapID`` come from the
    assignment with the lowest ``OrderIndex`` (a floor's other assignments repeat it); its world map tiles are the 12
    ``UiMapArtTile`` rows of its ``UiMapXMapArt`` art, row-major; its minimap tiles are the map's WDT minimaps that
    overlap the bounds.

    Raises:
        ConfigurationError: A floor has no art, not 12 tiles, or an assignment on a map other than its first's.
    """
    wanted_names, skipped, extras = set(names), set(skip), set(extra)
    ui_maps = {
        _int(r["ID"]): r["Name_lang"]
        for r in source("UiMap")
        if r["Name_lang"] in wanted_names or _int(r["ID"]) in extras
    }
    ui_maps = {i: n for i, n in ui_maps.items() if i not in skipped}
    if not ui_maps:
        return {}
    first: dict[int, tuple[int, Row]] = {}
    for r in source("UiMapAssignment"):
        ui = _int(r["UiMapID"])
        if ui in ui_maps:
            order = _int(r["OrderIndex"])
            if ui in first and _int(r["MapID"]) != _int(first[ui][1]["MapID"]):
                raise ConfigurationError(f"UiMap {ui} is assigned to more than one map")
            if ui not in first or order < first[ui][0]:
                first[ui] = (order, r)
    art = {_int(r["UiMapID"]): _int(r["UiMapArtID"]) for r in source("UiMapXMapArt") if _int(r["UiMapID"]) in first}
    art_ids = set(art.values())
    tiles: dict[int, dict[tuple[int, int], int]] = {}
    for r in source("UiMapArtTile"):
        if _int(r["UiMapArtID"]) in art_ids and _int(r["LayerIndex"]) == 0:
            tiles.setdefault(_int(r["UiMapArtID"]), {})[(_int(r["RowIndex"]), _int(r["ColIndex"]))] = _int(
                r["FileDataID"]
            )
    wdts = {_int(r["ID"]): _int(r["WdtFileDataID"]) for r in source("Map")}
    minimaps: dict[int, dict[tuple[int, int], int]] = {}

    out: dict[int, dict] = {}
    for ui in sorted(first):
        row = first[ui][1]
        map_id = _int(row["MapID"])
        grid = tiles.get(art.get(ui, -1), {})
        if sorted(grid) != [(r, c) for r in range(3) for c in range(4)] or not all(grid.values()):
            raise ConfigurationError(f"UiMap {ui} ({ui_maps[ui]}) has no complete 3 x 4 world map ({len(grid)} tiles)")
        if map_id not in minimaps:
            if not wdts.get(map_id):
                raise ConfigurationError(f"Map {map_id} has no WDT file")
            minimaps[map_id] = maid_minimaps(fetch(wdts[map_id]))
        b = {
            "min_x": _num(_float(row["Region_0"])),
            "min_y": _num(_float(row["Region_1"])),
            "max_x": _num(_float(row["Region_3"])),
            "max_y": _num(_float(row["Region_4"])),
        }
        under = []
        for (r, c), fdid in sorted(minimaps[map_id].items()):
            lo_x, lo_y, hi_x, hi_y = tile_span(r, c)
            if lo_x < b["max_x"] and hi_x > b["min_x"] and lo_y < b["max_y"] and hi_y > b["min_y"]:
                under.append({"row": r, "col": c, "fdid": fdid})
        out[ui] = {
            "name": ui_maps[ui],
            "map_id": map_id,
            "bounds": b,
            "world_map_tiles": [grid[(r, c)] for r in range(3) for c in range(4)],
            "minimap_tiles": under,
        }
    assert all(len(f["world_map_tiles"]) == WORLD_MAP_TILES for f in out.values())
    return out


def resolve_floors(
    names: Iterable[str], sources: Iterable[Source], fetch: FetchFile, extra: Iterable[int] = ()
) -> dict[int, dict]:
    """Every floor of the raids, each taken from the first build (live, then PTR) that has it, sorted by ID."""
    names = list(names)
    found: dict[int, dict] = {}
    for source in sources:
        found.update(floors_from(source, names, fetch, skip=found, extra=extra))
    missing_raids = [n for n in names if not any(f["name"] == n for f in found.values())]
    missing_raids += [f"UiMap {i}" for i in extra if i not in found]
    if missing_raids:
        raise ConfigurationError(f"no floors found for: {', '.join(missing_raids)}")
    return dict(sorted(found.items()))


def render_floors(floors: Mapping[int, dict], live_build: str, ptr_build: str) -> str:
    """The floor registry as YAML text, floors by ID, so a rerun on the same builds gives no diff."""
    lines = [
        f"# Generated by scripts/data/build_art_manifest.py; do not edit. Regenerate: {REGENERATE}",
        "# Every floor (UiMap) of the raids with encounter files, from the game client's tables",
        '# (docs/wcl/positions.md, "Map coordinates and floor art"). Loaded by khadbot.api.floors.load_floors.',
        f"# Builds: wow {live_build}, then wowxptr {ptr_build} for floors live has none of.",
        "# bounds: world yards (X north, Y west). world_map_tiles: 12 file IDs, 3 rows of 4, row-major.",
        "# minimap_tiles: WDT MAID minimap file IDs by terrain tile (row, col) overlapping the bounds.",
    ]
    for ui, f in floors.items():
        b = f["bounds"]
        lines += [
            "",
            f"{ui}:",
            f"  name: {f['name']}",
            f"  map_id: {f['map_id']}",
            "  bounds: {" + ", ".join(f"{k}: {b[k]}" for k in ("min_x", "min_y", "max_x", "max_y")) + "}",
            f"  world_map_tiles: [{', '.join(map(str, f['world_map_tiles']))}]",
            "  minimap_tiles:",
        ]
        lines += [f"    - {{row: {t['row']}, col: {t['col']}, fdid: {t['fdid']}}}" for t in f["minimap_tiles"]]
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
    p.add_argument("--floors-out", type=Path, default=DEFAULT_FLOORS_OUT, help="floor registry to write")
    args = p.parse_args(argv)
    load_dotenv()
    from khadbot.config import EncounterConfig

    cache = args.cache or Path(EncounterConfig().data_dir) / "wago"
    ids = wanted()
    from khadbot.encounter.config_files import load_all_encounters

    raids = raid_names(enc.zone.name for enc in load_all_encounters().values())
    with client() as http:
        live = args.live_build or builds(http, "wow")[0]
        ptr = args.ptr_build or builds(http, "wowxptr")[0]

        def source(build: str) -> Callable[[str], Iterable[Row]]:
            def table(name: str) -> Iterable[Row]:
                download(http, build, cache / build, [name])
                return rows(cache / build, name)

            return table

        manifest = resolve(ids, [source(live), source(ptr)])

        def fetch_wdt(fdid: int) -> bytes:
            from upload_art import download as download_file

            path = cache / "wdt" / f"{fdid}.wdt"
            if not path.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                data = download_file(http, fdid)
                tmp = path.with_suffix(".wdt.tmp")
                tmp.write_bytes(data)
                tmp.replace(path)
            return path.read_bytes()

        floors = resolve_floors(raids, [source(live), source(ptr)], fetch_wdt, EXTRA_FLOORS)
    args.floors_out.write_text(render_floors(floors, live, ptr), encoding="utf-8", newline="\n")
    for ui, f in floors.items():
        print(
            f"floor {ui} {f['name']}: {len(f['world_map_tiles'])} world map tiles, {len(f['minimap_tiles'])} minimap tiles"
        )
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
