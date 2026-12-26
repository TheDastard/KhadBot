"""
simc/client_data.py

Read SimulationCraft's generated client data: spells, their effects, and which class and spec owns each
player spell.

SimC generates C++ tables from the game client's DB2 files for each build
(``engine/dbc/generated/`` in the SimC repository). This module reads six of them:

    sc_spell_data.inc          spells (cooldowns, charges, durations, ranges, class family flags), spell effects
                               and spell labels
    class_spells.inc           active class and spec abilities
    specialization_spells.inc  spec abilities granted with the talent tree
    trait_data.inc             talent tree entries: node entry, spell, the spell it replaces, its override
    item_set_bonus.inc         set bonuses: set, piece count, class, spec and bonus spell
    spelltext_data.inc         spell descriptions
    client_data_version.inc    the game build the tables come from

SimC's spell table is a subset of the client's: it keeps the spells its simulations reach, so a spell
missing here may still exist in the game.

Field positions follow ``spell_data_t``, ``spelleffect_data_t`` and ``trait_data_t`` in SimC's
``engine/dbc/spell_data.hpp`` and ``trait_data.hpp``, ``item_set_bonus_t`` in ``item_set_bonus.hpp`` and
``spelltext_data_t`` in ``spelltext_data.hpp``. A row with an unexpected field count raises ``SimcDataError``, so a SimC format change fails loudly instead of
shifting every column.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Files and classes
# ---------------------------------------------------------------------------

#: Files read from a SimC ``engine/dbc/generated`` directory.
SIMC_FILES = (
    "sc_spell_data.inc",
    "class_spells.inc",
    "specialization_spells.inc",
    "trait_data.inc",
    "item_set_bonus.inc",
    "spelltext_data.inc",
    "client_data_version.inc",
)

#: Class IDs as SimC's ``scaling_class`` maps them; names match ``config/registries/defensive_cooldowns.yaml``.
CLASS_NAMES: dict[int, str] = {
    1: "Warrior",
    2: "Paladin",
    3: "Hunter",
    4: "Rogue",
    5: "Priest",
    6: "Death Knight",
    7: "Shaman",
    8: "Mage",
    9: "Warlock",
    10: "Monk",
    11: "Druid",
    12: "Demon Hunter",
    13: "Evoker",
}

# Field counts after the name (spells), in total (effects, traits without the name) or before the item list (set
# bonuses, after their three strings); see the module docstring.
_SPELL_FIELDS = 76
_EFFECT_FIELDS = 34
_TRAIT_FIELDS = 23
_SET_BONUS_FIELDS = 7


def class_names(class_mask: int) -> list[str]:
    """Class names in a SimC class mask, where bit ``n - 1`` is class ``n``."""
    return [name for class_id, name in CLASS_NAMES.items() if class_mask & (1 << (class_id - 1))]


class SimcDataError(Exception):
    """A SimC data file is missing or not in the expected format."""


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

#: Four 32-bit words of class family flags; bit ``n`` of the set is bit ``n % 32`` of word ``n // 32``.
ClassFlags = tuple[int, int, int, int]
_NO_FLAGS: ClassFlags = (0, 0, 0, 0)


@dataclass(frozen=True)
class Effect:
    spell_id: int
    index: int
    type: int
    subtype: int
    base_value: float
    #: What the effect acts on, by type: for a spell-modifier aura the property it changes (``P_*`` in
    #: ``simc.codes``), for an energize the power type, for a mechanic immunity the mechanic, for a category
    #: aura (``CATEGORY_AURAS``) the spell category.
    misc_value: int
    trigger_spell_id: int
    target_1: int
    target_2: int
    #: The mechanic the effect applies (``spell_mechanic`` in SimC's ``data_enums.hh``), 0 for none.
    mechanic: int = 0
    #: For a label spell modifier, the label of the spells it changes.
    misc_value_2: int = 0
    #: The spells of the owning spell's class family this effect acts on: those sharing a set bit.
    class_flags: ClassFlags = _NO_FLAGS
    #: How far it reaches, in yards: the larger of SimC's two radii, as its ``radius_max()`` gives it. 0 for none.
    radius_yd: float = 0


@dataclass(frozen=True)
class Spell:
    spell_id: int
    name: str
    class_mask: int
    cooldown_ms: int
    category_cooldown_ms: int
    charges: int
    charge_cooldown_ms: int
    duration_ms: float
    #: Spell category (SpellCategories.db2); category auras change every spell of a category.
    category: int = 0
    #: Class family (SpellClassOptions.db2), 0 for none; family flags only match within one family.
    family: int = 0
    class_flags: ClassFlags = _NO_FLAGS
    #: How far it can be cast, in yards; 0 for a spell cast on or around the caster.
    range_yd: float = 0

    @property
    def effective_cooldown_ms(self) -> int:
        """Time to get one use back: the charge cooldown for charged spells, else the longer of the two cooldowns."""
        if self.charges > 1 and self.charge_cooldown_ms:
            return self.charge_cooldown_ms
        return max(self.cooldown_ms, self.category_cooldown_ms, self.charge_cooldown_ms)


@dataclass(frozen=True)
class Trait:
    """One talent tree entry: picking ``node_entry`` teaches ``spell_id``."""

    node_entry: int
    class_id: int
    name: str
    spell_id: int
    #: The spell this talent's spell replaces on the action bar, 0 for none.
    replaces: int
    #: The spell shown and cast in place of ``spell_id``, 0 for none.
    overridden_by: int
    max_ranks: int
    #: Specs whose tree holds the entry; empty for a class-tree entry every spec can take.
    spec_ids: tuple[int, ...]


@dataclass(frozen=True)
class SetBonus:
    """Wearing ``pieces`` items of set ``set_id`` gives ``spell_id`` to ``class_id`` (``spec_id`` -1: every spec)."""

    set_id: int
    set_name: str
    pieces: int
    class_id: int
    spec_id: int
    spell_id: int


@dataclass
class ClientData:
    build: str
    spells: dict[int, Spell]
    effects: dict[int, list[Effect]]
    #: spell_id -> (class_id, spec IDs; empty means every spec of the class)
    player_spells: dict[int, tuple[int, set[int]]]
    #: spell name -> spell IDs with that name
    by_name: dict[str, list[int]] = field(default_factory=dict)
    #: spell_id -> its spell labels (label spell modifiers pick spells by label)
    labels: dict[int, frozenset[int]] = field(default_factory=dict)
    traits: list[Trait] = field(default_factory=list)
    set_bonuses: list[SetBonus] = field(default_factory=list)
    #: spell_id -> its description, with SimC's ``$`` variables left in
    descriptions: dict[int, str] = field(default_factory=dict)
    #: The class and spec ability spells (``class_spells.inc``, ``specialization_spells.inc``), not talents.
    baseline_spells: dict[int, tuple[int, set[int]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.by_name:
            for spell in self.spells.values():
                self.by_name.setdefault(spell.name, []).append(spell.spell_id)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_NAMED_ROW = re.compile(r'^\s*\{\s*"((?:[^"\\]|\\.)*)"\s*,(.*)\}\s*,?\s*(?:/\*.*\*/)?\s*$')
_PLAIN_ROW = re.compile(r"^\s*\{(.*)\}\s*,?\s*(?:/\*.*\*/)?\s*$")
_SET_BONUS_ROW = re.compile(r'^\s*\{\s*((?:"(?:[^"\\]|\\.)*"\s*,\s*){3})([^{]*)\{[^}]*\}\s*\}\s*,?\s*$')
_QUOTED = r'"(?:[^"\\]|\\.)*"'
_TEXT_ROW = re.compile(rf"^\s*\{{\s*(\d+)\s*,\s*({_QUOTED}|0)\s*,\s*({_QUOTED}|0)\s*,\s*({_QUOTED}|0)\s*\}}\s*,?\s*$")
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[-+\w.]+')
_BUILD = re.compile(r'#define CLIENT_DATA_WOW_VERSION "([^"]+)"')


def _num(token: str) -> float:
    return float(int(token, 16)) if token.lower().startswith("0x") else float(token)


def _int(token: str) -> int:
    return int(token, 16) if token.lower().startswith("0x") else int(float(token))


def _flags(tokens: list[str]) -> ClassFlags:
    a, b, c, d = (_int(t) for t in tokens)
    return (a, b, c, d)


def _table_lines(text: str, table: str) -> Iterator[str]:
    """Row lines of the C++ array named ``table``."""
    start = text.find(table)
    if start < 0:
        raise SimcDataError(f"table {table} not found")
    body_start = text.index("\n", start) + 1
    end = text.find("\n}", body_start)
    for line in text[body_start:end].splitlines():
        if line.lstrip().startswith("{"):
            yield line


def parse_spells(text: str) -> tuple[dict[int, Spell], dict[int, list[Effect]]]:
    """Spells and their effects (by spell ID) from ``sc_spell_data.inc``."""
    spells: dict[int, Spell] = {}
    for line in _table_lines(text, "__spell_data["):
        m = _NAMED_ROW.match(line)
        if not m:
            raise SimcDataError(f"unreadable spell row: {line[:80]}")
        t = _TOKEN.findall(m.group(2))
        if len(t) != _SPELL_FIELDS:
            raise SimcDataError(f"spell row has {len(t)} fields, expected {_SPELL_FIELDS}: {line[:80]}")
        spell = Spell(
            spell_id=_int(t[0]),
            name=m.group(1).replace('\\"', '"'),
            class_mask=_int(t[6]),
            cooldown_ms=_int(t[15]),
            category_cooldown_ms=_int(t[17]),
            charges=_int(t[19]),
            charge_cooldown_ms=_int(t[20]),
            duration_ms=_num(t[27]),
            category=_int(t[22]),
            class_flags=_flags(t[55:59]),
            family=_int(t[59]),
            range_yd=_num(t[14]),
        )
        spells[spell.spell_id] = spell
    effects: dict[int, list[Effect]] = {}
    for line in _table_lines(text, "__spelleffect_data["):
        m = _PLAIN_ROW.match(line)
        t = _TOKEN.findall(m.group(1)) if m else []
        if len(t) != _EFFECT_FIELDS:
            raise SimcDataError(f"effect row has {len(t)} fields, expected {_EFFECT_FIELDS}: {line[:80]}")
        effect = Effect(
            spell_id=_int(t[1]),
            index=_int(t[2]),
            type=_int(t[3]),
            subtype=_int(t[4]),
            base_value=_num(t[15]),
            misc_value=_int(t[16]),
            misc_value_2=_int(t[17]),
            class_flags=_flags(t[18:22]),
            trigger_spell_id=_int(t[22]),
            target_1=_int(t[28]),
            target_2=_int(t[29]),
            mechanic=_int(t[26]),
            radius_yd=max(_num(t[13]), _num(t[14])),
        )
        effects.setdefault(effect.spell_id, []).append(effect)
    for rows in effects.values():
        rows.sort(key=lambda e: e.index)
    return spells, effects


def parse_labels(text: str) -> dict[int, frozenset[int]]:
    """Each spell's labels, from ``__spelllabel_data`` in ``sc_spell_data.inc``."""
    labels: dict[int, set[int]] = {}
    for line in _table_lines(text, "__spelllabel_data"):
        m = _PLAIN_ROW.match(line)
        t = _TOKEN.findall(m.group(1)) if m else []
        if len(t) != 2:
            raise SimcDataError(f"spell label row has {len(t)} fields, expected 2: {line[:80]}")
        labels.setdefault(_int(t[0]), set()).add(_int(t[1]))
    return {spell: frozenset(ids) for spell, ids in labels.items()}


def _add(player_spells: dict[int, tuple[int, set[int]]], spell_id: int, class_id: int, spec_ids: Iterable[int]) -> None:
    if not spell_id or class_id not in CLASS_NAMES:
        return
    specs = {s for s in spec_ids if s}
    if spell_id in player_spells:
        known_class, known_specs = player_spells[spell_id]
        # Class-wide (empty) wins over a spec list; otherwise the spec lists merge.
        merged = set() if not known_specs or not specs else known_specs | specs
        player_spells[spell_id] = (known_class, merged)
    else:
        player_spells[spell_id] = (class_id, specs)


def parse_baseline_spells(class_spells: str, spec_spells: str) -> dict[int, tuple[int, set[int]]]:
    """Every class and spec ability (not talents), with its class and specs."""
    out: dict[int, tuple[int, set[int]]] = {}
    for line in _table_lines(class_spells, "__active_spells_data"):
        t = _TOKEN.findall(line)  # class, spec, spell, replaced spell, "name"
        _add(out, _int(t[2]), _int(t[0]), [_int(t[1])])
    for line in _table_lines(spec_spells, "__specialization_spell_data"):
        t = _TOKEN.findall(line)  # class, spec, spell, replaced spell, "name", flag
        _add(out, _int(t[2]), _int(t[0]), [_int(t[1])])
    return out


def parse_traits(text: str) -> list[Trait]:
    """Every talent tree entry in ``trait_data.inc``."""
    out = []
    for line in _table_lines(text, "__trait_data_data"):
        name = _STRING.search(line)
        t = [x for x in _TOKEN.findall(line) if not x.startswith('"')]
        # tree, class, node entry, node, ranks, points, definition, spell, replaces, overridden by,
        # row, col, selection, spec x4, starter spec x4, hero tree, node type
        if len(t) != _TRAIT_FIELDS or not name:
            raise SimcDataError(f"trait row has {len(t)} fields, expected {_TRAIT_FIELDS}: {line[:80]}")
        out.append(
            Trait(
                node_entry=_int(t[2]),
                class_id=_int(t[1]),
                name=name.group(1).replace('\\"', '"'),
                spell_id=_int(t[7]),
                replaces=_int(t[8]),
                overridden_by=_int(t[9]),
                max_ranks=_int(t[4]),
                spec_ids=tuple(sorted({_int(x) for x in t[13:17]} - {0})),
            )
        )
    return out


def parse_player_spells(class_spells: str, spec_spells: str, traits: str) -> dict[int, tuple[int, set[int]]]:
    """Every class ability, spec ability and talent spell, with its class and specs."""
    out = parse_baseline_spells(class_spells, spec_spells)
    for trait in parse_traits(traits):
        _add(out, trait.spell_id, trait.class_id, trait.spec_ids)
        _add(out, trait.overridden_by, trait.class_id, trait.spec_ids)
    return out


def parse_set_bonuses(text: str) -> list[SetBonus]:
    """Every set bonus in ``item_set_bonus.inc``."""
    out = []
    for line in _table_lines(text, "__set_bonus_data"):
        m = _SET_BONUS_ROW.match(line)
        if not m:
            raise SimcDataError(f"unreadable set bonus row: {line[:80]}")
        t = _TOKEN.findall(m.group(2))
        # enum ID, set, pieces, class, spec, trait sub tree, spell
        if len(t) != _SET_BONUS_FIELDS:
            raise SimcDataError(f"set bonus row has {len(t)} fields, expected {_SET_BONUS_FIELDS}: {line[:80]}")
        out.append(
            SetBonus(
                set_id=_int(t[1]),
                set_name=_STRING.findall(m.group(1))[0].replace('\\"', '"'),
                pieces=_int(t[2]),
                class_id=_int(t[3]),
                spec_id=_int(t[4]),
                spell_id=_int(t[6]),
            )
        )
    return out


def parse_descriptions(text: str) -> dict[int, str]:
    """Each spell's description, from ``__spelltext_data`` in ``spelltext_data.inc``."""
    out = {}
    for line in _table_lines(text, "__spelltext_data"):
        m = _TEXT_ROW.match(line)
        if not m:
            raise SimcDataError(f"unreadable spell text row: {line[:80]}")
        if m.group(2) != "0":
            out[int(m.group(1))] = m.group(2)[1:-1].replace('\\"', '"')
    return out


def load_client_data(simc_dir: Path) -> ClientData:
    """Read the SimC tables from ``simc_dir`` (a copy of ``engine/dbc/generated``)."""
    missing = [f for f in SIMC_FILES if not (simc_dir / f).is_file()]
    if missing:
        raise SimcDataError(f"missing SimC files in {simc_dir}: {', '.join(missing)}")

    def read(name: str) -> str:
        return (simc_dir / name).read_text(encoding="utf-8", errors="replace")

    build = _BUILD.search(read("client_data_version.inc"))
    if not build:
        raise SimcDataError("no CLIENT_DATA_WOW_VERSION in client_data_version.inc")
    spell_text = read("sc_spell_data.inc")
    spells, effects = parse_spells(spell_text)
    class_text, spec_text, trait_text = (
        read("class_spells.inc"),
        read("specialization_spells.inc"),
        read("trait_data.inc"),
    )
    return ClientData(
        build=build.group(1),
        spells=spells,
        effects=effects,
        player_spells=parse_player_spells(class_text, spec_text, trait_text),
        labels=parse_labels(spell_text),
        traits=parse_traits(trait_text),
        set_bonuses=parse_set_bonuses(read("item_set_bonus.inc")),
        baseline_spells=parse_baseline_spells(class_text, spec_text),
        descriptions=parse_descriptions(read("spelltext_data.inc")),
    )
