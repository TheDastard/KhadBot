"""
encounter/scene/build.py

A pull's scene: every section, built from one ``SceneSource``.

To add a section:

1. Write ``scene/<section>.py`` with its response models, a ``<SECTION>_VERSION`` and ``build_<section>(src)``, which
   returns the section's rows and its ``SceneGap`` list. Give every event the ``event_ref`` of the row it rests on, name NPCs with
   ``src.unit`` and players by actor ID, and send results, never a list of a player's auras (WEB-57).
2. Here: import them, add the version to ``_VERSIONS`` and a field to ``PullScene``, and fill the field in
   ``build_scene``.
3. In ``scene/models.py``, add the section's name to ``SceneGap.section`` and any new reason to ``SceneGap.reason``. A
   section whose rows the pull never fetched reports a gap, so that empty always means none.
4. If it reads anything ``SceneSource`` lacks (a registry, another file), add that to ``SceneSource`` and its hash to the
   ETag in ``api/scene.py``.
5. Regenerate the contract and the client's types. When two branches both added a section, keep both sides here and
   regenerate again: never merge the generated files by hand.

A pull's units that no position places are found from the sections' own ``Unit`` fields, so a section lists nothing extra.
"""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel, Field

from khadbot.encounter.scene.casts import CASTS_VERSION, SceneCast, build_casts
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit, UnplacedUnit

_VERSIONS = {"casts": CASTS_VERSION}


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
    return PullScene(
        pull_key=src.pull.pull_key,
        unplaced_units=_unplaced(src, [*cast_rows]),
        gaps=[*cast_gaps],
        casts=cast_rows,
    )
