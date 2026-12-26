"""
encounter/scene/mechanics.py

The encounter file's replay facts for the pull's difficulty (``config_files.ReplayView``), served as they are: debuffs
and enemy buffs by aura ability ID, soaks by ability ID and frontals by cast ID. A field added to the view reaches the
replay with no change here.
"""

from __future__ import annotations

from khadbot.encounter.config_files import ReplayView
from khadbot.encounter.scene.models import SceneGap, SceneSource

MECHANICS_VERSION = 1  # part of the scene's ETag: raise it when the same file gives another answer


def build_mechanics(src: SceneSource) -> tuple[ReplayView, list[SceneGap]]:
    """The pull's replay facts; empty when no encounter file covers its difficulty."""
    return src.replay, []


__all__ = ["MECHANICS_VERSION", "build_mechanics"]
