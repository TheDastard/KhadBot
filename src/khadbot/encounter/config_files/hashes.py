"""
encounter/config_files/hashes.py

The content hashes that key derived data.
"""

from __future__ import annotations

import hashlib
from typing import Any

import orjson
from pydantic import BaseModel

from khadbot.encounter.config_files.cooldowns import CooldownBuilds, CooldownRegistry, SpellReaches
from khadbot.encounter.config_files.encounter_file import EncounterFile
from khadbot.encounter.config_files.memo import _derived
from khadbot.encounter.config_files.registries import FriendlyDamageRegistry
from khadbot.encounter.config_files.replay_fields import ReplayView
from khadbot.encounter.config_files.replay_lists import ReplayUtility


def replay_hash(view: ReplayView) -> str:
    """The content hash of what the replay reads from an encounter file, which ``encfile_hash`` doesn't cover."""
    return _content_hash(view)


def _content_hash(model: BaseModel, exclude: dict[str, Any] | None = None) -> str:
    """First 12 hex of SHA-256 over the canonical JSON dump, memoized per model object and ``exclude``."""

    def compute() -> str:
        data = model.model_dump(mode="json", by_alias=True, exclude=exclude)
        return hashlib.sha256(orjson.dumps(data, option=orjson.OPT_SORT_KEYS)).hexdigest()[:12]

    return _derived(model, f"hash:{exclude!r}", compute)


def encfile_hash(enc: EncounterFile | None) -> str:
    """
    The content hash of an encounter file or view. A mechanic's ``verified`` flag, ``fix`` line and ``replay`` block
    and a burn window's ``ends_with_adds`` and ``opens_with`` are left out: they are for readers and analysis never
    reads them, so changing any keeps annotations, digests and findings cached.
    """
    if enc is None:
        return "none"
    return _content_hash(
        enc,
        exclude={
            "mechanics": {"__all__": {"fix", "verified", "replay"}},
            "burn_windows": {"__all__": {"ends_with_adds", "opens_with"}},
        },
    )


def cooldowns_hash(registry: CooldownRegistry) -> str:
    return _content_hash(registry)


def friendly_damage_hash(registry: FriendlyDamageRegistry) -> str:
    return _content_hash(registry)


def replay_utility_hash(utility: ReplayUtility) -> str:
    """For the replay's ETag only; no records or findings key holds it."""
    return _content_hash(utility)


def spell_reach_hash(reaches: SpellReaches) -> str:
    """For the replay's ETag only; no records or findings key holds it."""
    return _content_hash(reaches)


def cooldown_builds_hash(builds: CooldownBuilds) -> str:
    return _content_hash(builds)
