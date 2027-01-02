"""
tests/unit/encounter/scene/test_build.py

``encounter.scene.build``: how the sections are declared on ``PullScene``, and that one feeding others runs once.
"""

from __future__ import annotations

import sys
from collections import Counter
from typing import get_args

from helpers.encounter.scene_rows import scene_source

from khadbot.encounter.scene import build, build_scene, scene_versions
from khadbot.encounter.scene.casts import build_casts
from khadbot.encounter.scene.models import SectionName
from khadbot.encounter.scene.soaks import build_soaks


def test_every_field_but_the_scenes_own_declares_one_section():
    declared = {
        name: sum(isinstance(m, build._Section) for m in field.metadata)
        for name, field in build.PullScene.model_fields.items()
    }
    own = {"pull_key": 0, "unplaced_units": 0, "gaps": 0}
    assert declared == {name: own.get(name, 1) for name in declared}
    assert set(own) <= set(declared)


def test_every_section_but_the_mechanics_view_can_report_a_gap():
    assert set(get_args(SectionName)) == set(scene_versions()) - {"mechanics"}


def test_a_builder_that_feeds_other_sections_runs_once_per_scene():
    watched = {build_casts.__code__: "casts", build_soaks.__code__: "soaks"}
    runs: Counter[str] = Counter()

    def count(frame, event, arg):
        if event == "call" and frame.f_code in watched:
            runs[watched[frame.f_code]] += 1

    src = scene_source()
    previous = sys.getprofile()
    sys.setprofile(count)
    try:
        build_scene(src)
    finally:
        sys.setprofile(previous)
    assert runs == {"casts": 1, "soaks": 1}
