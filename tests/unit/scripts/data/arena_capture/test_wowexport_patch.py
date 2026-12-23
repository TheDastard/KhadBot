"""
tests/unit/scripts/data/arena_capture/test_wowexport_patch.py

The wow.export patch without wow.export: an edit applies only when its anchor occurs exactly as often as expected, a
failed patch writes nothing, and every hook the patched app calls is one ``capture.js`` provides.
"""

from __future__ import annotations

import json
import re

import pytest
from helpers.scripts import SCRIPTS, load_script

patch = load_script("data/arena_capture", "wowexport_patch")


def test_edits_apply_in_order():
    edits = (patch.Edit("a", "b"), patch.Edit("b", "c", count=2), patch.Edit(r"(c)", r"[\1]", count=2, regex=True))
    assert patch.apply_edits("f", "a b", edits) == "[c] [c]"


@pytest.mark.parametrize("text", ["none", "anchor anchor"])
def test_a_moved_or_repeated_anchor_is_named(text):
    with pytest.raises(patch.PatchError, match="app.js: expected 1 of 'anchor', found"):
        patch.apply_edits("app.js", text, (patch.Edit("anchor", "x"),))


def test_a_patch_that_fails_writes_nothing(tmp_path):
    (tmp_path / "src" / "shaders").mkdir(parents=True)
    (tmp_path / "src" / "app.js").write_text("another version")
    (tmp_path / "package.json").write_text(json.dumps({"version": "9.9.9", "chromium-args": ""}))
    with pytest.raises(patch.PatchError):
        patch.patch(tmp_path)
    assert (tmp_path / "src" / "app.js").read_text() == "another version"


def test_every_hook_the_app_calls_exists():
    called = {h for e in patch.APP_EDITS for h in re.findall(r"__cap\?\.(\w+)\?\.\(", e.new)}
    source = (SCRIPTS / "data" / "arena_capture" / "capture.js").read_text(encoding="utf-8")
    provided = set(re.findall(r"\w+", source[source.rindex("return {") :])) - {"return"}
    assert called and called <= provided
    set_here = set(re.findall(r'"(u_capture_\w+)"', source))
    declared = {
        u
        for edits in patch.SHADER_EDITS.values()
        for e in edits
        for u in re.findall(r"uniform[^;]* (u_capture_\w+);", e.new)
    }
    assert declared == set_here  # a uniform nothing sets would silently stay zero
