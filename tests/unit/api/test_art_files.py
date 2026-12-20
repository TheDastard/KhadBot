"""
tests/unit/api/test_art_files.py

The art manifest: the loader reads a good file and raises ``ConfigurationError`` on a malformed one (not YAML, a
missing or unknown section, a non-positive or non-integer ID); the blob keys; and the coverage check that the shipped
manifest lists every ID the repo's registries and encounter files draw art for.
"""

from __future__ import annotations

import pytest

from khadbot.api.art_files import (
    ART_FILES_PREFIX,
    ART_INDEX_KEY,
    DEFAULT_ART_FILES_PATH,
    file_key,
    load_art_files,
)
from khadbot.api.boss_art import load_boss_art
from khadbot.encounter.config_files import load_all_encounters, load_cooldowns, load_dispel_spells
from khadbot.errors import ConfigurationError

REGENERATE = "uv run python scripts/data/build_art_manifest.py"

GOOD = "portraits:\n  2888: 7966631\nachievements:\n  63523: 7966621\nspells:\n  642: 524354\n  9: null\n"


def _write(tmp_path, text: str):
    path = tmp_path / "art_files.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_good_file_loads(tmp_path):
    files = load_art_files(_write(tmp_path, GOOD))
    assert files.portraits[2888] == 7966631 and files.achievements[63523] == 7966621
    assert files.spells[642] == 524354 and files.spells[9] is None
    assert files.file_ids() == {7966631, 7966621, 524354}
    with pytest.raises(TypeError):
        files.spells[1] = 2  # type: ignore[index]


def test_blob_keys():
    assert file_key(524354) == "art/files/524354.png"
    assert file_key(1).startswith(ART_FILES_PREFIX)
    assert ART_INDEX_KEY == "art/index.json" and not ART_INDEX_KEY.startswith(ART_FILES_PREFIX)


@pytest.mark.parametrize(
    "text",
    [
        "portraits: {",
        "[]",
        "portraits: {}\nachievements: {}\n",  # no spells section
        GOOD + "mounts: {}\n",
        GOOD.replace("2888: 7966631", "0: 7966631"),
        GOOD.replace("2888: 7966631", "2888: -1"),
        GOOD.replace("2888: 7966631", "2888: 0"),
        GOOD.replace("2888: 7966631", "2888: '7966631'"),
        GOOD.replace("2888: 7966631", "'2888': 7966631"),
        GOOD.replace("2888: 7966631", "2888: 1.5"),
        GOOD.replace("2888: 7966631", "2888: true"),
    ],
)
def test_malformed_files_fail_at_load(tmp_path, text):
    with pytest.raises(ConfigurationError):
        load_art_files(_write(tmp_path, text))


def test_a_missing_file_fails_at_load(tmp_path):
    with pytest.raises(ConfigurationError):
        load_art_files(tmp_path / "absent.yaml")


def test_the_manifest_covers_every_art_id_in_the_repo():
    """Reads the repo's own config (default paths), never a test's temporary files."""
    files = load_art_files(DEFAULT_ART_FILES_PATH)
    bosses = load_boss_art().values()
    wanted = {
        "portraits": ({b.journal_encounter_id for b in bosses} - {None}, files.portraits),
        "achievements": ({b.kill_achievement_id for b in bosses} - {None}, files.achievements),
        "spells": (
            {c.spell_id for cat in ("defensive", "offensive", "utility") for c in load_cooldowns(cat).cooldowns}
            | set(load_dispel_spells().spell_ids())
            | {m.icon_id for enc in load_all_encounters().values() for m in enc.mechanics},
            files.spells,
        ),
    }
    for section, (ids, listed) in wanted.items():
        absent = sorted(i for i in ids if i not in listed)
        assert not absent, f"{section} missing from {DEFAULT_ART_FILES_PATH.name}: {absent}; run {REGENERATE}"
