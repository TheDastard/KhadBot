"""
tests/unit/encounter/test_spec_roles.py

The specialization registry: the loader reads a good file, looks roles up by spec ID (null for none or an unlisted
one) and raises ``ConfigurationError`` on a malformed file (not YAML, not a mapping, a bad ID, an unknown role, a
missing field, an unknown key); the shipped registry loads and gives every class's tank and healer specs those roles.
"""

from __future__ import annotations

import pytest

from khadbot.encounter.spec_roles import DEFAULT_SPEC_ROLES_PATH, load_spec_roles
from khadbot.errors import ConfigurationError

GOOD = """\
250: {class: "Death Knight", spec: "Blood", role: tank}
105: {class: "Druid", spec: "Restoration", role: healer}
62: {class: "Mage", spec: "Arcane", role: damage}
"""


def _write(tmp_path, text: str):
    path = tmp_path / "spec_roles.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_roles_by_spec_id(tmp_path):
    roles = load_spec_roles(_write(tmp_path, GOOD))
    assert (roles.role(250), roles.role(105), roles.role(62)) == ("tank", "healer", "damage")
    assert roles.role(None) is None
    assert roles.role(9001) is None
    assert roles.by_id[250].class_name == "Death Knight" and roles.by_id[250].spec == "Blood"


def test_the_digest_follows_the_roles(tmp_path):
    first = load_spec_roles(_write(tmp_path, GOOD)).digest
    assert first == load_spec_roles(_write(tmp_path, GOOD)).digest
    assert first != load_spec_roles(_write(tmp_path, GOOD.replace("role: damage", "role: healer"))).digest


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("250: [unclosed", "cannot read"),
        ("- 250\n", "expected a mapping"),
        ("", "expected a mapping"),
        ('abc: {class: "Mage", spec: "Fire", role: damage}\n', "is not a spec ID"),
        ('0: {class: "Mage", spec: "Fire", role: damage}\n', "is not a spec ID"),
        ('63: {class: "Mage", spec: "Fire", role: dps}\n', "invalid spec 63"),
        ('63: {class: "Mage", role: damage}\n', "invalid spec 63"),
        ('63: {class: "Mage", spec: "Fire", role: damage, extra: 1}\n', "invalid spec 63"),
    ],
)
def test_a_malformed_file_raises(tmp_path, text, message):
    with pytest.raises(ConfigurationError, match=message):
        load_spec_roles(_write(tmp_path, text))


def test_a_missing_file_raises(tmp_path):
    with pytest.raises(ConfigurationError, match="cannot read"):
        load_spec_roles(tmp_path / "nope.yaml")


def test_the_shipped_registry():
    roles = load_spec_roles(DEFAULT_SPEC_ROLES_PATH)
    tanks = {(s.class_name, s.spec) for s in roles.by_id.values() if s.role == "tank"}
    healers = {(s.class_name, s.spec) for s in roles.by_id.values() if s.role == "healer"}
    assert tanks == {
        ("Death Knight", "Blood"),
        ("Demon Hunter", "Vengeance"),
        ("Druid", "Guardian"),
        ("Monk", "Brewmaster"),
        ("Paladin", "Protection"),
        ("Warrior", "Protection"),
    }
    assert {
        ("Druid", "Restoration"),
        ("Evoker", "Preservation"),
        ("Monk", "Mistweaver"),
        ("Paladin", "Holy"),
        ("Priest", "Discipline"),
        ("Priest", "Holy"),
        ("Shaman", "Restoration"),
    } <= healers
