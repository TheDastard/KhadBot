"""
encounter/ingest/replay_auras.py

The two requests only the replay reads, crowd-control debuffs on enemies and movement buffs on players: their spec
keys, and the table their raw pages become (schema: ``store.REPLAY_AURA_SCHEMA``). Their rows never enter the events
frame, so no events hash, record, digest or analyst tool sees them. ``fetch.replay_specs`` builds the specs.
"""

from __future__ import annotations

from collections.abc import Iterable

import polars as pl

from khadbot.encounter.store import REPLAY_AURA_SCHEMA

# Spec key (``FetchSpec.key``) -> the store's aura kind.
REPLAY_SPEC_KINDS = {"Debuffs-Enemies:control": "control", "Buffs:movement": "movement"}
REPLAY_SPEC_KEYS = frozenset(REPLAY_SPEC_KINDS)

# WCL raw field -> table column.
_FIELDS = {
    "type": "type",
    "abilityGameID": "ability_id",
    "sourceID": "source_id",
    "sourceInstance": "source_instance",
    "targetID": "target_id",
    "targetInstance": "target_instance",
}


def replay_aura_table(pages: Iterable[dict], start_ms: int) -> pl.DataFrame:
    """
    One spec's raw pages as a replay aura table in time order (fight-relative ``t_ms``; rows of one millisecond keep
    the order WCL sent them). A row without a time, spell or target is left out.
    """
    cols: dict[str, list] = {name: [] for name in REPLAY_AURA_SCHEMA}
    for page in pages:
        for e in page.get("data") or []:
            if any(e.get(field) is None for field in ("timestamp", "type", "abilityGameID", "targetID")):
                continue
            cols["t_ms"].append(int(e["timestamp"]) - start_ms)
            for raw, column in _FIELDS.items():
                cols[column].append(e.get(raw))
    return pl.DataFrame(cols, schema=REPLAY_AURA_SCHEMA).sort("t_ms", maintain_order=True)
