"""
tests/unit/simc/test_modifiers.py

Which effects touch a spell's cooldown, reach or length (family flags, labels, categories, descriptions), how each is
classified, and which talents, set bonuses and class spells they come from. Fake spell IDs from 900001 upward.
"""

from __future__ import annotations

import pytest
from helpers.simc.tables import (
    class_spells,
    effect_row,
    set_bonuses,
    spec_spells,
    spell_data,
    spell_row,
    spell_texts,
    trait_row,
    traits,
)

from khadbot.simc import codes
from khadbot.simc.client_data import (
    ClientData,
    parse_baseline_spells,
    parse_descriptions,
    parse_labels,
    parse_player_spells,
    parse_set_bonuses,
    parse_spells,
    parse_traits,
)
from khadbot.simc.modifiers import (
    Touch,
    area_spell,
    classify,
    cooldown_hasted,
    cooldown_modifiers,
    reach_modifiers,
    spell_class,
    spell_touches,
)

WARRIOR, FAMILY = 1, 4
WALL = 900001  # the cooldown: family 4, flag bit 3, category 77, label 930
FLAT, PCT, LABEL, CHARGES, RECHARGE = 900002, 900003, 900004, 900005, 900006
DUMMY, SCRIPTED, PROC, BUFF, OTHER_FAMILY, DAMAGE, RANKED, SET_SPELL, SPEC_PASSIVE, HASTE = range(900010, 900020)
NODE = 112188

A = codes.E_APPLY_AURA


def _data() -> ClientData:
    spells = [
        spell_row(
            "Wall", WALL, cooldown=180000, category=77, family=FAMILY, class_flags=(8, 0, 0, 0), class_mask="0x1"
        ),
        spell_row("Flat", FLAT, family=FAMILY),
        spell_row("Pct", PCT, family=FAMILY),
        spell_row("Label", LABEL, family=FAMILY),
        spell_row("Charges", CHARGES, family=FAMILY),
        spell_row("Recharge", RECHARGE, family=FAMILY),
        spell_row("Dummy", DUMMY, family=FAMILY),
        spell_row("Scripted", SCRIPTED, family=FAMILY),
        spell_row("Proc", PROC, family=FAMILY),
        spell_row("Buff", BUFF, family=FAMILY, duration=10000),
        spell_row("Other Family", OTHER_FAMILY, family=5),
        spell_row("Damage", DAMAGE, family=FAMILY),
        spell_row("Ranked", RANKED, family=FAMILY),
        spell_row("Set Bonus", SET_SPELL, family=FAMILY),
        spell_row("Spec Passive", SPEC_PASSIVE, family=FAMILY),
        spell_row("Haste", HASTE, family=FAMILY),
    ]
    p_cd = codes.P_COOLDOWN
    effects = [
        effect_row(1, FLAT, 0, A, codes.A_ADD_FLAT_MODIFIER, base=-60000, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(2, PCT, 0, A, codes.A_ADD_PCT_MODIFIER, base=-10, misc=p_cd, class_flags=(12, 0, 0, 0)),
        effect_row(3, LABEL, 0, A, codes.A_ADD_FLAT_LABEL_MODIFIER, base=-30000, misc=p_cd, misc_2=930),
        effect_row(4, CHARGES, 0, A, codes.A_MOD_MAX_CHARGES, base=1, misc=77),
        effect_row(5, RECHARGE, 0, A, codes.A_MOD_RECHARGE_TIME_PCT_CATEGORY, base=-15, misc=77),
        effect_row(6, DUMMY, 0, A, codes.A_DUMMY, base=5, class_flags=(8, 0, 0, 0)),
        effect_row(7, SCRIPTED, 0, codes.E_SCRIPT_EFFECT, 0),  # touches nothing; its description names Wall
        effect_row(8, PROC, 0, A, codes.A_PROC_TRIGGER_SPELL, trigger=BUFF),
        effect_row(9, BUFF, 0, A, codes.A_ADD_PCT_MODIFIER, base=-50, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(10, OTHER_FAMILY, 0, A, codes.A_ADD_FLAT_MODIFIER, base=-1000, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(11, DAMAGE, 0, A, codes.A_ADD_PCT_MODIFIER, base=20, misc=codes.P_GENERIC, class_flags=(8, 0, 0, 0)),
        effect_row(13, RANKED, 0, A, codes.A_ADD_FLAT_MODIFIER, base=-15000, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(14, SET_SPELL, 0, A, codes.A_ADD_FLAT_MODIFIER, base=-20000, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(15, SPEC_PASSIVE, 0, A, codes.A_ADD_FLAT_MODIFIER, base=30000, misc=p_cd, class_flags=(8, 0, 0, 0)),
        effect_row(16, HASTE, 0, A, codes.A_HASTED_COOLDOWN, class_flags=(8, 0, 0, 0)),
    ]
    text = spell_data(spells, effects, labels=[(WALL, 930), (WALL, 16)])
    spells_by_id, effects_by_spell = parse_spells(text)
    trait_text = traits(
        [
            trait_row(WARRIOR, WALL, node_entry=NODE),
            trait_row(WARRIOR, FLAT, node_entry=1001),
            trait_row(WARRIOR, LABEL, 73, node_entry=1002),
            trait_row(WARRIOR, SCRIPTED, node_entry=1003),
            trait_row(WARRIOR, PROC, node_entry=1004),
            trait_row(WARRIOR, RANKED, node_entry=1005, ranks=2),
            trait_row(WARRIOR, DAMAGE, node_entry=1006),
            trait_row(2, PCT, node_entry=1007),  # a Paladin talent: another class, never a Warrior's modifier
        ]
    )
    cls, spec = class_spells([(WARRIOR, 73, SPEC_PASSIVE)]), spec_spells()
    return ClientData(
        build="12.0.0.1",
        spells=spells_by_id,
        effects=effects_by_spell,
        player_spells=parse_player_spells(cls, spec, trait_text),
        labels=parse_labels(text),
        traits=parse_traits(trait_text),
        set_bonuses=parse_set_bonuses(set_bonuses([(1879, 2, WARRIOR, 73, SET_SPELL)])),
        baseline_spells=parse_baseline_spells(cls, spec),
        descriptions=parse_descriptions(
            spell_texts([(SCRIPTED, "Resets the cooldown of Wall."), (DAMAGE, "Wall deals more damage.")])
        ),
    )


@pytest.fixture(scope="module")
def data() -> ClientData:
    return _data()


# ---------------------------------------------------------------------------
# Touches
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (FLAT, Touch(FLAT, FLAT, 0, "family", "cooldown_flat_ms", -60000, False)),
        (PCT, Touch(PCT, PCT, 0, "family", "cooldown_pct", -10, False)),
        (LABEL, Touch(LABEL, LABEL, 0, "label", "cooldown_flat_ms", -30000, False)),
        (CHARGES, Touch(CHARGES, CHARGES, 0, "category", "charges", 1, False)),
        (RECHARGE, Touch(RECHARGE, RECHARGE, 0, "category", "charge_cooldown_pct", -15, False)),
        (DUMMY, Touch(DUMMY, DUMMY, 0, "family", "other", None, True)),
        (SCRIPTED, Touch(SCRIPTED, SCRIPTED, None, "description", "other", None, True)),
        (PROC, Touch(PROC, BUFF, 0, "family", "cooldown_pct", -50, True)),
        (BUFF, Touch(BUFF, BUFF, 0, "family", "cooldown_pct", -50, True)),
        (HASTE, Touch(HASTE, HASTE, 0, "family", "hasted", None, True)),
    ],
    ids=["flat", "pct", "label", "charges", "recharge", "dummy", "description", "triggered", "temporary", "hasted"],
)
def test_spell_touches_classify_each_way_in(data: ClientData, source: int, expected: Touch) -> None:
    assert spell_touches(data, WALL, source) == [expected]


@pytest.mark.parametrize(
    "source",
    [OTHER_FAMILY, DAMAGE, WALL, 999999],
    ids=["another family", "non-cooldown property", "itself", "missing source"],
)
def test_spell_touches_skip_what_changes_no_cooldown(data: ClientData, source: int) -> None:
    assert spell_touches(data, WALL, source) == []


def test_spell_touches_of_a_missing_target_are_empty(data: ClientData) -> None:
    assert spell_touches(data, 999999, FLAT) == []


def test_classify_leaves_out_unrelated_auras() -> None:
    (effect,) = parse_spells(spell_data([], [effect_row(1, 1, 0, A, codes.A_MOD_DAMAGE_PERCENT_TAKEN)]))[1][1]
    assert classify(effect) is None


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def test_cooldown_modifiers_name_their_sources(data: ClientData) -> None:
    rows = {
        (m.source, m.touch.source_spell_id): (m.node_entry, m.set_id, m.pieces, m.spec_ids, m.touch.proc)
        for m in cooldown_modifiers(data, WALL, WARRIOR)
    }
    assert rows == {
        ("talent", FLAT): (1001, None, None, (), False),
        ("talent", LABEL): (1002, None, None, (73,), False),
        ("talent", SCRIPTED): (1003, None, None, (), True),
        ("talent", PROC): (1004, None, None, (), True),
        ("talent", RANKED): (1005, None, None, (), True),  # two ranks: the data's value may not be the player's
        ("set", SET_SPELL): (None, 1879, 2, (73,), False),
        ("baseline", SPEC_PASSIVE): (None, None, None, (73,), False),
    }


def test_cooldown_modifiers_read_only_the_given_class(data: ClientData) -> None:
    assert [m.touch.source_spell_id for m in cooldown_modifiers(data, WALL, 2)] == [PCT]  # the Paladin talent
    assert cooldown_modifiers(data, WALL, 3) == []


def test_description_alone_is_no_touch(data: ClientData) -> None:
    """DAMAGE's description names Wall, but none of its effects is one the data can't value."""
    assert data.descriptions[DAMAGE] == "Wall deals more damage."
    assert spell_touches(data, WALL, DAMAGE) == []


def test_spell_class_from_tables_or_mask(data: ClientData) -> None:
    assert spell_class(data, WALL) == WARRIOR  # a talent spell
    assert spell_class(data, FLAT) == WARRIOR
    assert spell_class(data, 999999) is None


def test_cooldown_hasted_reads_class_spells_only(data: ClientData) -> None:
    assert cooldown_hasted(data, WALL, WARRIOR) is False  # HASTE is no class or spec spell
    assert cooldown_hasted(data, 999999, WARRIOR) is None


# ---------------------------------------------------------------------------
# Reach
# ---------------------------------------------------------------------------

TOTEM, PULSE, WIDER, LONGER, FARTHER, MASTERY, TOLD, SILENT = range(900030, 900038)
MARK = (8, 0, 0, 0)  # both the totem and its pulse
SCRIPT = (codes.E_SCRIPT_EFFECT, 0)


def reach_data(texts: list[tuple[int, str]], effects: list[str] = [], ranks: int = 1) -> ClientData:  # noqa: B006
    """A totem whose pulse states its radius, and one talent for each thing that can change."""
    named = {"Wider": WIDER, "Longer": LONGER, "Farther": FARTHER, "Mastery": MASTERY, "Told": TOLD, "Silent": SILENT}
    spells = [
        spell_row("Totem", TOTEM, family=FAMILY, class_flags=MARK, duration=6000, range_yd=40, class_mask="0x1"),
        spell_row("Pulse", PULSE, family=FAMILY, class_flags=MARK),
        *(spell_row(name, i, family=FAMILY) for name, i in named.items()),
    ]

    def talent(effect: int, spell: int, aura: int, what: int, base: float) -> str:
        return effect_row(effect, spell, 0, A, aura, base=base, misc=what, class_flags=MARK)

    rows = [
        effect_row(1, TOTEM, 0, codes.E_SUMMON, 0, radius=(2, 2)),
        effect_row(2, PULSE, 0, A, codes.A_DUMMY, radius=(10, 10)),
        talent(3, WIDER, codes.A_ADD_PCT_MODIFIER, codes.P_RADIUS, 15),
        talent(4, LONGER, codes.A_ADD_FLAT_MODIFIER, codes.P_DURATION, 2000),
        talent(5, FARTHER, codes.A_ADD_FLAT_MODIFIER, codes.P_RANGE, 5),
        talent(6, MASTERY, codes.A_ADD_PCT_MODIFIER, codes.P_RADIUS, 0),
        effect_row(7, TOLD, 0, *SCRIPT),
        effect_row(8, SILENT, 0, *SCRIPT),
        *effects,
    ]
    text = spell_data(spells, rows)
    by_id, by_spell = parse_spells(text)
    trait_text = traits(
        [trait_row(WARRIOR, i, node_entry=2000 + n, ranks=ranks) for n, i in enumerate([TOTEM, *named.values()])]
    )
    cls, spec = class_spells([]), spec_spells()
    return ClientData(
        build="12.0.0.1",
        spells=by_id,
        effects=by_spell,
        player_spells=parse_player_spells(cls, spec, trait_text),
        labels=parse_labels(text),
        traits=parse_traits(trait_text),
        set_bonuses=[],
        baseline_spells=parse_baseline_spells(cls, spec),
        descriptions=parse_descriptions(spell_texts(texts)),
    )


POINTS = (TOTEM, f"Heals allies within ${PULSE}a1 yards.")


def changes(data: ClientData) -> list[tuple]:
    found = reach_modifiers(data, TOTEM, PULSE, WARRIOR)
    return [(m.touch.source_spell_id, m.touch.kind, m.touch.value, m.touch.proc) for m in found]


def test_a_radius_is_the_one_the_description_points_at():
    assert area_spell(reach_data([POINTS]), TOTEM) == (PULSE, 10)
    # A summon's own radius is how far from the spot the unit may stand, not how far it reaches.
    assert area_spell(reach_data([]), TOTEM) is None
    assert area_spell(reach_data([]), PULSE) == (PULSE, 10)


def test_a_radius_is_read_from_what_a_spell_triggers_and_not_when_there_are_several():
    trigger = effect_row(20, TOTEM, 1, A, codes.A_PROC_TRIGGER_SPELL, trigger=PULSE)
    assert area_spell(reach_data([], [trigger]), TOTEM) == (PULSE, 10)
    second = effect_row(21, PULSE, 1, A, codes.A_DUMMY, radius=(12, 12))
    assert area_spell(reach_data([], [trigger, second]), TOTEM) is None
    everywhere = effect_row(22, SILENT, 1, A, codes.A_DUMMY, radius=(50000, 50000))
    assert area_spell(reach_data([], [everywhere]), SILENT) is None


def test_what_changes_reach_and_length_has_its_exact_value():
    assert changes(reach_data([POINTS])) == [
        (WIDER, "radius_pct", 15, False),
        (LONGER, "duration_flat_ms", 2000, False),
        (FARTHER, "range_flat_yd", 5, False),
        (MASTERY, "radius_other", None, True),  # the client fills a 0 in elsewhere
    ]
    # Ranks aren't valued: a build says which rank, the data only the first's value.
    assert all(proc for *_, proc in changes(reach_data([POINTS], ranks=2)))


def test_a_scripted_change_is_named_and_never_valued():
    told = (TOLD, "Hits harder. Totem lasts longer when it ends.")
    elsewhere = (SILENT, "Totem hits harder. Something else lasts longer.")
    found = changes(reach_data([POINTS, told, elsewhere]))
    assert [c for c in found if c[0] in (TOLD, SILENT)] == [(TOLD, "duration_other", None, True)]
