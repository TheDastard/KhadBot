"""
tests/unit/api/test_npc_portraits.py

The NPC portraits: the shipped files load, and the loader raises ``ConfigurationError`` on an unknown setting, a repeated
name, NPC or display (within a season or across two), an image of no creature, and an empty or missing file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from khadbot.api.portraits import load_portrait_file, load_portraits
from khadbot.errors import ConfigurationError

A = "{name: a, npc_ids: [1], display_id: 2}"


def _season(folder: Path, name: str, creatures: str, rest: str = "") -> None:
    (folder / f"{name}.yaml").write_text(f"creatures: [{creatures}]\n{rest}")


def test_the_shipped_portraits_load():
    assert load_portraits().by_display[142077].npc_ids == (259927,)


def test_portraits_are_keyed_by_display_with_their_image(tmp_path):
    _season(tmp_path, "s1", A + ", {name: b, npc_ids: [], display_id: 3, radius: 6.5}", f"images: {{a: {'ab' * 32}}}\n")
    found = load_portraits(tmp_path).by_display
    assert (found[2].season, found[2].name, found[2].npc_ids, found[2].image) == ("s1", "a", (1,), "ab" * 32)
    assert found[2].radius is None
    assert (found[3].image, found[3].radius) == (None, 6.5)
    assert load_portraits(tmp_path / "missing").by_display == {}


@pytest.mark.parametrize(
    ("creatures", "rest"),
    [
        ("{name: a, npc_ids: [1], display_id: 2, zom: 1.5}", ""),
        (A + ", {name: b, npc_ids: [1], display_id: 3}", ""),
        (A + ", {name: a, npc_ids: [], display_id: 3}", ""),
        (A + ", {name: b, npc_ids: [], display_id: 2}", ""),
        ("", ""),
        (A, f"images: {{b: {'ab' * 32}}}\n"),
        (A, "images: {a: abc}\n"),
    ],
    ids=["unknown setting", "npc twice", "name twice", "display twice", "empty", "image of nobody", "short hash"],
)
def test_a_wrong_file_is_refused(tmp_path, creatures, rest):
    _season(tmp_path, "s1", creatures, rest)
    with pytest.raises(ConfigurationError):
        load_portraits(tmp_path)


def test_two_seasons_cannot_claim_one_npc(tmp_path):
    _season(tmp_path, "s1", A)
    _season(tmp_path, "s2", "{name: a, npc_ids: [1], display_id: 9}")
    with pytest.raises(ConfigurationError, match="NPC listed twice: 1"):
        load_portraits(tmp_path)


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ConfigurationError):
        load_portrait_file(tmp_path / "s1.yaml")
