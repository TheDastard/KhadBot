"""
tests/unit/api/test_caster_roles.py

The timeline's caster roles: a stored build's spec first, then a cast only healing specs can make, and nothing
otherwise. The shipped files are read for the spells the rule leans on; the rest is made up.
"""

from __future__ import annotations

import pytest

from khadbot.api.caster_roles import caster_roles, healer_only
from khadbot.encounter.config_files import CooldownSpecs, load_cooldown_specs, load_cooldowns
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.spec_roles import Spec, SpecRoles, load_spec_roles

HEALS, SHARED, CLASS_WIDE, NO_DATA, UNLISTED = 1, 2, 3, 4, 5
TANK_SPEC, HEALER_SPEC, DAMAGE_SPEC, UNLISTED_SPEC = 11, 12, 13, 99


def _spec(role: str) -> Spec:
    return Spec.model_validate({"class": "Paladin", "spec": role, "role": role})


ROLES = SpecRoles(by_id={TANK_SPEC: _spec("tank"), HEALER_SPEC: _spec("healer"), DAMAGE_SPEC: _spec("damage")})
SPECS = CooldownSpecs.model_validate(
    {
        "simc_commit": "c" * 40,
        "wow_build": "1",
        "spells": [
            {"spell_id": spell, "name": "x", "class": "Paladin", "spec_ids": ids}
            for spell, ids in (
                (HEALS, [HEALER_SPEC]),
                (SHARED, [HEALER_SPEC, TANK_SPEC]),
                (CLASS_WIDE, []),
                (NO_DATA, None),
                (UNLISTED, [HEALER_SPEC, UNLISTED_SPEC]),
            )
        ],
    }
)


def test_only_a_spell_every_owner_heals_with_shows_a_healer():
    assert healer_only(SPECS, ROLES) == {HEALS}
    casts = [(HEALS, 1), (SHARED, 2), (CLASS_WIDE, 3), (NO_DATA, 4), (UNLISTED, 5), (777, 6)]
    assert caster_roles(casts, [], ROLES, SPECS) == {1: "healer"}


def test_a_healers_role_covers_every_cast_they_made():
    assert caster_roles([(CLASS_WIDE, 1), (HEALS, 1)], [], ROLES, SPECS) == {1: "healer"}


@pytest.mark.parametrize(
    ("spec", "role"), [(DAMAGE_SPEC, "damage"), (TANK_SPEC, "tank"), (None, "healer"), (UNLISTED_SPEC, "healer")]
)
def test_a_stored_build_comes_before_the_cast(spec, role):
    assert caster_roles([(HEALS, 1)], [PlayerBuild(actor_id=1, spec_id=spec)], ROLES, SPECS) == {1: role}


def test_nothing_is_known_without_the_files_or_a_caster():
    assert caster_roles([(HEALS, 1)], [], None, SPECS) == {}
    assert caster_roles([(HEALS, 1)], [], ROLES, None) == {}
    assert caster_roles([(HEALS, None)], [], ROLES, SPECS) == {}


def test_the_shipped_files_settle_these_spells():
    names = {c.spell_id: c.name for c in load_cooldowns("defensive").cooldowns}
    healing = {names[s] for s in healer_only(load_cooldown_specs(), load_spec_roles())}
    assert {"Tranquility", "Divine Hymn", "Spirit Link Totem", "Aura Mastery", "Rewind", "Pain Suppression"} <= healing
    # Class-wide, a tank's, or a personal: Windwalkers' Celestial Conduit is logged under the Mistweaver spell.
    others = {"Rallying Cry", "Anti-Magic Zone", "Darkness", "Zephyr", "Blessing of Spellwarding", "Celestial Conduit"}
    assert others <= set(names.values()) and not others & healing


def test_the_timeline_gives_each_cast_its_casters_role(synth_dataset, monkeypatch):
    url = "/v1/reports/SYNTH01/pulls/1/timeline"
    before = synth_dataset.client.get(url).json()["cooldowns"]
    assert {c["caster_role"] for c in before} == {None}  # synthetic specs and spells, in neither file
    monkeypatch.setattr(
        synth_dataset.client.app.state, "spec_roles", SpecRoles(by_id={9001: _spec("tank"), 9002: _spec("healer")})
    )
    after = synth_dataset.client.get(url).json()["cooldowns"]
    roles = {c["caster"]: c["caster_role"] for c in after}
    assert roles["Healz"] == "healer"
    assert {name for name, role in roles.items() if role == "healer"} == {"Healz"}
