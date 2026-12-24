"""
encounter/scene/

What the replay draws beside positions, worked out from a pull's stored rows when it is asked for: who cast what and how
it ended. Nothing here feeds the records, the digest or the analyst, and no review's key covers it
(``docs/encounter/replay-scene.md``). The API enters through ``build_scene``.
"""

from __future__ import annotations

from khadbot.encounter.scene.build import PullScene, build_scene, scene_versions
from khadbot.encounter.scene.models import SceneSource

__all__ = ["PullScene", "SceneSource", "build_scene", "scene_versions"]
