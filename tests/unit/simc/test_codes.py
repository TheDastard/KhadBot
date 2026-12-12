"""
tests/unit/simc/test_codes.py

Reading enumerators from SimC's data_enums.hh and checking the codes module against them.
"""

from __future__ import annotations

from khadbot.simc import codes

_HEADER = """
// Property (misc_value) types
enum property_type_t {
  P_GENERIC             = 0,
  P_DURATION            = 1,
  P_COOLDOWN            = 11, // trailing comment
  P_MAX
};

enum spell_mechanic {
  MECHANIC_CHARM = 1,
  MECHANIC_DISORIENT,
  /* block comment, with a comma */
  MECHANIC_DISARM,
};

enum effect_subtype_t : unsigned {
  A_MOD_MAX_CHARGES = 411,
  A_MASK = 1 << 3,
  A_AFTER_MASK,
  A_HASTED_COOLDOWN = 0x1A0,
};
"""


def test_header_values_read_literals_and_implicit_values() -> None:
    values = codes.header_values(_HEADER)
    assert values["P_COOLDOWN"] == 11
    assert values["P_MAX"] == 12
    assert (values["MECHANIC_DISORIENT"], values["MECHANIC_DISARM"]) == (2, 3)
    assert values["A_MOD_MAX_CHARGES"] == 411
    assert values["A_HASTED_COOLDOWN"] == 0x1A0


def test_header_values_skip_expressions_and_what_follows_them() -> None:
    values = codes.header_values(_HEADER)
    assert "A_MASK" not in values
    assert "A_AFTER_MASK" not in values


def test_check_codes_names_every_mismatch() -> None:
    problems = codes.check_codes(_HEADER.replace("A_MOD_MAX_CHARGES = 411", "A_MOD_MAX_CHARGES = 412"))
    assert "A_MOD_MAX_CHARGES is 411 here and 412 in data_enums.hh" in problems
    assert "E_DUMMY is 3 here and None in data_enums.hh" in problems  # missing from the snippet
    matching = ("A_HASTED_COOLDOWN ", "MECHANIC_DISORIENT ", "P_COOLDOWN ")
    assert not [p for p in problems if p.startswith(matching)]
