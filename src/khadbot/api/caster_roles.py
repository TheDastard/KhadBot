"""
api/caster_roles.py

The role of each player who cast a tracked cooldown in a pull, for the timeline and the players the mechanics route
names. A stored build's specialization settles it. Without one, a cast of a raid or external defensive that only healing
specializations can have (``config/registries/cooldown_specs.yaml``) shows a healer. Anyone else's role is not known,
and is never guessed from their class or their healing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from khadbot.encounter.config_files import CooldownSpecs
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.spec_roles import Role, SpecRoles


def healer_only(specs: CooldownSpecs, roles: SpecRoles) -> set[int]:
    """The spells every spec that can have them heals with; a spell or spec the files don't settle is left out."""
    return {spell for spell, ids in specs.by_spell().items() if ids and all(roles.role(i) == "healer" for i in ids)}


def caster_roles(
    casts: Iterable[tuple[int, int | None]],
    builds: Sequence[PlayerBuild],
    roles: SpecRoles | None,
    specs: CooldownSpecs | None,
) -> dict[int | None, Role]:
    """Roles by actor ID, for those known, from the pull's ``(spell ID, caster ID)`` casts and its stored builds."""
    if roles is None:
        return {}
    known: dict[int | None, Role] = {}
    if specs is not None:
        healing = healer_only(specs, roles)
        known = {caster: "healer" for spell, caster in casts if spell in healing and caster is not None}
    for build in builds:
        role = roles.role(build.spec_id)
        if role is not None:
            known[build.actor_id] = role
    return known


__all__ = ["caster_roles", "healer_only"]
