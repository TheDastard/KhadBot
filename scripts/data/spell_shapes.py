"""
scripts/data/spell_shapes.py

The cone angle, line width and radius the client states for the abilities of a raid's encounter files, for the
season's file (``docs/encounter/midnight-season-2.md``). It reads the published game data tables (``SpellTargetRestrictions``,
``SpellEffect``, ``SpellRadius``); it never touches the game client (DATA-8 in `docs/decisions/game-data.md`).

Each ability ID in a file is followed through the spells it triggers. A row is printed for every spell in that chain
that states a cone or a width, with the radii of its effects. ``--name`` also prints every spell of that exact name
that has a shape, a radius or an area trigger, for a shape the logged ID doesn't lead to.

    uv run python scripts/data/spell_shapes.py config/encounters/53-the_venomous_abyss --build 12.1.7.71586 \\
        [--name "Toxic Incubation"]

Without ``--build`` it takes live's newest build. The tables (about 70 MB) are downloaded once into
``KHADBOT_DATA_DIR/wago/<build>/`` and reused.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import yaml
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: wago.py
from wago import Row, builds, client, download, rows  # noqa: E402

TABLES = ("SpellName", "SpellEffect", "SpellRadius", "SpellTargetRestrictions")

# SpellEffect's "create area trigger" effect and aura: the shape then lives on the server, not in these tables.
AREA_TRIGGER_EFFECT = "179"
AREA_TRIGGER_AURA = "395"


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


class Spells:
    """The parts of the client's spell tables that give a spell its shape."""

    def __init__(self, raw: Path) -> None:
        self.names = {int(r["ID"]): r["Name_lang"] for r in rows(raw, "SpellName")}
        self.radius = {r["ID"]: float(r["Radius"]) for r in rows(raw, "SpellRadius")}
        self.effects: defaultdict[int, list[Row]] = defaultdict(list)
        for r in rows(raw, "SpellEffect"):
            self.effects[int(r["SpellID"])].append(r)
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

    def shapes(self, spell_id: int) -> list[tuple[float, float]]:
        """The distinct (cone degrees, width) pairs the spell states, over its difficulties."""
        stated = {(float(r["ConeDegrees"]), float(r["Width"])) for r in self.restrictions.get(spell_id, [])}
        return sorted(pair for pair in stated if any(pair))

    def radii(self, spell_id: int) -> list[float]:
        """The distinct radii of the spell's effects, in yards."""
        keys = ("EffectRadiusIndex_0", "EffectRadiusIndex_1")
        return sorted({self.radius[e[k]] for e in self.effects.get(spell_id, []) for k in keys if e[k] in self.radius})

    def area_trigger(self, spell_id: int) -> bool:
        effects = self.effects.get(spell_id, [])
        return any(e["Effect"] == AREA_TRIGGER_EFFECT or e["EffectAura"] == AREA_TRIGGER_AURA for e in effects)

    def describe(self, spell_id: int) -> str:
        shapes = " ".join(
            f"cone={cone:g}" * bool(cone) + " " * bool(cone and width) + f"width={width:g}" * bool(width)
            for cone, width in self.shapes(spell_id)
        )
        radii = "/".join(f"{r:g}" for r in self.radii(spell_id))
        parts = [shapes, f"radius={radii}" if radii else "", "area trigger" if self.area_trigger(spell_id) else ""]
        return " ".join(p for p in parts if p)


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
            if spells.shapes(spell_id):
                via = f" via {ability}" if spell_id != ability else ""
                lines.append(f"{stem}: {mechanic} {spell_id}{via}: {spells.describe(spell_id)}")
    for spell_id, name in sorted(spells.names.items()):
        if name in names and (described := spells.describe(spell_id)):
            lines.append(f"{name} {spell_id}: {described}")
    return lines


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path, help="a raid's encounter folder under config/encounters/")
    p.add_argument("--build", help="live client build, e.g. 12.1.7.71586 (default: the newest)")
    p.add_argument("--name", action="append", default=[], help="also print the spells of this name (repeatable)")
    p.add_argument("--out", type=Path, help="table folder (default: KHADBOT_DATA_DIR/wago/<build>)")
    args = p.parse_args(argv)
    load_dotenv()
    from khadbot.config import EncounterConfig

    with client() as http:
        build = args.build or builds(http, "wow")[0]
        raw = args.out or Path(EncounterConfig().data_dir) / "wago" / build
        download(http, build, raw, TABLES)
    print("\n".join(report(Spells(raw), args.folder, args.name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
