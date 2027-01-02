"""
encounter/scene/build.py

A pull's scene: every section, built from one ``SceneSource``.

To add a section:

1. Write ``scene/<section>.py`` with its response models, a ``<SECTION>_VERSION`` and ``build_<section>(src)``, which
   returns the section's rows and its ``SceneGap`` list. Give every event ``src.event_ref`` of the row it rests on, name NPCs
   with ``src.unit`` and players by actor ID, and send results, never a list of a player's auras (WEB-57).
2. Here: import them, add the version to ``_VERSIONS`` and a field to ``PullScene``, and fill the field in
   ``build_scene``.
3. In ``scene/models.py``, add the section's name to ``SectionName`` and any new reason to ``SceneGap.reason``. Rows cut
   short are reported with ``src.cut_short``, and rows the pull never fetched with a gap too, so that empty always means
   none.
4. If it reads anything ``SceneSource`` lacks (a registry, another file), add that to ``SceneSource`` and its hash to the
   ETag in ``api/scene.py``.
5. Regenerate the contract and the client's types. When two branches both added a section, keep both sides here and
   regenerate again: never merge the generated files by hand.

A pull's units that no position places are found from the sections' own ``Unit`` fields, so a section lists nothing extra.
"""

from __future__ import annotations

from collections.abc import Iterator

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

_VERSIONS = {
    "casts": CASTS_VERSION,
    "aims": AIMS_VERSION,
    "grips": GRIPS_VERSION,
    "dispels": DISPELS_VERSION,
    "utility": UTILITY_VERSION,
    "control": CONTROL_VERSION,
    "enemy_control": ENEMY_CONTROL_VERSION,
    "soaks": SOAKS_VERSION,
    "merges": MERGES_VERSION,
    "vulnerable": VULNERABLE_VERSION,
    "kicks": KICKS_VERSION,
    "drops": DROPS_VERSION,
    "holds": HOLDS_VERSION,
    "shields": SHIELDS_VERSION,
    "lethal": LETHAL_VERSION,
    "stack_bursts": STACK_BURSTS_VERSION,
    "mechanics": MECHANICS_VERSION,
    "bursts": BURSTS_VERSION,
    "placed": PLACED_VERSION,
}


class PullScene(BaseModel):
    """What the replay draws beside the pull's positions. Times are ms from fight start; units match the positions'."""

    pull_key: str
    unplaced_units: list[UnplacedUnit] = Field(
        description="The NPCs below that the log never places, so the positions don't list them"
    )
    gaps: list[SceneGap] = Field(description="Sections with rows missing; an empty section not listed here had none")
    casts: list[SceneCast] = Field(
        description="Enemy casts with a cast time, in log order. Only of abilities the encounter file listed when the "
        "pull was loaded"
    )
    aims: list[SceneAim] = Field(
        description="Which way each frontal pointed, for those that finished and whose direction is known, in log order. "
        "One that isn't here went off in a direction the log doesn't settle"
    )
    grips: list[SceneGrip] = Field(description="Casts that move a unit, in log order")
    dispels: list[SceneDispel] = Field(description="Dispels of auras on the pull's players, in log order")
    utility: list[SceneUtility] = Field(
        description="Raid and ally utility casts worth announcing, in log order; grips are in `grips`"
    )
    control: list[SceneControl] = Field(description="Crowd control on players turned against the raid, in log order")
    enemy_control: list[SceneEnemyControl] = Field(
        description="Crowd control the raid put on enemies, in the order applied"
    )
    soaks: list[SceneSoak] = Field(description="Each occurrence of a mechanic players soak, in log order")
    merges: list[SceneMergeSet] = Field(
        description="Each wave of a debuff two players clear by meeting with counts that add up to a set total"
    )
    vulnerable: list[SceneVulnerableHit] = Field(
        description="Hits on a player who had a debuff that makes that hit worse, in log order"
    )
    kicks: list[SceneKick] = Field(
        description="Each enemy cast, channel or instant that must be kicked or was interrupted, with its outcome and "
        "who interrupted it, in log order"
    )
    drops: list[SceneDrop] = Field(description="Debuffs that ended and left something behind, by player, then time")
    holds: list[SceneHold] = Field(description="Who each boss was attacking, in start order")
    shields: list[SceneShield] = Field(description="Enemy buffs the replay shows, such as shields and enrages")
    lethal: list[SceneLethal] = Field(
        description="Each stack count a player held near a debuff's limit, by player, then time. `outcome` says whether "
        "the limit kills or bursts"
    )
    stack_bursts: list[SceneStackBurst] = Field(
        description="Each time a debuff's stacks reached a limit that bursts, in log order. It hits that player alone"
    )
    mechanics: ReplayView = Field(description="What the encounter file says the replay draws; empty without one")
    bursts: list[SceneBurst] = Field(
        description="Enemy spells that hit most of the living raid at once, in log order. Damage over time is one burst"
    )
    placed: list[PlacedSpell] = Field(
        description="Spells the raid put on the floor or cast around themselves, in log order: where each was and who "
        "it reached"
    )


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


def _unplaced(src: SceneSource, sections: list[BaseModel]) -> list[UnplacedUnit]:
    named = {(u.actor_id, u.instance) for u in _units(sections) if src.is_npc(u.actor_id)}
    return [
        UnplacedUnit(actor_id=i, instance=inst, name=src.actors[i].name, game_id=src.actors[i].game_id)
        for i, inst in sorted(named - src.placed, key=lambda u: (u[0], -1 if u[1] is None else u[1]))
    ]


def build_scene(src: SceneSource) -> PullScene:
    cast_rows, cast_gaps = build_casts(src)
    aim_rows, aim_gaps = build_aims(src, cast_rows)
    grip_rows, grip_gaps = build_grips(src)
    dispel_rows, dispel_gaps = build_dispels(src)
    utility_rows, utility_gaps = build_utility(src)
    control_rows, control_gaps = build_control(src)
    held_rows, held_gaps = build_enemy_control(src)
    soak_rows, soak_gaps = build_soaks(src)
    merge_rows, merge_gaps = build_merges(src)
    vulnerable_rows, vulnerable_gaps = build_vulnerable(src, soak_rows)
    kick_rows, kick_gaps = build_kicks(src, cast_rows)
    drop_rows, drop_gaps = build_drops(src)
    hold_rows, hold_gaps = build_holds(src)
    shield_rows, shield_gaps = build_shields(src)
    lethal_rows, lethal_gaps = build_lethal(src)
    stack_rows, stack_gaps = build_stack_bursts(src)
    view, view_gaps = build_mechanics(src)
    burst_rows, burst_gaps = build_bursts(src)
    placed_rows, placed_gaps = build_placed(src)
    gaps = [*cast_gaps, *aim_gaps, *grip_gaps, *dispel_gaps, *utility_gaps, *control_gaps, *held_gaps]
    gaps += [*soak_gaps, *merge_gaps]
    gaps += [*vulnerable_gaps, *kick_gaps, *drop_gaps, *hold_gaps, *shield_gaps, *lethal_gaps, *stack_gaps]
    gaps += [*view_gaps, *burst_gaps, *placed_gaps]
    return PullScene(
        pull_key=src.pull.pull_key,
        unplaced_units=_unplaced(
            src,
            [
                *(*cast_rows, *aim_rows, *grip_rows, *utility_rows, *held_rows),
                *(*kick_rows, *hold_rows, *shield_rows, *burst_rows),
            ],
        ),
        gaps=gaps,
        casts=cast_rows,
        aims=aim_rows,
        grips=grip_rows,
        dispels=dispel_rows,
        utility=utility_rows,
        control=control_rows,
        enemy_control=held_rows,
        soaks=soak_rows,
        merges=merge_rows,
        vulnerable=vulnerable_rows,
        kicks=kick_rows,
        drops=drop_rows,
        holds=hold_rows,
        shields=shield_rows,
        lethal=lethal_rows,
        stack_bursts=stack_rows,
        mechanics=view,
        bursts=burst_rows,
        placed=placed_rows,
    )
