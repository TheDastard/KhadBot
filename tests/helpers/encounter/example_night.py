"""
tests/helpers/encounter/example_night.py

The example night (``tests/fixtures/encounter/example_night/``): one guild's 17 pulls of Mythic Vashnik the Malignant,
16 wipes and a kill, reduced to what a pull page is built from. Each pull is one plain JSON file in git, not LFS, so
every checkout has it. ``scripts/data/build_example_night.py`` writes the files from these models and
``example_night`` reads them back. The folder's README says what is in them and how to rebuild them.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Literal

import polars as pl
from pydantic import BaseModel, ConfigDict

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.death_verdicts import DeathFacts
from khadbot.encounter.analysis.health import raid_seconds
from khadbot.encounter.analysis.occurrences import MechanicOccurrence
from khadbot.encounter.analysis.pull_facts import Death, Failure, PullFacts, Source, window_of
from khadbot.encounter.analysis.tank_hits import Defensive
from khadbot.encounter.annotate import Annotated
from khadbot.encounter.config_files import EncounterFile, load_encounter_view
from khadbot.encounter.digest import PullRecords
from khadbot.encounter.models import Actor, AggroBand, AggroTaunt, MechanicCluster, Pull, make_ref
from khadbot.encounter.records_store import StoredRecords

EXAMPLE_NIGHT_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "encounter" / "example_night"
EXAMPLE_NIGHT_CODE = "PXtykQ9xrwgJ81h3"

# A ``NightOccurrences`` row: these fields, with the ``seq`` of the cluster's ``event_ref`` after the first.
CLUSTER_FIELDS = ("cluster", "t_ms", "end_ms", "phase_id", "hits", "players", "damage", "failures", "failed_players")

# A ``NightPull.casts`` row, as these event columns.
CAST_SCHEMA = {
    "seq": pl.UInt32,
    "t_ms": pl.Int32,
    "type": pl.String,
    "mechanic_id": pl.String,
    "source_id": pl.Int32,
    "source_instance": pl.Int32,
    "target_id": pl.Int32,
    "target_instance": pl.Int32,
    "extra_ability_id": pl.Int32,
    "is_failure": pl.Boolean,
    "phase_id": pl.String,
}
RaidCastRow = tuple[str, int, int | None]  # a raid cooldown's cast: its ref, who cast it, when its effect ended
CastRow = tuple[int, int, str, str | None, int | None, int | None, int | None, int | None, int | None, bool, str | None]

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


class NightFacts(_Model):
    """
    What ``analysis.pull_facts`` read from the events, where the rest of the pull doesn't hold it: ``NightPull.facts``
    puts the whole together again. Each death's and each stretch's figures are percent of full health by source key.
    """

    tanks: list[int]
    sources: list[tuple[str, str, str | None, str | None, list[int]]]  # ``Source``'s fields
    window_sources: dict[str, str]  # by window ID
    # Per death, in the records' order: killer, health lost in the last ten and three seconds, and whether no hit
    # explains it.
    deaths: list[tuple[str | None, dict[str, float], dict[str, float], bool]]
    # Source, time, the failure rows' ``seq``s, players charged, whether the raid is, players hit, mean damage.
    failures: list[tuple[str, int, list[int], list[int], bool, list[int], float]]
    stretches: list[dict[str, float]]


class NightPull(_Model):
    pull: Pull
    players: list[NightPlayer]
    records: StoredRecords
    occurrences: list[NightOccurrences]  # a mechanic with no hits is left out
    failures: list[NightFailure]
    lives: list[NightLife]
    health: list[NightHealth]
    cause_facts: NightFacts
    death_facts: list[DeathFacts]  # what each death's verdict reads, in the records' order
    # Malignance's casts, and the rows that stop one (``CAST_SCHEMA``'s columns).
    casts: list[CastRow]
    mechanic_occurrences: list[MechanicOccurrence]  # ``analysis.occurrences.mechanic_occurrences``' answer
    raid_casts: list[RaidCastRow]  # every raid-wide defensive cast, in the records' order
    damage_per_s: list[int]  # ``analysis.per_second``
    healing_per_s: list[int]
    full_health: dict[int, int]  # each player's, by actor ID, as ``analysis.pull_facts`` works it out

    def cast_records(self) -> PullRecords:
        """
        ``pull_records()`` whose events are ``casts`` alone: enough for what Malignance did, and nothing else.
        """
        frame = pl.DataFrame(self.casts, schema=CAST_SCHEMA, orient="row").with_columns(
            source_friendly=pl.lit(False), target_friendly=pl.lit(False), ability_id=pl.lit(None, pl.Int32)
        )
        annotated = Annotated.lazy(self.pull, lambda: frame, [], self.records.digest.cutoff_ms, "")
        return replace(self.pull_records(), annotated=annotated)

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

    def facts(self) -> PullFacts:
        """What the wipe rule reads, as ``pull_facts`` gathers it without positions."""
        found, key = self.cause_facts, self.pull.pull_key
        enc = self._encounter()
        back = [min((t for t in (x.resurrected_ms, x.acted_ms) if t is not None), default=None) for x in self.lives]
        again: dict[int, list[int]] = {}
        died: dict[int, list[int]] = {}
        for x, t in zip(self.lives, back, strict=True):
            died.setdefault(x.actor_id, []).append(x.died_ms)
            again.setdefault(x.actor_id, []).extend([t] if t is not None else [])
        return PullFacts(
            duration_ms=self.pull.duration_ms,
            players=tuple(self.pull.friendly_player_ids),
            tanks=frozenset(found.tanks),
            deaths=tuple(
                Death(d.ref, d.t_ms, d.actor_id, d.name, killer, fatal, last, unexplained, back_ms=t)
                for d, (killer, fatal, last, unexplained), t in zip(
                    self.records.deaths, found.deaths, back, strict=True
                )
            ),
            seconds=tuple(raid_seconds({h.actor_id: h.low_pct for h in self.health}, Lives(died, again))),
            stretches=tuple(found.stretches),
            failures=tuple(
                Failure(
                    source, t, tuple(make_ref(key, "event", s) for s in seqs), frozenset(who), raid, frozenset(hit), pct
                )
                for source, t, seqs, who, raid, hit, pct in found.failures
            ),
            windows=tuple(window_of(found.window_sources[w.window_id], w) for w in self.records.windows),
            mechanics={m.id: m for m in enc.mechanics} if enc else {},
            sources={k: Source(k, name, m, w, tuple(ids)) for k, name, m, w, ids in found.sources},
        )

    def pull_records(self) -> PullRecords:
        """The pull's records. Its events aren't here, so reading ``annotated.frame`` raises."""

        def no_events() -> pl.DataFrame:
            raise AssertionError(f"the example night holds no events for {self.pull.pull_key}")

        r = self.records
        return PullRecords(
            pull=self.pull,
            annotated=Annotated.lazy(self.pull, no_events, [], None, ""),
            enc=self._encounter(),
            actors=[
                Actor(
                    actor_id=p.actor_id,
                    name=p.name,
                    kind="player",
                    wcl_type="Player",
                    sub_type=p.class_name,
                    owner_id=None,
                    game_id=None,
                )
                for p in self.players
            ],
            abilities={},
            deaths=r.deaths,
            mechanics=r.mechanics,
            cooldowns=r.cooldowns,
            windows=r.windows,
            burns=list(r.digest.burn_windows),
            digest=r.digest,
        )

    def _encounter(self) -> EncounterFile | None:
        return load_encounter_view(self.pull.encounter_id, self.pull.difficulty)


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


class NightViews(_Model):
    """What the burn windows and tanks views read from one pull's events, kept apart from ``NightPull``."""

    fight_id: int
    bands: list[AggroBand]  # ``analysis.aggro.boss_bands``
    taunts: list[AggroTaunt]  # ``analysis.aggro.boss_taunts``
    bosses: dict[int, str]  # the names of the actors the bands hold
    defensives: list[Defensive]  # ``analysis.tank_hits.defensives_up``
    set_openings: dict[str, list[int]]  # ``analysis.burn_results.set_openings``


class NightViewFile(_Model):
    pulls: list[NightViews]


def views_path(root: Path = EXAMPLE_NIGHT_DIR) -> Path:
    return root / "views" / "night.json"


@cache
def night_views() -> dict[int, NightViews]:
    """Each pull's ``NightViews``, by WCL fight ID."""
    return {p.fight_id: p for p in NightViewFile.model_validate_json(views_path().read_bytes()).pulls}


def pull_path(fight_id: int, root: Path = EXAMPLE_NIGHT_DIR) -> Path:
    return root / f"{fight_id:02d}.json"


@cache
def example_night() -> tuple[NightPull, ...]:
    """Every pull of the night in order. Shared by the tests of one process, so copy a pull before changing it."""
    return tuple(NightPull.model_validate_json(p.read_bytes()) for p in sorted(EXAMPLE_NIGHT_DIR.glob("*.json")))


def example_pull(fight_id: int) -> NightPull:
    """One pull of the night by its WCL fight ID."""
    return next(p for p in example_night() if p.pull.fight_id == fight_id)
