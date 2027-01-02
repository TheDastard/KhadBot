"""
encounter/scene/build.py

A pull's scene: every section, built from one ``SceneSource``.

To add a section:

1. Write ``scene/<section>.py`` with its response models, a ``<SECTION>_VERSION`` and ``build_<section>(src)``, which
   returns the section's rows and its ``SceneGap`` list. Give every event ``src.event_ref`` of the row it rests on, name NPCs
   with ``src.unit`` and players by actor ID, and send results, never a list of a player's auras (WEB-57).
2. Here: add a ``PullScene`` field with ``_section(<SECTION>_VERSION, build_<section>, "<description>")``. The fields'
   order is the order of the response and of its ``gaps``.
3. In ``scene/models.py``, add the section's name to ``SectionName`` and any new reason to ``SceneGap.reason``. Rows cut
   short are reported with ``src.cut_short``, and rows the pull never fetched with a gap too, so that empty always means
   none.
4. If it reads anything ``SceneSource`` lacks (a registry, another file), add that to ``SceneSource`` and its hash to the
   ETag in ``api/scene.py``.
5. Regenerate the contract and the client's types. When two branches both added a section, keep both sides here and
   regenerate again: never merge the generated files by hand.

A pull's units that no position places are found from every section's ``Unit`` fields, so a section lists nothing extra.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from khadbot.encounter.config_files import ReplayView
from khadbot.encounter.scene.aims import AIMS_VERSION, SceneAim, build_aims
from khadbot.encounter.scene.bursts import BURSTS_VERSION, SceneBurst, build_bursts
from khadbot.encounter.scene.casts import CASTS_VERSION, SceneCast, build_casts
from khadbot.encounter.scene.control import (
    CONTROL_VERSION,
    ENEMY_CONTROL_VERSION,
    SceneControl,
    SceneEnemyControl,
    build_control,
    build_enemy_control,
)
from khadbot.encounter.scene.dispels import DISPELS_VERSION, SceneDispel, build_dispels
from khadbot.encounter.scene.drops import DROPS_VERSION, SceneDrop, build_drops
from khadbot.encounter.scene.grips import GRIPS_VERSION, SceneGrip, build_grips
from khadbot.encounter.scene.holds import HOLDS_VERSION, SceneHold, build_holds
from khadbot.encounter.scene.kicks import KICKS_VERSION, SceneKick, build_kicks
from khadbot.encounter.scene.lethal import LETHAL_VERSION, SceneLethal, build_lethal
from khadbot.encounter.scene.mechanics import MECHANICS_VERSION, build_mechanics
from khadbot.encounter.scene.merges import MERGES_VERSION, SceneMergeSet, build_merges
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit, UnplacedUnit
from khadbot.encounter.scene.placed import PLACED_VERSION, PlacedSpell, build_placed
from khadbot.encounter.scene.shields import SHIELDS_VERSION, SceneShield, build_shields
from khadbot.encounter.scene.soaks import SOAKS_VERSION, SceneSoak, build_soaks
from khadbot.encounter.scene.stack_bursts import STACK_BURSTS_VERSION, SceneStackBurst, build_stack_bursts
from khadbot.encounter.scene.utility import UTILITY_VERSION, SceneUtility, build_utility
from khadbot.encounter.scene.vulnerable import VULNERABLE_VERSION, SceneVulnerableHit, build_vulnerable

# ---------------------------------------------------------------------------
# Declaring a section
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Section:
    version: int
    build: Callable[[SceneSource], tuple[Any, list[SceneGap]]]


def _section[Rows](version: int, build: Callable[[SceneSource], tuple[Rows, list[SceneGap]]], description: str) -> Rows:
    """
    A ``PullScene`` field that is a section, with its version and builder.

    The builder sits on the field because mypy checks its row type against the field's type there, which a separate list
    of names and builders would lose. A builder whose rows are typed ``Any`` passes that check unseen, so none may be.
    mypy reads the return value as a default, so it no longer reports a section the constructor leaves out: Pydantic
    does, when the scene is built.
    """
    info = Field(description=description)
    info.metadata.append(_Section(version, build))
    return info


def _fed_by[Fed, Built](
    first: Callable[[SceneSource], tuple[Fed, list[SceneGap]]], build: Callable[[SceneSource, Fed], Built]
) -> Callable[[SceneSource], Built]:
    """
    ``build`` as a section's builder when it also takes the rows of the section ``first`` builds. ``first`` runs once
    for both, through ``SceneSource.shared``.
    """
    return lambda src: build(src, src.shared(first)[0])


class PullScene(BaseModel):
    """What the replay draws beside the pull's positions. Times are ms from fight start; units match the positions'."""

    pull_key: str
    unplaced_units: list[UnplacedUnit] = Field(
        description="The NPCs below that the log never places, so the positions don't list them"
    )
    gaps: list[SceneGap] = Field(description="Sections with rows missing; an empty section not listed here had none")
    casts: list[SceneCast] = _section(
        CASTS_VERSION,
        build_casts,
        "Enemy casts with a cast time, in log order. Only of abilities the encounter file listed when the "
        "pull was loaded",
    )
    aims: list[SceneAim] = _section(
        AIMS_VERSION,
        _fed_by(build_casts, build_aims),
        "Which way each frontal pointed, for those that finished and whose direction is known, in log order. "
        "One that isn't here went off in a direction the log doesn't settle",
    )
    grips: list[SceneGrip] = _section(GRIPS_VERSION, build_grips, "Casts that move a unit, in log order")
    dispels: list[SceneDispel] = _section(
        DISPELS_VERSION, build_dispels, "Dispels of auras on the pull's players, in log order"
    )
    utility: list[SceneUtility] = _section(
        UTILITY_VERSION,
        build_utility,
        "Raid and ally utility casts worth announcing, in log order; grips are in `grips`",
    )
    control: list[SceneControl] = _section(
        CONTROL_VERSION, build_control, "Crowd control on players turned against the raid, in log order"
    )
    enemy_control: list[SceneEnemyControl] = _section(
        ENEMY_CONTROL_VERSION, build_enemy_control, "Crowd control the raid put on enemies, in the order applied"
    )
    soaks: list[SceneSoak] = _section(
        SOAKS_VERSION, build_soaks, "Each occurrence of a mechanic players soak, in log order"
    )
    merges: list[SceneMergeSet] = _section(
        MERGES_VERSION,
        build_merges,
        "Each wave of a debuff two players clear by meeting with counts that add up to a set total",
    )
    vulnerable: list[SceneVulnerableHit] = _section(
        VULNERABLE_VERSION,
        _fed_by(build_soaks, build_vulnerable),
        "Hits on a player who had a debuff that makes that hit worse, in log order",
    )
    kicks: list[SceneKick] = _section(
        KICKS_VERSION,
        _fed_by(build_casts, build_kicks),
        "Each enemy cast, channel or instant that must be kicked or was interrupted, with its outcome and "
        "who interrupted it, in log order",
    )
    drops: list[SceneDrop] = _section(
        DROPS_VERSION, build_drops, "Debuffs that ended and left something behind, by player, then time"
    )
    holds: list[SceneHold] = _section(HOLDS_VERSION, build_holds, "Who each boss was attacking, in start order")
    shields: list[SceneShield] = _section(
        SHIELDS_VERSION, build_shields, "Enemy buffs the replay shows, such as shields and enrages"
    )
    lethal: list[SceneLethal] = _section(
        LETHAL_VERSION,
        build_lethal,
        "Each stack count a player held near a debuff's limit, by player, then time. `outcome` says whether "
        "the limit kills or bursts",
    )
    stack_bursts: list[SceneStackBurst] = _section(
        STACK_BURSTS_VERSION,
        build_stack_bursts,
        "Each time a debuff's stacks reached a limit that bursts, in log order. It hits that player alone",
    )
    mechanics: ReplayView = _section(
        MECHANICS_VERSION, build_mechanics, "What the encounter file says the replay draws; empty without one"
    )
    bursts: list[SceneBurst] = _section(
        BURSTS_VERSION,
        build_bursts,
        "Enemy spells that hit most of the living raid at once, in log order. Damage over time is one burst",
    )
    placed: list[PlacedSpell] = _section(
        PLACED_VERSION,
        build_placed,
        "Spells the raid put on the floor or cast around themselves, in log order: where each was and who it reached",
    )


_SECTIONS = {
    name: section
    for name, info in PullScene.model_fields.items()
    for section in info.metadata
    if isinstance(section, _Section)
}
_VERSIONS = {name: section.version for name, section in _SECTIONS.items()}


def scene_versions() -> dict[str, int]:
    """Each section's version, for the ETag."""
    return dict(_VERSIONS)


def _units(value: object) -> Iterator[Unit]:
    """Every ``Unit`` in a section's rows, however deep."""
    if isinstance(value, Unit):
        yield value
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _units(getattr(value, name))
    elif isinstance(value, list):
        for item in value:
            yield from _units(item)


def _unplaced(src: SceneSource, sections: list[object]) -> list[UnplacedUnit]:
    named = {(u.actor_id, u.instance) for u in _units(sections) if src.is_npc(u.actor_id)}
    return [
        UnplacedUnit(actor_id=i, instance=inst, name=src.actors[i].name, game_id=src.actors[i].game_id)
        for i, inst in sorted(named - src.placed, key=lambda u: (u[0], -1 if u[1] is None else u[1]))
    ]


def build_scene(src: SceneSource) -> PullScene:
    rows: dict[str, Any] = {}
    gaps: list[SceneGap] = []
    for name, section in _SECTIONS.items():
        rows[name], found = src.shared(section.build)
        gaps += found
    unplaced = _unplaced(src, list(rows.values()))
    return PullScene(pull_key=src.pull.pull_key, unplaced_units=unplaced, gaps=gaps, **rows)
