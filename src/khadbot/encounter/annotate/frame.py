"""
encounter/annotate/frame.py

The annotated frame: a pull's normalized events plus the annotation columns.

    phase_id           Utf8   phase active at t_ms (null before the pull or without an encounter file)
    mechanic_id        Utf8   mechanic owning ability_id (any event type)
    cluster_id         Int32  1-based cluster within the mechanic; set on hits only
    is_failure         Bool   row is a failure under the mechanic's rule
    blamed_id          Int32  on failure rows, the player charged with the failure: the player hit for most
                              rules, the player a ``blame`` spec points at for ``per_cluster`` (none for
                              ``by: nobody``); null if no one
    window_id          Utf8   damage window owning ability_id; set on hits only
    window_occurrence  Int32  1-based occurrence of the window; set on hits only
    burn_id            Utf8   burn window owning ability_id; set on its markers only (hits on players and casts
                              by enemies, in the window's ``phases`` when it has them)
    burn_occurrence    Int32  1-based occurrence of the burn window; set on its markers only
    blame_state        Utf8   on per_cluster failure rows (every blame but ``nobody``), where the
                              blamed player was at the hit: ``beyond_reach`` / ``in_reach`` (alive, farther than
                              or within the blame's ``reach_yd`` from the NPC), ``dead`` (a Deaths row at or
                              before the hit and nothing they did since), ``alive`` (no ``reach_yd`` set; for
                              ``nearest_carrier``, the carrier charged),
                              ``no_position`` (no sample recent enough), ``no_holder`` (``blamed_id`` is null);
                              null on every other row
    blame_dist_yd      Float32  with blame_state, the blamed player's distance from the NPC in yards (0.1), or
                              for ``nearest_carrier`` from the occurrence's victim;
                              null when dead, without a position or without a holder
    blame_pos_age_ms   Int32  with blame_dist_yd, the age of the player's position sample
    blame_x, blame_y   Int32  with blame_dist_yd, that sample's position in WCL units (``store.POSITION_SCHEMA``)
    blame_map_id       Int32  with blame_dist_yd, that sample's map
    range_state        Utf8   on the hits of a mechanic whose rule has a ``range``: ``within`` (at most its
                              distance), ``beyond`` (farther) or ``unplaced`` (no usable sample, so not judged);
                              null on every other row
    range_dist_yd      Float32  with range_state, the distance the hit was judged by (0.1); null when unplaced
    range_pos_age_ms   Int32  with range_dist_yd, the age of the hit player's sample it was measured from
    range_x, range_y   Int32  with range_dist_yd, that sample's position in WCL units
    range_map_id       Int32  with range_dist_yd, that sample's map

A "hit" is a ``damage`` event on a friendly target. ``ANNOTATION_VERSION`` is bumped whenever the columns
or their rules change, so cached frames are rebuilt. ``aggro_events`` reads who each NPC was attacking from
the Threat data; failure blame and the aggro analysis both use it.

``Annotated.lazy`` makes an ``Annotated`` whose frame is loaded on first access: a records-store hit knows the
phases and cutoff from the annotation cache's sidecar, and most readers (the digest, deaths, cooldowns) never touch
the frame.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection
from typing import Any

import polars as pl

from khadbot.encounter.models import PhaseSpan, Pull

ANNOTATION_COLUMNS: dict[str, pl.DataType] = {
    "phase_id": pl.Utf8(),
    "mechanic_id": pl.Utf8(),
    "cluster_id": pl.Int32(),
    "is_failure": pl.Boolean(),
    "blamed_id": pl.Int32(),
    "window_id": pl.Utf8(),
    "window_occurrence": pl.Int32(),
    "burn_id": pl.Utf8(),
    "burn_occurrence": pl.Int32(),
    "blame_state": pl.Utf8(),
    "blame_dist_yd": pl.Float32(),
    "blame_pos_age_ms": pl.Int32(),
    "blame_x": pl.Int32(),
    "blame_y": pl.Int32(),
    "blame_map_id": pl.Int32(),
    "range_state": pl.Utf8(),
    "range_dist_yd": pl.Float32(),
    "range_pos_age_ms": pl.Int32(),
    "range_x": pl.Int32(),
    "range_y": pl.Int32(),
    "range_map_id": pl.Int32(),
}

# Bump when annotation columns or failure rules change, so cached frames are rebuilt.
ANNOTATION_VERSION = 15


class Annotated:
    """
    A pull's annotated frame with the phases, cutoff and encounter-file hash it was annotated with. Immutable.

    ``frame`` is either given or, for ``Annotated.lazy``, loaded by a callable the first time it is read. The load
    runs once, under a lock, so analyst tools reading it from executor threads share one load.
    """

    __slots__ = ("_frame", "_load", "_lock", "cutoff_ms", "encfile_hash", "phases", "pull", "unmatched_phase")

    pull: Pull
    phases: list[PhaseSpan]
    cutoff_ms: int | None
    encfile_hash: str
    unmatched_phase: str | None
    _frame: pl.DataFrame | None
    _load: Callable[[], pl.DataFrame] | None
    _lock: threading.Lock | None

    def __init__(
        self,
        pull: Pull,
        frame: pl.DataFrame,
        phases: list[PhaseSpan],
        cutoff_ms: int | None,
        encfile_hash: str,
        unmatched_phase: str | None = None,
    ) -> None:
        self._init(pull, frame, None, phases, cutoff_ms, encfile_hash, unmatched_phase)

    @classmethod
    def lazy(
        cls,
        pull: Pull,
        load_frame: Callable[[], pl.DataFrame],
        phases: list[PhaseSpan],
        cutoff_ms: int | None,
        encfile_hash: str,
        unmatched_phase: str | None = None,
    ) -> Annotated:
        """An ``Annotated`` whose frame ``load_frame`` returns on first access."""
        a = cls.__new__(cls)
        a._init(pull, None, load_frame, phases, cutoff_ms, encfile_hash, unmatched_phase)
        return a

    def _init(
        self,
        pull: Pull,
        frame: pl.DataFrame | None,
        load: Callable[[], pl.DataFrame] | None,
        phases: list[PhaseSpan],
        cutoff_ms: int | None,
        encfile_hash: str,
        unmatched_phase: str | None,
    ) -> None:
        for name, value in (
            ("pull", pull),
            ("_frame", frame),
            ("_load", load),
            ("_lock", threading.Lock() if load is not None else None),
            ("phases", phases),
            ("cutoff_ms", cutoff_ms),
            ("encfile_hash", encfile_hash),
            ("unmatched_phase", unmatched_phase),
        ):
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Annotated is immutable; cannot set {name}")

    def __repr__(self) -> str:
        frame = "not loaded" if self._frame is None else f"{self._frame.height} rows"
        return f"Annotated(pull={self.pull.pull_key!r}, frame={frame}, encfile_hash={self.encfile_hash!r})"

    def replace(self, **changes: Any) -> Annotated:
        """A copy with ``changes`` applied (any constructor argument), as ``dataclasses.replace`` would make it."""
        fields: dict[str, Any] = {
            "pull": self.pull,
            "frame": self.frame,
            "phases": self.phases,
            "cutoff_ms": self.cutoff_ms,
            "encfile_hash": self.encfile_hash,
            "unmatched_phase": self.unmatched_phase,
        }
        return Annotated(**(fields | changes))

    @property
    def frame_loaded(self) -> bool:
        """Whether the frame is in memory (always for an eager ``Annotated``)."""
        return self._frame is not None

    @property
    def frame(self) -> pl.DataFrame:
        """The annotated events; a lazy ``Annotated`` loads them here once."""
        frame = self._frame
        if frame is not None:
            return frame
        assert self._lock is not None and self._load is not None
        with self._lock:
            if self._frame is None:
                object.__setattr__(self, "_frame", self._load())
                object.__setattr__(self, "_load", None)  # drop what the loader holds once it has run
            assert self._frame is not None
            return self._frame

    @property
    def hits(self) -> pl.DataFrame:
        """Damage events on friendly targets."""
        return self.frame.filter(is_hit())


def is_hit() -> pl.Expr:
    return (pl.col("type") == "damage") & pl.col("target_friendly")


def type_is(*types: str) -> pl.Expr:
    return pl.col("type").is_in(list(types))


# Cast rows the log writes under a Demon Hunter's name when nobody pressed anything: the souls their own death leaves
# behind, Shattered Souls (209693, 228537) and Soul Fragment (203795, 204255), logged up to 4.1 s after it.
_SOUL_CASTS = (203795, 204255, 209693, 228537)

# A cast this soon after a death went off as the player died. On 8,428 deaths in 480 stored pulls such casts come 1 to
# 33 ms after it, and the first real one (a Shaman's Reincarnation) after 652 ms.
DYING_MS = 200


def shows_alive(players: Collection[int]) -> pl.Expr:
    """
    Rows that show one of ``players`` alive again after a death: a cast of their own, or a resurrect landing on them.
    Count only those more than ``DYING_MS`` after it.
    """
    own = type_is("cast", "begincast") & pl.col("source_id").is_in(list(players))
    souls = pl.col("ability_id").is_in(_SOUL_CASTS).fill_null(False)
    return (own & ~souls) | (type_is("resurrect") & pl.col("target_id").is_in(list(players)))


def aggro_events(frame: pl.DataFrame) -> pl.DataFrame:
    """
    Threat rows that give an NPC a target or end it, in ``seq`` order: ``seq``, ``t_ms``, ``npc_id``,
    ``npc_instance``, ``player_id`` and ``kind``. ``melee`` is an NPC swing at a player, ``taunt`` a taunt
    debuff landing on the NPC, ``death`` the NPC dying (``player_id`` null).
    """
    threat = frame.lazy().filter(pl.col("data_type") == "Threat")  # lazy: the three filters run as one query
    cols = ("seq", "t_ms")
    swings = threat.filter(type_is("cast") & ~pl.col("source_friendly") & pl.col("target_friendly")).select(
        *cols,
        pl.col("source_id").alias("npc_id"),
        pl.col("source_instance").alias("npc_instance"),
        pl.col("target_id").alias("player_id"),
        pl.lit("melee").alias("kind"),
    )
    taunts = threat.filter(type_is("applydebuff") & pl.col("source_friendly") & ~pl.col("target_friendly")).select(
        *cols,
        pl.col("target_id").alias("npc_id"),
        pl.col("target_instance").alias("npc_instance"),
        pl.col("source_id").alias("player_id"),
        pl.lit("taunt").alias("kind"),
    )
    deaths = threat.filter(type_is("death") & ~pl.col("target_friendly")).select(
        *cols,
        pl.col("target_id").alias("npc_id"),
        pl.col("target_instance").alias("npc_instance"),
        pl.lit(None, dtype=pl.Int32).alias("player_id"),
        pl.lit("death").alias("kind"),
    )
    return pl.concat([swings, taunts, deaths]).sort("seq").collect()
