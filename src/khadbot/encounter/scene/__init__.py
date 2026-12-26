"""
encounter/scene/

What the replay draws beside positions, worked out from a pull's stored rows when it is asked for: who cast what and how
it ended, who moved whom, dispels, utility and crowd control, soaks, merges and hits on vulnerable players, and one
player's casts. Nothing here feeds the records, the digest or the analyst, and no review's key covers it (``docs/encounter/replay-scene.md``). The API enters through
``build_scene`` and ``build_player_casts``.
"""

from __future__ import annotations

from khadbot.encounter.scene.build import PullScene, build_scene, scene_versions
from khadbot.encounter.scene.models import SceneSource
from khadbot.encounter.scene.player_casts import PLAYER_CASTS_VERSION, PlayerCasts, build_player_casts

__all__ = [
    "PLAYER_CASTS_VERSION",
    "PlayerCasts",
    "PullScene",
    "SceneSource",
    "build_player_casts",
    "build_scene",
    "scene_versions",
]
