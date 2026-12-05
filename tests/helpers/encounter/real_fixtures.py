"""
tests/helpers/encounter/real_fixtures.py

The recorded WCL fixtures under tests/fixtures/encounter/wcl/: which reports are usable, which fights have pages, and
the one way to ingest them, through WCL replay (``docs/wcl/replay.md``). ``ingest_recording`` runs the normal ingest
(``ingest_report``) on a WCL client whose transport answers from the recordings, into a throwaway raw page cache, so
the fixture directories are only ever read. The tests, ``scripts/data/build_fixture_data.py`` and
``scripts/data/seed_stack.py`` all ingest through it.

The real reports (``REAL_REPORTS``, every report directory with pages except SYNTH01) are ingested with the filters
their older pages were recorded with (``RECORDED_FILTERS``), and SYNTH01 with its own (``SYNTH_FILTERS``); both per
pull, with no batch streams. Every real pull also has the pages of the filters ingest jobs use now, which a stock
replayed job asks for. Pinning keeps the fixture ingests, and so the goldens and the seeded data, independent of
registry and encounter-file edits, which change those filters.

The pages live in Git LFS. A checkout without ``git lfs pull`` (or with ``GIT_LFS_SKIP_SMUDGE=1``) has pointer files
instead, so such a report counts as absent and the tests that need it skip.
"""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from helpers.encounter.synth import FIXTURES, SYNTH_FILTERS
from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.models import IngestResult
from khadbot.encounter.store import EventStore
from khadbot.wcl.client import WarcraftLogsClient
from khadbot.wcl.replay import ReplayTransport

__all__ = [
    "RECORDED_BUFF_IDS",
    "RECORDED_FILTERS",
    "REAL_PULLS",
    "REAL_REPORTS",
    "SYNTHETIC_REPORTS",
    "WCL_FIXTURES",
    "fixture_fights",
    "ingest_fixture",
    "ingest_recording",
    "ingest_synth",
    "is_recorded",
    "recorded_fights",
    "recorded_reports",
]

WCL_FIXTURES = FIXTURES / "wcl"

# Synthetic reports use their own encounter file and registry, so they are never part of the real set.
SYNTHETIC_REPORTS = ("SYNTH01",)

_LFS_POINTER = b"version https://git-lfs"

# The Buffs filter the first recordings were made with: the cast IDs of the 17 cooldowns the registry held then (Buffs
# filter hash 3c12a331a193). The registry has since grown and gained aura IDs, so offline these pulls have Buffs rows
# for these spells only.
RECORDED_BUFF_IDS: list[int] = [
    633, 1022, 6940, 29166, 31821, 33206, 47788, 51052, 62618, 97462, 98008, 102342, 116841, 116849, 207399, 357170,
    374227,
]  # fmt: skip

# ``ingest_report``'s filter arguments for the real recorded fixtures: ``RECORDED_BUFF_IDS`` for defensive Buffs, no
# offensive or enemy Buffs, and enemy Casts unfiltered, which every recorded pull has.
RECORDED_FILTERS: dict[str, Any] = {
    "defensive_spell_ids": RECORDED_BUFF_IDS,
    "offensive_spell_ids": [],
    "enemy_cast_ids": {},
    "enemy_buffs": False,
}

# ---------------------------------------------------------------------------
# Which reports and fights are recorded
# ---------------------------------------------------------------------------


def is_recorded(root: Path, code: str) -> bool:
    """True if ``<root>/<code>/report.json`` exists and holds real bytes, not a Git LFS pointer."""
    meta = Path(root) / code / "report.json"
    if not meta.is_file():
        return False
    with meta.open("rb") as fh:
        return not fh.read(len(_LFS_POINTER)).startswith(_LFS_POINTER)


def recorded_fights(root: Path, code: str) -> list[int]:
    """Fights with recorded pages. report.json lists every fight, but only these have pages."""
    return sorted(int(p.name) for p in (Path(root) / code).iterdir() if p.is_dir() and p.name.isdigit())


def recorded_reports(root: Path = WCL_FIXTURES, *, exclude: Collection[str] = SYNTHETIC_REPORTS) -> list[str]:
    """
    Report codes under ``root`` with real recorded metadata and at least one fight's pages, sorted. A report with
    metadata alone (one a recorded search listed) has nothing to ingest, so it isn't one.
    """
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(
        p.name
        for p in root.iterdir()
        if p.is_dir() and p.name not in exclude and is_recorded(root, p.name) and recorded_fights(root, p.name)
    )


REAL_REPORTS: list[str] = recorded_reports(WCL_FIXTURES)


def fixture_fights(code: str) -> list[int]:
    """Fights with recorded pages. report.json lists every fight, but only these are in the fixture."""
    return recorded_fights(WCL_FIXTURES, code)


REAL_PULLS: list[str] = [f"{code}:{fight}" for code in REAL_REPORTS for fight in fixture_fights(code)]

# ---------------------------------------------------------------------------
# Ingest through WCL replay
# ---------------------------------------------------------------------------

# Obviously fake credentials: replay answers the client-credentials grant itself and nothing reaches WCL.
_CLIENT_ID = "replay-fixture-client"
_CLIENT_SECRET = "replay-fixture-secret-do-not-use"  # noqa: S105

# One transport per recording root, shared by every ingest in the process, so each page chain is indexed once. Its
# budget is never the limit: the budget tests build transports of their own.
_transports: dict[Path, ReplayTransport] = {}
_transports_lock = threading.Lock()


def replay_transport(root: Path = WCL_FIXTURES) -> ReplayTransport:
    """The process's replay transport over the recordings under ``root``."""
    key = Path(root).resolve()
    with _transports_lock:
        if key not in _transports:
            _transports[key] = ReplayTransport(key, limit_per_hour=1e12)
        return _transports[key]


async def ingest_recording(
    code: str,
    store: EventStore,
    fights: list[int] | None = None,
    *,
    filters: Mapping[str, Any],
    root: Path = WCL_FIXTURES,
    cache: RawPageCache | None = None,
) -> IngestResult:
    """
    Ingest a recorded report's fights (default: every fight with pages) into ``store`` with the normal ingest, on a
    WCL client that WCL replay answers from the recordings under ``root``. Pulls are fetched one by one, as they were
    recorded; nothing goes to the network, and a request nobody recorded fails its pull.

    ``filters`` are ``ingest_report``'s filter arguments and must name pages the recording holds. The fetched pages go
    to ``cache``, or to a throwaway cache deleted afterwards.
    """
    fight_ids = fights or recorded_fights(root, code)
    with tempfile.TemporaryDirectory(prefix="khadbot-replay-") as scratch:
        async with WarcraftLogsClient(_CLIENT_ID, _CLIENT_SECRET, transport=replay_transport(root)) as client:
            return await ingest_report(
                code,
                fight_ids,
                store=store,
                cache=cache if cache is not None else RawPageCache(Path(scratch)),
                client=client,
                batch=False,
                **filters,
            )


async def ingest_fixture(code: str, store: EventStore, fights: list[int] | None = None) -> IngestResult:
    """Ingest a real report's recorded fights (or ``fights``) into ``store`` with ``RECORDED_FILTERS``."""
    return await ingest_recording(code, store, fights, filters=RECORDED_FILTERS)


async def ingest_synth(
    store: EventStore, fights: list[int] | None = None, *, root: Path = WCL_FIXTURES, cache: RawPageCache | None = None
) -> IngestResult:
    """Ingest SYNTH01's fights (or ``fights``) into ``store`` with the filters it was recorded with."""
    return await ingest_recording("SYNTH01", store, fights, filters=SYNTH_FILTERS, root=root, cache=cache)
