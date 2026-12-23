"""
tests/helpers/encounter/example_night.py

The example night (``tests/fixtures/encounter/example_night/``): one guild's 17 pulls of Mythic Vashnik the Malignant,
16 wipes and a kill, reduced to what a pull page is built from. Each pull is one plain JSON file in git, not LFS, so
every checkout has it. ``scripts/data/build_example_night.py`` writes the files from these models and
``example_night`` reads them back. The folder's README says what is in them and how to rebuild them.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from khadbot.encounter.models import MechanicCluster, Pull, make_ref
from khadbot.encounter.records_store import StoredRecords

EXAMPLE_NIGHT_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "encounter" / "example_night"
EXAMPLE_NIGHT_CODE = "PXtykQ9xrwgJ81h3"

# A ``NightOccurrences`` row: these fields, with the ``seq`` of the cluster's ``event_ref`` after the first.
CLUSTER_FIELDS = ("cluster", "t_ms", "end_ms", "phase_id", "hits", "players", "damage", "failures", "failed_players")

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NightPlayer(_Model):
    actor_id: int
    name: str
    class_name: str | None
    role: Literal["tank", "healer", "damage"]
    role_source: Literal["build", "log"]  # the player's spec, or what they did this night when no build is stored


class NightFailure(_Model):
    """A failure that belongs to no cluster of hits (``analysis.mechanics.UnclusteredFailure``)."""

    t_ms: int
    mechanic_id: str
    player: str | None  # who it is charged to; None when it is the raid's
    target: str | None
    seq: int


class NightLife(_Model):
    """One death, and the first rows after it that show the player alive again (None when there is none)."""

    actor_id: int
    died_ms: int
    resurrected_ms: int | None  # a resurrect landing on them
    acted_ms: int | None  # a cast of their own


class NightHealth(_Model):
    """
    One player's lowest health reading in each second of the pull, from second 0; None for a second with no reading.
    A reading is the health a damage or heal row shows for its target after the hit or heal, in percent.
    """

    actor_id: int
    low_pct: list[float | None]


class NightOccurrences(_Model):
    """One mechanic's clusters as rows of ``CLUSTER_FIELDS``, which take half the space of ``MechanicCluster`` dumps."""

    mechanic_id: str
    rows: list[tuple[int, int, int, int, str | None, int, int, int, int, list[str]]]


class NightPull(_Model):
    pull: Pull
    players: list[NightPlayer]
    records: StoredRecords
    occurrences: list[NightOccurrences]  # a mechanic with no hits is left out
    failures: list[NightFailure]
    lives: list[NightLife]
    health: list[NightHealth]

    def clusters(self, mechanic_id: str) -> list[MechanicCluster]:
        """One mechanic's clusters, as ``analysis.mechanics.mechanic_clusters`` returned them."""
        found = next((o.rows for o in self.occurrences if o.mechanic_id == mechanic_id), [])
        return [
            MechanicCluster(
                event_ref=make_ref(self.pull.pull_key, "event", seq),
                **dict(zip(CLUSTER_FIELDS, (cluster, *rest), strict=True)),
            )
            for cluster, seq, *rest in found
        ]


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def pull_path(fight_id: int, root: Path = EXAMPLE_NIGHT_DIR) -> Path:
    return root / f"{fight_id:02d}.json"


@cache
def example_night() -> tuple[NightPull, ...]:
    """Every pull of the night in order. Shared by the tests of one process, so copy a pull before changing it."""
    return tuple(NightPull.model_validate_json(p.read_bytes()) for p in sorted(EXAMPLE_NIGHT_DIR.glob("*.json")))


def example_pull(fight_id: int) -> NightPull:
    """One pull of the night by its WCL fight ID."""
    return next(p for p in example_night() if p.pull.fight_id == fight_id)
