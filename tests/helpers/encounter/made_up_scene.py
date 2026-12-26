"""
tests/helpers/encounter/made_up_scene.py

A made-up boss, raid and log rows for ``encounter.scene``'s sections that follow an encounter file: soaks, merges and
hits on vulnerable players. The IDs are fake. A test gives only the mechanics, so nothing in the code can know them.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Actor, Pull
from khadbot.encounter.scene import SceneSource
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA

PULL_MS = 120_000
RAID = list(range(1, 21))
BOSS = 50


def mechanic(ident: str, ability_ids: list[int], **more: Any) -> dict:
    return {
        "id": ident,
        "name": ident.replace("_", " ").capitalize(),
        "description": "Made up.",
        "difficulties": ["heroic"],
        "ability_ids": ability_ids,
        "kind": "soak",
        "cluster_window_ms": 3000,
        **more,
    }


def boss_file(*mechanics: dict, encounter_id: int = 1) -> dict:
    return {
        "file_version": 1,
        "encounter_id": encounter_id,
        "name": "Made up",
        "zone": {"id": 1, "name": "Zone"},
        "phases": [{"id": "p1", "name": "One", "difficulties": ["heroic"], "start": {"trigger": "pull"}}],
        "mechanics": list(mechanics),
    }


def _row(t: int, data_type: str, kind: str, source: int | None, target: int | None, ability: int, **more: Any) -> dict:
    return {
        "t_ms": t,
        "data_type": data_type,
        "type": kind,
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "source_friendly": source in RAID,
        "target_friendly": target in RAID,
        **more,
    }


def boss_cast(t: int, ability: int, kind: str = "cast") -> dict:
    return _row(t, "Casts", kind, BOSS, None, ability)


def hit(t: int, player: int, ability: int, size: int = 1000, **more: Any) -> dict:
    row = {"amount": size, "unmitigated": size, "absorbed": 0, "hit_type": 1, **more}
    return _row(t, "DamageTaken", "damage", BOSS, player, ability, **row)


def aura(t: int, player: int, ability: int, kind: str = "applydebuff", stack: int | None = None) -> dict:
    return _row(t, "Debuffs", kind, BOSS, player, ability, stack=stack)


def death(t: int, player: int) -> dict:
    return _row(t, "Deaths", "death", None, player, 0)


def source(
    file: dict | None, *rows: dict, at: list[tuple[int, int, float]] | None = None, truncated: tuple[str, ...] = ()
) -> SceneSource:
    """``rows`` in time order, ties as given; ``at`` places players: ``(t_ms, player, yards)`` along one axis."""
    blank = dict.fromkeys(EVENT_SCHEMA)
    ordered = sorted(rows, key=lambda r: r["t_ms"])
    events = pl.DataFrame([{**blank, "seq": i, **r} for i, r in enumerate(ordered)], schema=EVENT_SCHEMA)
    placed = [
        dict(zip(POSITION_SCHEMA, (t, player, None, round(yd * 100), 0, 7), strict=True)) for t, player, yd in at or []
    ]
    actors = [
        Actor(
            actor_id=i,
            name=f"Player{i}" if i in RAID else "Boss",
            kind="player" if i in RAID else "boss",
            wcl_type=None,
            sub_type=None,
            owner_id=None,
            game_id=None if i in RAID else 5000,
        )
        for i in [*RAID, BOSS]
    ]
    pull = Pull(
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
        friendly_player_ids=RAID,
    )
    enc = EncounterFile.model_validate(file).for_difficulty("heroic") if file is not None else None
    positions = pl.DataFrame(placed, schema=POSITION_SCHEMA)
    return SceneSource.of(pull, events, positions, actors, {}, enc, list(truncated))
