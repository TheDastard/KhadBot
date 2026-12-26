"""
tests/unit/simc/test_client_data.py

Parsing SimC's generated client tables: spell and effect fields (class flags, category, labels), talents, set
bonuses, descriptions, player spells, the build, and failures on missing or reshaped files.
"""

from __future__ import annotations

from pathlib import Path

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
    write_tables,
)

from khadbot.simc.client_data import (
    ClientData,
    SetBonus,
    SimcDataError,
    Trait,
    class_names,
    load_client_data,
    parse_descriptions,
    parse_labels,
    parse_player_spells,
    parse_set_bonuses,
    parse_spells,
    parse_traits,
)

WALL, SHIELD, TALENT, BOSS = range(900001, 900005)


@pytest.fixture
def data() -> ClientData:
    spells = [
        spell_row("Personal Wall", WALL, cooldown=120000, duration=8000),
        spell_row("Ally Shield", SHIELD, charges=1, charge_cd=90000, category_cd=30000),
        spell_row("Talent", TALENT, cooldown=60000, charges=2, charge_cd=45000),
        spell_row("Boss Shield", BOSS, cooldown=120000),
    ]
    effects = [
        effect_row(2, WALL, 1, 6, 108, base=20, misc=7, target_1=1),
        effect_row(1, WALL, 0, 6, 87, base=-30, target_1=1, target_2=21),
        effect_row(3, SHIELD, 0, 64, 0, trigger=WALL),
        effect_row(4, TALENT, 0, 6, 77, misc=7, mechanic=12, target_1=21),
    ]
    spells_by_id, effects_by_spell = parse_spells(spell_data(spells, effects))
    players = parse_player_spells(
        class_spells([(1, 0, WALL), (5, 256, SHIELD)]),
        spec_spells([(5, 257, SHIELD), (1, 71, WALL)]),
        traits([(7, TALENT, 264), (7, TALENT, 262), (99, BOSS, 0)]),
    )
    return ClientData(build="12.0.0.1", spells=spells_by_id, effects=effects_by_spell, player_spells=players)


def test_spell_fields_parse(data: ClientData) -> None:
    wall = data.spells[WALL]
    assert (wall.name, wall.class_mask, wall.cooldown_ms, wall.duration_ms) == ("Personal Wall", 0x10, 120000, 8000)


@pytest.mark.parametrize(("spell_id", "ms"), [(WALL, 120000), (SHIELD, 90000), (TALENT, 45000), (BOSS, 120000)])
def test_effective_cooldown(data: ClientData, spell_id: int, ms: int) -> None:
    """One charge counts its charge cooldown like a cooldown; several charges count only the charge cooldown."""
    assert data.spells[spell_id].effective_cooldown_ms == ms


def test_effects_parse_in_index_order(data: ClientData) -> None:
    first, second = data.effects[WALL]
    assert (first.index, first.type, first.subtype, first.base_value) == (0, 6, 87, -30)
    assert (first.target_1, first.target_2) == (1, 21)
    assert (second.index, second.subtype, second.misc_value) == (1, 108, 7)  # a spell modifier on P_CRIT
    assert data.effects[SHIELD][0].trigger_spell_id == WALL


def test_effect_misc_value_and_mechanic_parse(data: ClientData) -> None:
    effect = data.effects[TALENT][0]
    assert (effect.misc_value, effect.mechanic) == (7, 12)
    assert (data.effects[WALL][0].misc_value, data.effects[WALL][0].mechanic) == (0, 0)


def test_player_spells_record_class_and_specs(data: ClientData) -> None:
    assert data.player_spells[WALL] == (1, set())  # class-wide wins over a spec row
    assert data.player_spells[SHIELD] == (5, {256, 257})
    assert data.player_spells[TALENT] == (7, {262, 264})
    assert BOSS not in data.player_spells  # class 99 is not a player class


def test_by_name_indexes_every_spell(data: ClientData) -> None:
    assert data.by_name["Personal Wall"] == [WALL]


def test_class_names_map_mask_bits() -> None:
    assert class_names(0x100) == ["Warlock"]
    assert class_names(0x1003) == ["Warrior", "Paladin", "Evoker"]
    assert class_names(0) == []


def test_spell_name_with_escaped_quote() -> None:
    spells, _ = parse_spells(spell_data([spell_row('Say \\"Hi\\"', 900099)], []))
    assert spells[900099].name == 'Say "Hi"'


@pytest.mark.parametrize(
    "text",
    [
        spell_data([spell_row("Broken", 900099).replace(", 0 },", " },", 1)], []),
        spell_data([], ["  { 1, 2, 3 },"]),
        spell_data(["  { not a row"], []),
    ],
    ids=["spell fields", "effect fields", "unreadable spell"],
)
def test_reshaped_rows_fail_loudly(text: str) -> None:
    with pytest.raises(SimcDataError):
        parse_spells(text)


def test_reshaped_trait_row_fails() -> None:
    with pytest.raises(SimcDataError, match="trait row"):
        parse_player_spells(class_spells([]), spec_spells(), traits([(1, 900001, 0)]).replace(", 0, 0 },", " },"))


def test_missing_table_fails() -> None:
    with pytest.raises(SimcDataError, match="not found"):
        parse_spells("// nothing here\n")


def test_missing_files_fail(tmp_path: Path) -> None:
    with pytest.raises(SimcDataError, match="missing SimC files"):
        load_client_data(tmp_path)


def test_load_client_data_reads_build(tmp_path: Path) -> None:
    write_tables(tmp_path, [spell_row("Personal Wall", WALL)])
    loaded = load_client_data(tmp_path)
    assert loaded.build == "12.1.5.70448"
    assert set(loaded.spells) == {WALL}


def test_load_client_data_needs_a_build(tmp_path: Path) -> None:
    write_tables(tmp_path, [])
    (tmp_path / "client_data_version.inc").write_text("// no version\n")
    with pytest.raises(SimcDataError, match="CLIENT_DATA_WOW_VERSION"):
        load_client_data(tmp_path)


# ---------------------------------------------------------------------------
# Class flags, labels, talents, set bonuses and descriptions
# ---------------------------------------------------------------------------


def test_spell_family_flags_and_category_parse() -> None:
    spells, _ = parse_spells(
        spell_data(
            [spell_row("Rally", 900010, cooldown=180000, category=55, family=4, class_flags=(2304, 0, 24, 0))], []
        )
    )
    rally = spells[900010]
    assert (rally.family, rally.class_flags, rally.category) == (4, (2304, 0, 24, 0), 55)


def test_effect_misc_value_2_and_class_flags_parse() -> None:
    _, effects = parse_spells(
        spell_data([], [effect_row(1, 900011, 0, 6, 219, base=-30000, misc=11, misc_2=930, class_flags=(0, 8, 0, 1))])
    )
    effect = effects[900011][0]
    assert (effect.misc_value, effect.misc_value_2, effect.class_flags) == (11, 930, (0, 8, 0, 1))


def test_labels_parse_per_spell() -> None:
    assert parse_labels(spell_data([], [], labels=[(900010, 16), (900010, 930), (900012, 16)])) == {
        900010: frozenset({16, 930}),
        900012: frozenset({16}),
    }


def test_reshaped_label_row_fails() -> None:
    with pytest.raises(SimcDataError, match="spell label row"):
        parse_labels(spell_data([], [], labels=[(900010, 16)]).replace("{ 900010, 16 }", "{ 900010 }"))


def test_traits_parse_node_entry_spell_replaces_and_override() -> None:
    (trait,) = parse_traits(
        traits(
            [trait_row(1, 97462, 73, node_entry=112188, ranks=2, replaces=900020, overridden_by=900021, name="Rally")]
        )
    )
    assert trait == Trait(
        node_entry=112188,
        class_id=1,
        name="Rally",
        spell_id=97462,
        replaces=900020,
        overridden_by=900021,
        max_ranks=2,
        spec_ids=(73,),
    )


def test_trait_override_is_a_player_spell() -> None:
    players = parse_player_spells(class_spells([]), spec_spells(), traits([trait_row(1, 900030, overridden_by=900031)]))
    assert players[900031] == (1, set())


def test_set_bonuses_parse() -> None:
    bonuses = parse_set_bonuses(set_bonuses([(1690, 2, 10, 270, 453628), (1690, 4, 10, -1, 453627)]))
    assert bonuses == [
        SetBonus(set_id=1690, set_name="Set 1690", pieces=2, class_id=10, spec_id=270, spell_id=453628),
        SetBonus(set_id=1690, set_name="Set 1690", pieces=4, class_id=10, spec_id=-1, spell_id=453627),
    ]


def test_real_set_bonus_row_parses() -> None:
    """A row as SimC writes it: aligned strings with an apostrophe, and the item list."""
    row = (
        '  { "Gatecrasher\'s Fortitude"                   , "thewarwithin_season_1"       ,       "TWW1",     13,  1690,'
        "   2,  10,  270,        -1,  453628, { 212050, 212048, 212047, 212046, 212045,  0 } },"
    )
    text = f"static constexpr std::array<item_set_bonus_t, 1> __set_bonus_data {{ {{\n{row}\n}} }};\n"
    (bonus,) = parse_set_bonuses(text)
    assert (bonus.set_name, bonus.set_id, bonus.pieces, bonus.spec_id, bonus.spell_id) == (
        "Gatecrasher's Fortitude",
        1690,
        2,
        270,
        453628,
    )


@pytest.mark.parametrize(
    ("text", "match"),
    [
        (set_bonuses([(1, 2, 3, 4, 5)]).replace(", -1, 5,", ", 5,"), "set bonus row has 6 fields"),
        (set_bonuses([(1, 2, 3, 4, 5)]).replace('"T1", ', ""), "unreadable set bonus row"),
    ],
    ids=["field count", "strings"],
)
def test_reshaped_set_bonus_row_fails(text: str, match: str) -> None:
    with pytest.raises(SimcDataError, match=match):
        parse_set_bonuses(text)


def test_descriptions_parse_and_skip_empty_ones() -> None:
    text = spell_texts([(900040, 'Reduces \\"X\\" by $s1 sec.')]).replace(
        "} };", '  { 900041, 0, "Tooltip.", 0 },\n} };'
    )
    assert parse_descriptions(text) == {900040: 'Reduces "X" by $s1 sec.'}


def test_load_client_data_reads_every_table(tmp_path: Path) -> None:
    write_tables(tmp_path, [spell_row("Rally", 900010)])
    (tmp_path / "trait_data.inc").write_text(traits([trait_row(1, 900010, node_entry=112188)]))
    (tmp_path / "item_set_bonus.inc").write_text(set_bonuses([(1690, 2, 1, -1, 900010)]))
    (tmp_path / "spelltext_data.inc").write_text(spell_texts([(900010, "Rally the raid.")]))
    loaded = load_client_data(tmp_path)
    assert [t.node_entry for t in loaded.traits] == [112188]
    assert [b.set_id for b in loaded.set_bonuses] == [1690]
    assert loaded.descriptions == {900010: "Rally the raid."}
    assert loaded.labels == {}
    assert loaded.baseline_spells == {}


# ---------------------------------------------------------------------------
# Reach
# ---------------------------------------------------------------------------


def test_a_spells_range_and_an_effects_larger_radius_are_read():
    spells, effects = parse_spells(
        spell_data(
            [spell_row("Zone", WALL, range_yd=40), spell_row("Shout", SHIELD)],
            [effect_row(1, WALL, 0, 27, 0, radius=(8, 10)), effect_row(2, SHIELD, 0, 6, 0)],
        )
    )
    assert (spells[WALL].range_yd, spells[SHIELD].range_yd) == (40, 0)
    assert (effects[WALL][0].radius_yd, effects[SHIELD][0].radius_yd) == (10, 0)
