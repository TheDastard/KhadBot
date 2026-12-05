"""
tests/helpers/encounter/real_fixtures.py

The recorded WCL fixtures under tests/fixtures/encounter/wcl/<code>/ (every report directory except SYNTH01): which reports
are usable, which fights have pages, and an offline ingest of those fights with the filters their older pages were
recorded with (``RECORDED_FILTERS``). The logic lives in ``khadbot.encounter.ingest`` (``recorded.py``);
``scripts/data/build_fixture_data.py`` and ``scripts/data/seed_stack.py`` ingest with the same pinned filters.

Every pull also has the pages of the filters ingest jobs use now (``docs/wcl/replay.md``), which WCL replay serves.
Pinning keeps the offline ingests, and so the goldens and the seeded data, independent of registry and encounter-file
edits, which change those filters.

The pages live in Git LFS. A checkout without ``git lfs pull`` (or with ``GIT_LFS_SKIP_SMUDGE=1``) has pointer files
instead, so such a report counts as absent and the tests that need it skip.
"""

from __future__ import annotations

from typing import Any

from helpers.encounter.synth import FIXTURES
from khadbot.encounter.ingest import ingest_recorded, recorded_fights, recorded_reports
from khadbot.encounter.models import IngestResult
from khadbot.encounter.store import EventStore

__all__ = [
    "RECORDED_BUFF_IDS",
    "RECORDED_FILTERS",
    "REAL_PULLS",
    "REAL_REPORTS",
    "WCL_FIXTURES",
    "fixture_fights",
    "ingest_fixture",
]

WCL_FIXTURES = FIXTURES / "wcl"

# The Buffs filter the first recordings were made with: the cast IDs of the 17 cooldowns the registry held then (Buffs
# filter hash 3c12a331a193). The registry has since grown and gained aura IDs, so offline these pulls have Buffs rows
# for these spells only.
RECORDED_BUFF_IDS: list[int] = [
    633, 1022, 6940, 29166, 31821, 33206, 47788, 51052, 62618, 97462, 98008, 102342, 116841, 116849, 207399, 357170,
    374227,
]  # fmt: skip

# ``ingest_report``'s filter arguments for an offline ingest of the recorded fixtures: ``RECORDED_BUFF_IDS`` for
# defensive Buffs, no offensive or enemy Buffs, and enemy Casts unfiltered, which every recorded pull has.
RECORDED_FILTERS: dict[str, Any] = {
    "defensive_spell_ids": RECORDED_BUFF_IDS,
    "offensive_spell_ids": [],
    "enemy_cast_ids": {},
    "enemy_buffs": False,
}

REAL_REPORTS: list[str] = recorded_reports(WCL_FIXTURES)


def fixture_fights(code: str) -> list[int]:
    """Fights with recorded pages. report.json lists every fight, but only these are in the fixture."""
    return recorded_fights(WCL_FIXTURES, code)


REAL_PULLS: list[str] = [f"{code}:{fight}" for code in REAL_REPORTS for fight in fixture_fights(code)]


async def ingest_fixture(code: str, store: EventStore, fights: list[int] | None = None) -> IngestResult:
    """Ingest a report's recorded fights (or ``fights``) offline into ``store`` with ``RECORDED_FILTERS``."""
    return await ingest_recorded(code, WCL_FIXTURES, store, fights, filters=RECORDED_FILTERS)
