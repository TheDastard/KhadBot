"""
tests/helpers/encounter/scene_rows.py

Made-up rows, actors and encounter files for ``encounter.scene``'s tests, and ``scene`` to build a scene from them.
"""

from __future__ import annotations

import polars as pl

from khadbot.encounter.config_files import EncounterFile, ReplayView
from khadbot.encounter.models import Actor, Pull
from khadbot.encounter.scene import PullScene, SceneSource, build_scene
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA, REPLAY_AURA_SCHEMA

PULL_MS = 60_000
ALICE, BOB, PET, BOSS, ADD, ENVIRONMENT = 1, 2, 3, 10, 11, -1
BOLT, BOLT_DAMAGE, SLAM, SLAM_DAMAGE, KICK, BITE = 900_401, 900_402, 900_501, 900_502, 900_701, 900_702
ABILITIES = {BOLT: "Bolt", BOLT_DAMAGE: "Bolt", SLAM: "Slam", SLAM_DAMAGE: "Shockwave", KICK: "Kick", BITE: "Bite"}


def _actor(actor_id: int, name: str, kind: str, owner: int | None = None) -> Actor:
    return Actor(
        actor_id=actor_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        wcl_type=None,
        sub_type=None,
        owner_id=owner,
        game_id=actor_id * 100 if kind in ("npc", "boss") else None,
    )


ACTORS = [
    _actor(ALICE, "Alice", "player"),
    _actor(BOB, "Bob", "player"),
    _actor(PET, "Rex", "pet", owner=BOB),
    _actor(BOSS, "Boss", "boss"),
    _actor(ADD, "Add", "npc"),
    _actor(ENVIRONMENT, "Environment", "npc"),
]
PULL = Pull(
    report_code="MADEUP01",
    fight_id=1,
    encounter_id=1,
    encounter_name="Made up",
    difficulty=4,
    kill=False,
    start_ms=0,
    end_ms=PULL_MS,
    duration_ms=PULL_MS,
    last_phase=None,
    boss_pct=None,
    friendly_player_ids=[ALICE, BOB],
)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def _row(
    t: int, data_type: str, kind: str, source: int | None, target: int | None, ability: int | None, **more
) -> dict:
    friendly = {ALICE, BOB, PET}
    return {
        "t_ms": t,
        "data_type": data_type,
        "type": kind,
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "source_friendly": source in friendly,
        "target_friendly": target in friendly,
        **more,
    }


def begin(t: int, ability: int = BOLT, caster: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "Casts", "begincast", caster, ENVIRONMENT, ability, source_instance=instance)


def finish(
    t: int,
    ability: int = BOLT,
    caster: int = BOSS,
    target: int | None = ENVIRONMENT,
    instance: int | None = None,
    **more,
) -> dict:
    return _row(t, "Casts", "cast", caster, target, ability, source_instance=instance, **more)


def kick(t: int, stopped: int = BOLT, target: int = BOSS, by: int = ALICE, instance: int | None = None) -> dict:
    return _row(t, "Interrupts", "interrupt", by, target, KICK, extra_ability_id=stopped, target_instance=instance)


def death(t: int, target: int = BOSS, instance: int | None = None) -> dict:
    """An NPC's death, as the Threat data carries it."""
    return _row(t, "Threat", "death", None, target, None, target_instance=instance)


def hit(t: int, player: int, ability: int = BOLT_DAMAGE, caster: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "DamageTaken", "damage", caster, player, ability, amount=1, source_instance=instance)


def swing(t: int, target: int, caster: int = BOSS, instance: int | None = None) -> dict:
    """An NPC's melee swing, as the Threat data carries it."""
    return _row(t, "Threat", "cast", caster, target, 1, source_instance=instance)


def taunt(t: int, by: int, target: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "Threat", "applydebuff", by, target, KICK, target_instance=instance)


def debuff(
    t: int, player: int, ability: int, kind: str = "applydebuff", by: int = BOSS, instance: int | None = None
) -> dict:
    return _row(t, "Debuffs", kind, by, player, ability, source_instance=instance)


def aura_table(*rows: tuple) -> pl.DataFrame:
    """A replay aura table of ``(t_ms, type, ability, source, source instance, target, target instance)`` rows."""
    return pl.DataFrame(list(rows), schema=REPLAY_AURA_SCHEMA, orient="row")


def scene_source(
    *rows: dict,
    positions: list[tuple] | None = None,
    enc: EncounterFile | None = None,
    truncated: list[str] | None = None,
    replay: ReplayView | None = None,
    fetched: list[str] | None = None,
    pull: Pull = PULL,
    **tables: pl.DataFrame | None,
) -> SceneSource:
    """A pull of ``rows``, numbered in time order; BOSS and ADD have a position unless ``positions`` says else.
    ``tables`` are ``SceneSource``'s tables beside the events, not recorded unless given."""
    blank = dict.fromkeys(EVENT_SCHEMA)
    events = pl.DataFrame(
        [{**blank, "seq": i, **r} for i, r in enumerate(sorted(rows, key=lambda r: r["t_ms"]))], schema=EVENT_SCHEMA
    )
    placed = [(0, BOSS, None, 100, 100, 7), (0, ADD, 1, 100, 100, 7)] if positions is None else positions
    table = pl.DataFrame([dict(zip(POSITION_SCHEMA, p, strict=True)) for p in placed], schema=POSITION_SCHEMA)
    return SceneSource.of(
        pull, events, table, ACTORS, ABILITIES, enc, truncated or [], replay=replay, fetched=fetched or [], **tables
    )


def scene(*rows: dict, **kwargs) -> PullScene:
    """The scene of ``scene_source``."""
    return build_scene(scene_source(*rows, **kwargs))


def mechanic(id: str, ability_ids: list[int], kind: str = "unavoidable", **more) -> dict:
    """A mechanic entry of a made-up encounter file."""
    return {"id": id, "name": id.title(), "ability_ids": ability_ids, "kind": kind, "difficulties": ["heroic"], **more}


def encounter(*mechanics: dict, phases: list[dict] | None = None) -> EncounterFile:
    """A made-up heroic encounter file holding ``mechanics``."""
    every = {"difficulties": ["heroic"]}
    one = [{"id": "p1", "name": "One", "start": {"trigger": "pull"}}]
    return EncounterFile.model_validate(
        {
            "encounter_id": 1,
            "name": "Made up",
            "zone": {"id": 1, "name": "Nowhere"},
            "file_version": 1,
            "phases": [{**p, **every} for p in phases or one],
            "mechanics": list(mechanics),
        }
    )
