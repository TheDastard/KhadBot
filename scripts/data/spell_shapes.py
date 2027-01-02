"""
scripts/data/spell_shapes.py

The cone angle, line width and radius the client states for the abilities of a raid's encounter files, for the
season's file (``docs/encounter/midnight-season-2.md``). It reads the installed game's data tables
(``SpellTargetRestrictions``, ``SpellEffect``, ``SpellRadius``), with spell names from ``Spell``, or from ``SpellName``
for a build whose ``Spell`` has none.

Each ability ID in a file is followed through the spells it triggers. A row is printed for every spell in that chain
that states a cone or a width, with the radii of its effects, and for every one whose sizes differ between raid
difficulties, with each difficulty's. The spells that trigger a logged ID are looked at for that too: the size is often
theirs ("triggers <ID>"). A difference in a radius over ``WHOLE_ROOM_YD`` is left out. ``--name`` also prints every spell of that exact name
that has a shape, a radius or an area trigger, for a shape the logged ID doesn't lead to.

    uv run python scripts/data/spell_shapes.py config/encounters/53-the_venomous_abyss [--product wowxptr] \\
        [--build 12.1.7.71586] [--name "Toxic Incubation"]

Without ``--build`` it takes the product's installed build (``wow``, live, unless ``--product`` says ``wowxptr``, the
PTR); with it, an installed build or one whose tables are all cached. The tables are read once per build into
``KHADBOT_DATA_DIR/client/<build>/`` and reused (``client_data.py``).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import yaml
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling modules: client_data.py, dump_journal.py
from client_data import PRODUCTS, ClientDataError, Row, export_tables, rows  # noqa: E402
from dump_journal import spell_has_names  # noqa: E402

TABLES = ("Spell", "SpellEffect", "SpellRadius", "SpellTargetRestrictions")

# SpellEffect's "create area trigger" effect and aura: the shape then lives on the server, not in these tables.
AREA_TRIGGER_EFFECT = "179"
AREA_TRIGGER_AURA = "395"

# The client's IDs of the raid difficulties. A spell's row for one replaces its row for "0", any difficulty.
RAID = {"normal": "14", "heroic": "15", "mythic": "16"}
WHOLE_ROOM_YD = 100


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


class Spells:
    """The parts of the client's spell tables that give a spell its shape."""

    def __init__(self, raw: Path) -> None:
        names_table = "Spell" if spell_has_names(raw) else "SpellName"
        self.names = {int(r["ID"]): r["Name_lang"] for r in rows(raw, names_table)}
        self.radius = {r["ID"]: float(r["Radius"]) for r in rows(raw, "SpellRadius")}
        self.effects: defaultdict[int, list[Row]] = defaultdict(list)
        self.triggers: defaultdict[int, set[int]] = defaultdict(set)  # spell -> the spells that trigger it
        for r in rows(raw, "SpellEffect"):
            self.effects[int(r["SpellID"])].append(r)
            self.triggers[int(r["EffectTriggerSpell"])].add(int(r["SpellID"]))
        self.restrictions: defaultdict[int, list[Row]] = defaultdict(list)
        for r in rows(raw, "SpellTargetRestrictions"):
            self.restrictions[int(r["SpellID"])].append(r)

    def chain(self, spell_id: int) -> list[int]:
        """The spell and every spell it triggers, directly or indirectly, in the order found."""
        found = [spell_id]
        for current in found:  # grows while it is walked
            for effect in self.effects.get(current, []):
                triggered = int(effect["EffectTriggerSpell"])
                if triggered and triggered not in found:
                    found.append(triggered)
        return found

    def shapes(self, spell_id: int, difficulty: str) -> list[tuple[float, float]]:
        """The distinct (cone degrees, width) pairs the spell states on one difficulty."""
        found = [r for r in self.restrictions.get(spell_id, []) if r["DifficultyID"] in ("0", RAID[difficulty])]
        own = [r for r in found if r["DifficultyID"] != "0"] or found
        return sorted({p for r in own if any(p := (float(r["ConeDegrees"]), float(r["Width"])))})

    def radii(self, spell_id: int, difficulty: str) -> list[float]:
        """The distinct radii of the spell's effects on one difficulty, in yards."""
        by_index: dict[str, Row] = {}
        for effect in self.effects.get(spell_id, []):
            index, of = effect["EffectIndex"], effect["DifficultyID"]
            if of == RAID[difficulty] or (of == "0" and index not in by_index):
                by_index[index] = effect
        keys = ("EffectRadiusIndex_0", "EffectRadiusIndex_1")
        return sorted({self.radius[e[k]] for e in by_index.values() for k in keys if e[k] in self.radius})

    def sizes(self, spell_id: int, difficulty: str) -> str:
        shapes = " ".join(
            f"cone={cone:g}" * bool(cone) + " " * bool(cone and width) + f"width={width:g}" * bool(width)
            for cone, width in self.shapes(spell_id, difficulty)
        )
        radii = "/".join(f"{r:g}" for r in self.radii(spell_id, difficulty))
        return " ".join(p for p in (shapes, f"radius={radii}" if radii else "") if p)

    def differs(self, spell_id: int) -> bool:
        """Whether a size smaller than the whole room differs between the raid difficulties."""
        stated = {
            (tuple(self.shapes(spell_id, d)), tuple(r for r in self.radii(spell_id, d) if r <= WHOLE_ROOM_YD))
            for d in RAID
        }
        return len(stated) > 1

    def area_trigger(self, spell_id: int) -> bool:
        effects = self.effects.get(spell_id, [])
        return any(e["Effect"] == AREA_TRIGGER_EFFECT or e["EffectAura"] == AREA_TRIGGER_AURA for e in effects)

    def describe(self, spell_id: int) -> str:
        """The spell's sizes, once when every raid difficulty has the same, else one after another."""
        by_difficulty = {d: self.sizes(spell_id, d) for d in RAID}
        same = len(set(by_difficulty.values())) == 1
        sizes = by_difficulty["normal"] if same else ", ".join(f"{d} {s or 'none'}" for d, s in by_difficulty.items())
        return " ".join(p for p in (sizes, "area trigger" if self.area_trigger(spell_id) else "") if p)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def abilities(folder: Path) -> list[tuple[str, str, int]]:
    """(file name, mechanic name, ability ID) for every ability the folder's encounter files name, each ID once."""
    found: dict[tuple[str, int], str] = {}
    for path in sorted(folder.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for section in ("mechanics", "damage_windows", "ignored_abilities"):
            for entry in data.get(section) or []:
                for ability in entry.get("ability_ids") or [entry["ability_id"]] * ("ability_id" in entry):
                    found.setdefault((path.stem, ability), entry.get("name", ""))
    return [(stem, name, ability) for (stem, ability), name in found.items()]


def report(spells: Spells, folder: Path, names: list[str]) -> list[str]:
    lines = []
    for stem, mechanic, ability in abilities(folder):
        for spell_id in spells.chain(ability):
            if any(spells.shapes(spell_id, d) for d in RAID) or spells.differs(spell_id):
                via = f" via {ability}" if spell_id != ability else ""
                lines.append(f"{stem}: {mechanic} {spell_id}{via}: {spells.describe(spell_id)}")
        for parent in sorted(spells.triggers[ability]):
            if spells.differs(parent):
                lines.append(f"{stem}: {mechanic} {parent} triggers {ability}: {spells.describe(parent)}")
    for spell_id, name in sorted(spells.names.items()):
        if name in names and (described := spells.describe(spell_id)):
            lines.append(f"{name} {spell_id}: {described}")
    return lines


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path, help="a raid's encounter folder under config/encounters/")
    p.add_argument("--product", choices=PRODUCTS, default="wow", help="game product: wow (live) or wowxptr (PTR)")
    p.add_argument("--build", help="client build, e.g. 12.1.7.71586 (default: the product's installed one)")
    p.add_argument("--name", action="append", default=[], help="also print the spells of this name (repeatable)")
    args = p.parse_args(argv)
    load_dotenv()

    try:
        tables = export_tables(TABLES, product=args.product, build=args.build)
        if not spell_has_names(tables.raw):
            export_tables(["SpellName"], product=args.product, build=tables.build)
    except ClientDataError as exc:
        print(exc, file=sys.stderr)
        return 1
    raw = tables.raw
    print("\n".join(report(Spells(raw), args.folder, args.name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
