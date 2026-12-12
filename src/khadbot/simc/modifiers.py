"""
simc/modifiers.py

Which talents, set bonuses and class or spec spells change a spell's cooldown or charges, and by how much.

An effect touches a spell the way SimC's ``dbc_t`` decides it (``engine/dbc/sc_const_data.cpp``):

    family    the effect's class flags share a bit with the spell's, and both spells are of one class family
    label     a label spell modifier's ``misc_value_2`` (or a label aura's ``misc_value``) is one of the spell's
              labels
    category  a category aura's or effect's ``misc_value`` is the spell's category

Many cooldown reductions are scripted in the game and touch nothing (Anger Management, Guardian Angel, Cold
Snap, Protector of the Frail's Power Word: Shield part): their effects are dummies or script effects with no class
flags. So a source with such an effect, touching nothing, whose description names the spell (by name or by a
``$<spell id>`` variable) touches it too, ``via: description``, as ``other``.

Each touching effect is classified (``classify``). Spell modifiers on ``P_COOLDOWN``, max-charge auras and
recharge-time auras are static and valued exactly: ``cooldown_flat_ms``, ``cooldown_pct``, ``charges``,
``charge_cooldown_flat_ms``, ``charge_cooldown_pct``. Haste auras make the cooldown scale with haste
(``hasted``). Dummy, scripted and trigger effects, cooldown-reset effects and recharge-rate auras are ``other``:
the data can't say what they do or when, so they count as a possible proc. Effects that touch the spell but
change nothing about its cooldown (a damage modifier) are left out.

A touch is ``proc`` when it can't be valued exactly: an ``other`` or ``hasted`` touch, a touch from a spell the
source triggers rather than the source itself, one from a source with a duration (a temporary buff), or one from
a talent with more than one rank.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Literal

from khadbot.simc import codes
from khadbot.simc.client_data import ClientData, Effect, Spell

# ---------------------------------------------------------------------------
# Kinds
# ---------------------------------------------------------------------------

ModifierKind = Literal[
    "cooldown_flat_ms",
    "cooldown_pct",
    "charges",
    "charge_cooldown_flat_ms",
    "charge_cooldown_pct",
    "hasted",
    "other",
]
Via = Literal["family", "label", "category", "description"]

#: Auras that make a cooldown scale with haste.
HASTE_AURAS = frozenset(
    {codes.A_HASTED_COOLDOWN, codes.A_MOD_COOLDOWN_BY_HASTE, codes.A_HASTED_CATEGORY, codes.A_HASTED_CATEGORY_REGEN}
)
#: Auras that may change a cooldown in ways the data can't value: dummies, procs, resets and recharge rates.
OTHER_AURAS = frozenset(
    {
        codes.A_DUMMY,
        codes.A_PERIODIC_DUMMY,
        codes.A_PROC_TRIGGER_SPELL,
        codes.A_PROC_TRIGGER_SPELL_WITH_VALUE,
        codes.A_PERIODIC_TRIGGER_SPELL,
        codes.A_IGNORE_SPELL_COOLDOWN,
        codes.A_IGNORE_SPELL_CHARGE_COOLDOWN_CATEGORY,
        codes.A_MOD_COOLDOWN,
        codes.A_MOD_RECHARGE_RATE_LABEL,
        codes.A_MOD_CHARGE_RECHARGE_RATE,
        codes.A_MOD_RECHARGE_RATE,
        codes.A_MOD_TIME_RATE_BY_SPELL_LABEL,
        codes.A_MOD_COOLDOWN_RECOVERY_RATE,
    }
)
#: Effects (not auras) that may change a cooldown in ways the data can't value.
OTHER_EFFECTS = frozenset(
    {
        codes.E_DUMMY,
        codes.E_SCRIPT_EFFECT,
        codes.E_TRIGGER_SPELL,
        codes.E_TRIGGER_SPELL_WITH_VALUE,
        codes.E_REDUCE_REMAINING_COOLDOWN,
        codes.E_MODIFY_COOLDOWN,
        codes.E_MODIFY_COOLDOWN_IN_CATEGORY,
        codes.E_RECHARGE_CATEGORY_COOLDOWN_IMMEDIATE,
    }
)
#: Auras with an exact value, by kind; ``P_COOLDOWN`` spell modifiers are handled apart.
_STATIC_AURAS: dict[int, ModifierKind] = {
    codes.A_MOD_MAX_CHARGES: "charges",
    codes.A_MOD_RECHARGE_TIME_CATEGORY: "charge_cooldown_flat_ms",
    codes.A_MOD_RECHARGE_TIME_PCT_CATEGORY: "charge_cooldown_pct",
    codes.A_MODIFY_CATEGORY_COOLDOWN: "cooldown_flat_ms",
}
# How deep to follow the spells a source triggers.
_TRIGGER_DEPTH = 2


@dataclass(frozen=True)
class Touch:
    """One effect that touches a spell's cooldown or charges."""

    #: The talent, set-bonus or class spell the touch comes from.
    source_spell_id: int
    #: The spell owning the effect: the source, or a spell the source triggers.
    effect_spell_id: int
    #: The effect's index; None for a ``description`` touch.
    effect_index: int | None
    via: Via
    kind: ModifierKind
    #: Milliseconds, percent or charges for the static kinds; None for ``hasted`` and ``other``.
    value: float | None
    proc: bool


# ---------------------------------------------------------------------------
# Matching and classifying
# ---------------------------------------------------------------------------


def touched_by(data: ClientData, owner: Spell, effect: Effect, target: Spell) -> Via | None:
    """How ``effect`` (of spell ``owner``) picks ``target``, or None when it doesn't."""
    is_aura = effect.type in codes.AURA_EFFECTS
    labels = data.labels.get(target.spell_id, frozenset())
    if is_aura and effect.subtype in codes.LABEL_MODIFIER_AURAS and effect.misc_value_2 in labels:
        return "label"
    if is_aura and effect.subtype in codes.LABEL_AURAS and effect.misc_value in labels:
        return "label"
    by_category = (is_aura and effect.subtype in codes.CATEGORY_AURAS) or effect.type in codes.CATEGORY_EFFECTS
    if by_category and target.category and effect.misc_value == target.category:
        return "category"
    if owner.family and owner.family == target.family:
        if any(a & b for a, b in zip(effect.class_flags, target.class_flags, strict=True)):
            return "family"
    return None


def classify(effect: Effect) -> tuple[ModifierKind, float | None] | None:
    """What a touching effect does to a cooldown, with its value when exact; None when it changes no cooldown."""
    if effect.type in codes.AURA_EFFECTS:
        if effect.subtype in codes.SPELL_MODIFIER_AURAS:
            if effect.misc_value != codes.P_COOLDOWN:
                return None
            flat = effect.subtype in codes.FLAT_MODIFIER_AURAS
            return ("cooldown_flat_ms" if flat else "cooldown_pct"), effect.base_value
        if effect.subtype in _STATIC_AURAS:
            return _STATIC_AURAS[effect.subtype], effect.base_value
        if effect.subtype in HASTE_AURAS:
            return "hasted", None
        if effect.subtype in OTHER_AURAS:
            return "other", None
        return None
    if effect.type in OTHER_EFFECTS:
        return "other", None
    return None


@dataclass
class _Scan:
    touches: list[Touch]
    #: Some effect that touches nothing in the target is one the data can't value (``other`` or ``hasted``).
    opaque: bool = False


def _scan(data: ClientData, owner: Spell, target: Spell, scan: _Scan, *, triggered: bool, source_id: int) -> None:
    temporary = owner.duration_ms > 0
    for effect in data.effects.get(owner.spell_id, []):
        found = classify(effect)
        via = touched_by(data, owner, effect, target)
        if via is None:
            scan.opaque = scan.opaque or (found is not None and found[0] in ("hasted", "other"))
            continue
        if found is None:
            continue
        kind, value = found
        proc = kind in ("hasted", "other") or triggered or temporary
        scan.touches.append(Touch(source_id, owner.spell_id, effect.index, via, kind, value, proc))


def mentions(data: ClientData, source_id: int, target: Spell) -> bool:
    """Whether ``source_id``'s description names ``target``: its name as words, or a ``$`` variable of its ID."""
    text = data.descriptions.get(source_id, "")
    if not text:
        return False
    if re.search(rf"\$@?[a-z]*{target.spell_id}(?!\d)", text):
        return True
    return re.search(rf"(?<![\w']){re.escape(target.name)}(?![\w'])", text) is not None


def spell_touches(data: ClientData, target_id: int, source_id: int) -> list[Touch]:
    """
    Every effect of ``source_id``, and of the spells it triggers (two levels deep), that touches ``target_id``'s
    cooldown or charges, in effect order; then one ``description`` touch if the source has an effect the data can't
    value that touches nothing in the target and its description names the target. Empty when the target is
    missing from the data or the two are one spell.
    """
    target = data.spells.get(target_id)
    if target is None or source_id == target_id:
        return []
    scan = _Scan([])
    seen = {target_id}
    frontier = [source_id]
    for depth in range(_TRIGGER_DEPTH + 1):
        following: list[int] = []
        for spell_id in frontier:
            owner = data.spells.get(spell_id)
            if spell_id in seen or owner is None:
                continue
            seen.add(spell_id)
            _scan(data, owner, target, scan, triggered=depth > 0, source_id=source_id)
            following.extend(e.trigger_spell_id for e in data.effects.get(spell_id, []) if e.trigger_spell_id)
        frontier = following
    if scan.opaque and mentions(data, source_id, target):
        scan.touches.append(Touch(source_id, source_id, None, "description", "other", None, True))
    return scan.touches


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

SourceKind = Literal["talent", "set", "baseline"]


@dataclass(frozen=True)
class Modifier:
    """A touch with the source the player gets it from: a talent node entry, a set bonus, or class or spec."""

    touch: Touch
    source: SourceKind
    #: The talent's node entry (``talent``).
    node_entry: int | None = None
    #: The talent's ranks (``talent``). The data gives one value whatever the rank, and SimC's class modules scale
    #: it by rank case by case, so a touch from a talent with more than one rank is a ``proc``.
    max_ranks: int | None = None
    #: The set and the pieces worn (``set``).
    set_id: int | None = None
    pieces: int | None = None
    #: Specs the source is limited to; empty for every spec of the class.
    spec_ids: tuple[int, ...] = ()


def spell_class(data: ClientData, spell_id: int) -> int | None:
    """The player class owning ``spell_id``: from the player-spell tables, else from a one-class class mask."""
    if spell_id in data.player_spells:
        return data.player_spells[spell_id][0]
    spell = data.spells.get(spell_id)
    if spell is None:
        return None
    ids = [cid for cid in range(1, 14) if spell.class_mask & (1 << (cid - 1))]
    return ids[0] if len(ids) == 1 else None


def cooldown_modifiers(data: ClientData, target_id: int, class_id: int) -> list[Modifier]:
    """
    Every talent, set bonus and class or spec spell of ``class_id`` that touches ``target_id``'s cooldown or
    charges, one ``Modifier`` per touching effect, in data order (talents, then set bonuses, then class spells).
    """
    out: list[Modifier] = []
    for trait in data.traits:
        if trait.class_id != class_id:
            continue
        for touch in spell_touches(data, target_id, trait.spell_id):
            if trait.max_ranks > 1 and not touch.proc:
                touch = replace(touch, proc=True)
            out.append(
                Modifier(
                    touch, "talent", node_entry=trait.node_entry, max_ranks=trait.max_ranks, spec_ids=trait.spec_ids
                )
            )
    for bonus in data.set_bonuses:
        if bonus.class_id != class_id:
            continue
        specs = () if bonus.spec_id <= 0 else (bonus.spec_id,)
        for touch in spell_touches(data, target_id, bonus.spell_id):
            out.append(Modifier(touch, "set", set_id=bonus.set_id, pieces=bonus.pieces, spec_ids=specs))
    for spell_id, (owner_class, specs_set) in data.baseline_spells.items():
        if owner_class != class_id:
            continue
        for touch in spell_touches(data, target_id, spell_id):
            out.append(Modifier(touch, "baseline", spec_ids=tuple(sorted(specs_set))))
    return out


def cooldown_hasted(data: ClientData, target_id: int, class_id: int) -> bool | None:
    """
    Whether a class or spec spell of ``class_id`` makes ``target_id``'s cooldown scale with haste; None when the
    spell is missing from the data. SimC's spell attributes have no hasted-cooldown flag, so this reads the haste
    auras (``HASTE_AURAS``) only. A talent or set bonus that does it is a ``hasted`` modifier instead.
    """
    if target_id not in data.spells:
        return None
    return any(
        touch.kind == "hasted"
        for spell_id, (owner_class, _) in data.baseline_spells.items()
        if owner_class == class_id
        for touch in spell_touches(data, target_id, spell_id)
    )
