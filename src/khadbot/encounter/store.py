"""
encounter/store.py

Event store: the normalized event, position and facing schemas, and events, positions, enemy facings and players'
builds per pull, behind a protocol so the implementation (polars + parquet today, possibly DuckDB later) can change without touching
callers.

Keys, under ``events/`` in the blob store (``$KHADBOT_DATA_DIR/events`` in the local store)::

    <report>/pulls.json        # [{"pull": Pull, "events_hash": str, "positions_hash": str | None,
                               #   "builds_hash": str | None, "facing_hash": str | None,
                               #   "facing_version": int | None, "input_fingerprint": str | None,
                               #   "truncated": [dir_name]}]
    <report>/actors.parquet
    <report>/abilities.json    # {ability_id: name} from report masterData
    <report>/<fight>.parquet
    <report>/positions/<fight>.parquet
    <report>/facing/<fight>.parquet  # which way enemy units faced
    <report>/builds/<fight>.json   # [PlayerBuild], only when the pull's fetch had the CombatantInfo spec
    <report>/replay_auras/<kind>/<fight>.parquet   # REPLAY_AURA_SCHEMA, only when that stream was fetched

The replay's aura tables (``REPLAY_AURA_KINDS``: crowd control on enemies, movement buffs on players) stand beside the
pull: ``pulls.json`` does not name them, no hash covers them and ``write_pull`` leaves them alone, so they never change
what a review reads. ``replay_auras`` returns None when a stream was not fetched and an empty table when it was and
nothing happened.

A record written before positions were stored has no ``positions_hash`` and no position table; it reads
as an empty table until the pull is re-ingested. A pull fetched without ``CombatantInfo`` (or stored before builds
were) has a null or missing ``builds_hash`` and no builds object, and ``builds`` returns None for it, never an empty
list: "no build data" and "no player" stay apart. A record written before fingerprints has no
``input_fingerprint``; ``set_input_fingerprint`` adds one without rewriting the pull.

Facings are stored beside the position table, never in it: ``positions_hash`` is part of every review's cache key, and
``facing_hash`` is part of none. A record without a ``facing_hash`` (written before facings were kept) reads as an
empty table; ``set_facing`` adds the table without touching the pull's events, positions, builds or their hashes.

``pulls.json`` is rewritten by every ``write_pull``, and process jobs for different pulls of one report write in
parallel, so the read-modify-write runs under a per-report lock (``ReportLock``). The default is a lock within this
process; hosted mode passes a Postgres advisory lock, which holds across worker processes (``khadbot.db.locks``).
``set_input_fingerprint``, ``set_facing`` and ``set_builds`` take the same lock.

``stored_pull`` returns a pull with the hashes and truncation its record holds, from one read of ``pulls.json``, so a
lookup that needs all of them (the records key, the annotation cache check) reads the record once. ``stored_pulls``
returns every pull of a report from one read, for a check over several pulls of one report.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

import orjson
import polars as pl

from khadbot.encounter.models import Actor, PlayerBuild, Pull
from khadbot.storage import BlobStore, join_key, resolve_blobs

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

EVENT_SCHEMA: dict[str, pl.DataType] = {
    "seq": pl.UInt32(),
    "t_ms": pl.Int32(),
    "data_type": pl.Categorical(),
    "type": pl.Categorical(),
    "source_id": pl.Int32(),
    "target_id": pl.Int32(),
    "ability_id": pl.Int32(),
    "extra_ability_id": pl.Int32(),
    "amount": pl.Int64(),
    "absorbed": pl.Int64(),
    "overkill": pl.Int64(),
    "overheal": pl.Int64(),
    "unmitigated": pl.Int64(),
    "hit_type": pl.Int8(),
    "hp_pct": pl.Float32(),
    "stack": pl.Int16(),
    "source_friendly": pl.Boolean(),
    "target_friendly": pl.Boolean(),
    "source_instance": pl.Int32(),
    "target_instance": pl.Int32(),
}


def empty_events() -> pl.DataFrame:
    return pl.DataFrame(schema=EVENT_SCHEMA)


# One row per position sample: where a unit was at ``t_ms``, in WCL's map units (1/100 yard). ``instance``
# numbers NPCs that share an actor ID and is null for unique actors and players.
POSITION_SCHEMA: dict[str, pl.DataType] = {
    "t_ms": pl.Int32(),
    "actor_id": pl.Int32(),
    "instance": pl.Int32(),
    "x": pl.Int32(),
    "y": pl.Int32(),
    "map_id": pl.Int32(),
}

# The position table's row order, which positions_hash relies on.
POSITION_ORDER = ["actor_id", "instance", "t_ms", "x", "y", "map_id"]


def empty_positions() -> pl.DataFrame:
    return pl.DataFrame(schema=POSITION_SCHEMA)


def positions_hash(df: pl.DataFrame) -> str:
    """SHA-256 over the position rows (in ``POSITION_ORDER``) serialised with orjson, columns fixed by the schema."""
    h = hashlib.sha256()
    h.update(",".join(POSITION_SCHEMA).encode())
    if df.height:
        ordered = df.select(list(POSITION_SCHEMA)).sort(POSITION_ORDER)
        for offset in range(0, ordered.height, 10_000):
            h.update(orjson.dumps(ordered.slice(offset, 10_000).rows()))
    return h.hexdigest()


# One row per kept facing sample of an enemy unit: ``facing`` as WCL sends it (``analysis.positions.world_heading``
# converts it), null when the rows of that moment disagree. ``instance`` is 1 where WCL sent none, so a unit has one key.
FACING_SCHEMA: dict[str, pl.DataType] = {
    "t_ms": pl.Int32(),
    "actor_id": pl.Int32(),
    "instance": pl.Int32(),
    "facing": pl.Int32(),
}

# The facing table's row order, which facing_hash relies on: a unit's samples together, in time order.
FACING_ORDER = ["actor_id", "instance", "t_ms"]

# Bump whenever ``ingest.normalize.normalize_facing`` turns the same pages into a different table, so each pull's next
# process job rebuilds its facings. It is apart from ``NORMALIZE_VERSION`` so that a bump renormalizes no events.
FACING_VERSION = 1


def empty_facing() -> pl.DataFrame:
    return pl.DataFrame(schema=FACING_SCHEMA)


def facing_hash(df: pl.DataFrame) -> str:
    """SHA-256 over the facing rows (in ``FACING_ORDER``) serialised with orjson, columns fixed by the schema."""
    h = hashlib.sha256()
    h.update(",".join(FACING_SCHEMA).encode())
    h.update(orjson.dumps(df.select(list(FACING_SCHEMA)).sort(FACING_ORDER).rows()))
    return h.hexdigest()


# One row per apply, refresh or remove of an aura the replay draws and nothing else reads, outside the events frame.
REPLAY_AURA_SCHEMA: dict[str, pl.DataType] = {
    "t_ms": pl.Int32(),
    "type": pl.Utf8(),
    "ability_id": pl.Int32(),
    "source_id": pl.Int32(),
    "source_instance": pl.Int32(),
    "target_id": pl.Int32(),
    "target_instance": pl.Int32(),
}

# ``control``: crowd control on enemies. ``movement``: movement buffs on players and pets.
REPLAY_AURA_KINDS = ("control", "movement")


def _builds_bytes(builds: list[PlayerBuild]) -> bytes:
    """Builds as stored and hashed: sorted by actor ID, keys sorted."""
    ordered = sorted(builds, key=lambda b: b.actor_id)
    return orjson.dumps(
        [b.model_dump(mode="json") for b in ordered], option=orjson.OPT_SORT_KEYS | orjson.OPT_NON_STR_KEYS
    )


def builds_hash(builds: list[PlayerBuild]) -> str:
    """SHA-256 of the builds as stored (``_builds_bytes``)."""
    return hashlib.sha256(_builds_bytes(builds)).hexdigest()


# ``write_pull`` has ``positions_hash`` and ``builds_hash`` parameters that shadow the functions above.
_positions_hash = positions_hash
_builds_hash = builds_hash


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredPull:
    """One stored pull record: the ``Pull`` and the content hashes and truncated data types stored with it."""

    pull: Pull
    events_hash: str | None
    positions_hash: str | None
    truncated: tuple[str, ...] = ()
    builds_hash: str | None = None  # None: the pull's fetch had no CombatantInfo spec
    facing_hash: str | None = None  # None: the pull's facings were never worked out
    facing_version: int | None = None  # the FACING_VERSION they were worked out with


# Serializes the writers of one report's ``pulls.json``: called with the report code, held around the update.
ReportLock = Callable[[str], AbstractContextManager[None]]

_LOCAL_LOCKS: dict[str, threading.Lock] = {}
_LOCAL_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def local_report_lock(code: str) -> Iterator[None]:
    """A per-report lock within this process: enough for the CLI and for one worker's threads."""
    with _LOCAL_LOCKS_GUARD:
        lock = _LOCAL_LOCKS.setdefault(code, threading.Lock())
    with lock:
        yield


class EventStore(Protocol):
    def write_pull(
        self,
        pull: Pull,
        df: pl.DataFrame,
        events_hash: str,
        truncated: list[str] | None = None,
        positions: pl.DataFrame | None = None,
        *,
        input_fingerprint: str | None = None,
        positions_hash: str | None = None,
        builds: list[PlayerBuild] | None = None,
        builds_hash: str | None = None,
        facing: pl.DataFrame | None = None,
    ) -> None: ...

    def set_input_fingerprint(self, pull_key: str, fingerprint: str) -> None: ...

    def set_facing(self, pull_key: str, facing: pl.DataFrame) -> None: ...

    def set_builds(self, pull_key: str, builds: list[PlayerBuild]) -> None: ...

    def write_actors(self, code: str, actors: list[Actor]) -> None: ...

    def write_abilities(self, code: str, abilities: dict[int, str]) -> None: ...

    def reports(self) -> list[str]: ...

    def pulls(self, code: str) -> list[Pull]: ...

    def stored_pull(self, pull_key: str) -> StoredPull | None: ...

    def stored_pulls(self, code: str) -> dict[int, StoredPull]: ...

    def events_hash(self, pull_key: str) -> str | None: ...

    def positions_hash(self, pull_key: str) -> str | None: ...

    def builds_hash(self, pull_key: str) -> str | None: ...

    def facing_hash(self, pull_key: str) -> str | None: ...

    def input_fingerprint(self, pull_key: str) -> str | None: ...

    def truncated(self, pull_key: str) -> list[str]: ...

    def actors(self, code: str) -> list[Actor]: ...

    def abilities(self, code: str) -> dict[int, str]: ...

    def events(
        self,
        pull_key: str,
        *,
        types: list[str] | None = None,
        actor_id: int | None = None,
        ability_ids: list[int] | None = None,
        t_from: int | None = None,
        t_to: int | None = None,
    ) -> pl.DataFrame: ...

    def positions(self, pull_key: str) -> pl.DataFrame: ...

    def facing(self, pull_key: str) -> pl.DataFrame: ...

    def builds(self, pull_key: str) -> list[PlayerBuild] | None: ...

    def write_replay_auras(self, pull_key: str, kind: str, df: pl.DataFrame) -> None: ...

    def has_replay_auras(self, pull_key: str, kind: str) -> bool: ...

    def replay_auras(self, pull_key: str, kind: str) -> pl.DataFrame | None: ...


def split_pull_key(pull_key: str) -> tuple[str, int]:
    code, _, fight = pull_key.rpartition(":")
    return code, int(fight)


def _parquet_bytes(df: pl.DataFrame) -> bytes:
    """``df`` as parquet bytes, the same bytes ``df.write_parquet(path)`` writes to a file."""
    buf = io.BytesIO()
    df.write_parquet(buf)
    return buf.getvalue()


def _stored_pull(rec: dict) -> StoredPull:
    """A ``pulls.json`` record as a ``StoredPull``."""
    return StoredPull(
        pull=Pull.model_validate(rec["pull"]),
        events_hash=rec["events_hash"],
        positions_hash=rec.get("positions_hash"),
        truncated=tuple(rec["truncated"]),
        builds_hash=rec.get("builds_hash"),
        facing_hash=rec.get("facing_hash"),
        facing_version=rec.get("facing_version"),
    )


class ParquetEventStore:
    """
    EventStore over per-pull parquet objects in a ``BlobStore``, under the ``events/`` prefix by default.

    ``blobs`` may also be a directory laid out like the store itself (``<data_dir>/events``); see
    ``storage.resolve_blobs``.
    """

    def __init__(
        self,
        blobs: BlobStore | str | os.PathLike[str],
        prefix: str | None = None,
        *,
        report_lock: ReportLock | None = None,
    ) -> None:
        self.blobs, self.prefix = resolve_blobs(blobs, prefix, "events")
        self._report_lock = report_lock or local_report_lock

    # --- keys ----------------------------------------------------------------

    def _key(self, code: str, *parts: str) -> str:
        return join_key(self.prefix, code, *parts)

    def _pulls_key(self, code: str) -> str:
        return self._key(code, "pulls.json")

    def _events_key(self, pull_key: str) -> str:
        code, fight = split_pull_key(pull_key)
        return self._key(code, f"{fight}.parquet")

    def _positions_key(self, pull_key: str) -> str:
        code, fight = split_pull_key(pull_key)
        return self._key(code, "positions", f"{fight}.parquet")

    def _facing_key(self, pull_key: str) -> str:
        code, fight = split_pull_key(pull_key)
        return self._key(code, "facing", f"{fight}.parquet")

    def _builds_key(self, pull_key: str) -> str:
        code, fight = split_pull_key(pull_key)
        return self._key(code, "builds", f"{fight}.json")

    def _replay_auras_key(self, pull_key: str, kind: str) -> str:
        if kind not in REPLAY_AURA_KINDS:
            raise ValueError(f"unknown replay aura kind {kind!r}")
        code, fight = split_pull_key(pull_key)
        return self._key(code, "replay_auras", kind, f"{fight}.parquet")

    def _records(self, code: str) -> list[dict]:
        data = self.blobs.get(self._pulls_key(code))
        return orjson.loads(data) if data is not None else []

    # --- writes --------------------------------------------------------------

    def write_pull(
        self,
        pull: Pull,
        df: pl.DataFrame,
        events_hash: str,
        truncated: list[str] | None = None,
        positions: pl.DataFrame | None = None,
        *,
        input_fingerprint: str | None = None,
        positions_hash: str | None = None,
        builds: list[PlayerBuild] | None = None,
        builds_hash: str | None = None,
        facing: pl.DataFrame | None = None,
    ) -> None:
        """
        Store a pull's events and, when given, its position table, players' builds and facing table. Without
        ``positions`` the pull has no position table, without ``builds`` no builds and without ``facing`` no facings: a
        stale one is removed and the record's hash is null. An empty ``builds`` list is stored as such (fetched, naming no player).

        ``positions_hash`` and ``builds_hash`` are the hashes of ``positions`` and ``builds`` when the caller already
        has them; otherwise they are computed here. ``input_fingerprint`` is recorded with the pull (see
        ``ingest.fetch.input_fingerprint``).
        """
        self.blobs.put(self._events_key(pull.pull_key), _parquet_bytes(df))
        pos_key = self._positions_key(pull.pull_key)
        pos_hash: str | None = None
        if positions is not None:
            table = positions.select(list(POSITION_SCHEMA))
            self.blobs.put(pos_key, _parquet_bytes(table))
            pos_hash = positions_hash if positions_hash is not None else _positions_hash(table)
        else:
            self.blobs.delete(pos_key)
        b_key = self._builds_key(pull.pull_key)
        b_hash: str | None = None
        if builds is not None:
            self.blobs.put(b_key, _builds_bytes(builds))
            b_hash = builds_hash if builds_hash is not None else _builds_hash(builds)
        else:
            self.blobs.delete(b_key)
        facing_fields = self._put_facing(pull.pull_key, facing)
        record = {
            "pull": pull.model_dump(mode="json"),
            "events_hash": events_hash,
            "positions_hash": pos_hash,
            "builds_hash": b_hash,
            **facing_fields,
            "input_fingerprint": input_fingerprint,
            "truncated": truncated or [],
        }
        with self._report_lock(pull.report_code):
            records = [r for r in self._records(pull.report_code) if r["pull"]["fight_id"] != pull.fight_id]
            records.append(record)
            records.sort(key=lambda r: r["pull"]["fight_id"])
            self.blobs.put(self._pulls_key(pull.report_code), orjson.dumps(records))

    def set_input_fingerprint(self, pull_key: str, fingerprint: str) -> None:
        """Record ``fingerprint`` on a stored pull without touching its events or positions."""
        self._update_record(pull_key, {"input_fingerprint": fingerprint})

    def set_facing(self, pull_key: str, facing: pl.DataFrame) -> None:
        """Store a stored pull's facing table; nothing else of the pull changes. Raises ``KeyError`` if not stored."""
        if self._record(pull_key) is None:
            raise KeyError(f"pull {pull_key} is not stored")
        self._update_record(pull_key, self._put_facing(pull_key, facing))

    def set_builds(self, pull_key: str, builds: list[PlayerBuild]) -> None:
        """
        Store the builds of a pull stored without them; nothing else of the pull changes. Raises ``KeyError`` if the pull
        is not stored.
        """
        if self._record(pull_key) is None:
            raise KeyError(f"pull {pull_key} is not stored")
        self.blobs.put(self._builds_key(pull_key), _builds_bytes(builds))
        self._update_record(pull_key, {"builds_hash": _builds_hash(builds)})

    def _put_facing(self, pull_key: str, facing: pl.DataFrame | None) -> dict[str, str | int | None]:
        """Write (None: remove) the pull's facing table; returns its fields of the ``pulls.json`` record."""
        if facing is None:
            self.blobs.delete(self._facing_key(pull_key))
            return {"facing_hash": None, "facing_version": None}
        table = facing.select(list(FACING_SCHEMA))
        self.blobs.put(self._facing_key(pull_key), _parquet_bytes(table))
        return {"facing_hash": facing_hash(table), "facing_version": FACING_VERSION}

    def _update_record(self, pull_key: str, fields: Mapping[str, str | int | None]) -> None:
        """Set ``fields`` on the pull's ``pulls.json`` record, under the report's lock."""
        code, fight = split_pull_key(pull_key)
        with self._report_lock(code):
            records = self._records(code)
            for rec in records:
                if rec["pull"]["fight_id"] == fight:
                    rec.update(fields)
                    self.blobs.put(self._pulls_key(code), orjson.dumps(records))
                    return
        raise KeyError(f"pull {pull_key} is not stored")

    def write_replay_auras(self, pull_key: str, kind: str, df: pl.DataFrame) -> None:
        """Store one kind of the pull's replay auras; an empty table says the stream was fetched and held nothing."""
        self.blobs.put(self._replay_auras_key(pull_key, kind), _parquet_bytes(df.select(list(REPLAY_AURA_SCHEMA))))

    def write_actors(self, code: str, actors: list[Actor]) -> None:
        df = pl.DataFrame([a.model_dump() for a in actors], schema=_ACTOR_SCHEMA)
        self.blobs.put(self._key(code, "actors.parquet"), _parquet_bytes(df))

    def write_abilities(self, code: str, abilities: dict[int, str]) -> None:
        data = orjson.dumps(abilities, option=orjson.OPT_NON_STR_KEYS | orjson.OPT_SORT_KEYS)
        self.blobs.put(self._key(code, "abilities.json"), data)

    # --- reads ---------------------------------------------------------------

    def reports(self) -> list[str]:
        """Codes of the reports with at least one stored pull, sorted."""
        base = f"{self.prefix}/" if self.prefix else ""
        codes = {
            rest.removesuffix("/pulls.json")
            for key in self.blobs.list(base)
            if (rest := key[len(base) :]).endswith("/pulls.json") and rest.count("/") == 1
        }
        return sorted(code for code in codes if self._records(code))

    def pulls(self, code: str) -> list[Pull]:
        return [Pull.model_validate(r["pull"]) for r in self._records(code)]

    def _record(self, pull_key: str) -> dict | None:
        code, fight = split_pull_key(pull_key)
        return next((r for r in self._records(code) if r["pull"]["fight_id"] == fight), None)

    def stored_pull(self, pull_key: str) -> StoredPull | None:
        """The pull ``pull_key`` names with its stored hashes, from one read of ``pulls.json``; None if not stored."""
        rec = self._record(pull_key)
        return _stored_pull(rec) if rec is not None else None

    def stored_pulls(self, code: str) -> dict[int, StoredPull]:
        """Every stored pull of report ``code`` with its stored hashes, by fight ID, from one read of ``pulls.json``."""
        return {r["pull"]["fight_id"]: _stored_pull(r) for r in self._records(code)}

    def events_hash(self, pull_key: str) -> str | None:
        rec = self._record(pull_key)
        return rec["events_hash"] if rec else None

    def positions_hash(self, pull_key: str) -> str | None:
        rec = self._record(pull_key)
        return rec.get("positions_hash") if rec else None

    def builds_hash(self, pull_key: str) -> str | None:
        rec = self._record(pull_key)
        return rec.get("builds_hash") if rec else None

    def facing_hash(self, pull_key: str) -> str | None:
        rec = self._record(pull_key)
        return rec.get("facing_hash") if rec else None

    def input_fingerprint(self, pull_key: str) -> str | None:
        rec = self._record(pull_key)
        return rec.get("input_fingerprint") if rec else None

    def truncated(self, pull_key: str) -> list[str]:
        rec = self._record(pull_key)
        return list(rec["truncated"]) if rec else []

    def actors(self, code: str) -> list[Actor]:
        data = self.blobs.get(self._key(code, "actors.parquet"))
        if data is None:
            return []
        return [Actor(**row) for row in pl.read_parquet(io.BytesIO(data)).to_dicts()]

    def abilities(self, code: str) -> dict[int, str]:
        data = self.blobs.get(self._key(code, "abilities.json"))
        if data is None:
            return {}
        return {int(k): v for k, v in orjson.loads(data).items()}

    def events(
        self,
        pull_key: str,
        *,
        types: list[str] | None = None,
        actor_id: int | None = None,
        ability_ids: list[int] | None = None,
        t_from: int | None = None,
        t_to: int | None = None,
    ) -> pl.DataFrame:
        """Filtered events, ``t_from``/``t_to`` inclusive. ``actor_id`` matches source or target."""
        data = self.blobs.get(self._events_key(pull_key))
        if data is None:
            return empty_events()
        lf = pl.scan_parquet(io.BytesIO(data))
        if types is not None:
            lf = lf.filter(pl.col("type").cast(pl.Utf8).is_in(types))
        if actor_id is not None:
            lf = lf.filter((pl.col("source_id") == actor_id) | (pl.col("target_id") == actor_id))
        if ability_ids is not None:
            lf = lf.filter(pl.col("ability_id").is_in(ability_ids))
        if t_from is not None:
            lf = lf.filter(pl.col("t_ms") >= t_from)
        if t_to is not None:
            lf = lf.filter(pl.col("t_ms") <= t_to)
        return lf.collect()

    def positions(self, pull_key: str) -> pl.DataFrame:
        """The pull's position table; empty when it has none (no samples, or ingested before positions)."""
        if self.positions_hash(pull_key) is None:
            return empty_positions()
        data = self.blobs.get(self._positions_key(pull_key))
        if data is None:
            return empty_positions()
        return pl.read_parquet(io.BytesIO(data))

    def facing(self, pull_key: str) -> pl.DataFrame:
        """The pull's facing table; empty when it has none (``facing_hash`` tells no samples from never worked out)."""
        if self.facing_hash(pull_key) is None:
            return empty_facing()
        data = self.blobs.get(self._facing_key(pull_key))
        if data is None:
            return empty_facing()
        return pl.read_parquet(io.BytesIO(data))

    def builds(self, pull_key: str) -> list[PlayerBuild] | None:
        """
        The players' builds in the pull, sorted by actor ID. None when the pull's fetch had no ``CombatantInfo`` spec
        (or it was stored before builds were); an empty list when it had one that named no player.
        """
        if self.builds_hash(pull_key) is None:
            return None
        data = self.blobs.get(self._builds_key(pull_key))
        if data is None:
            return None
        return [PlayerBuild.model_validate(b) for b in orjson.loads(data)]

    def has_replay_auras(self, pull_key: str, kind: str) -> bool:
        return self.blobs.exists(self._replay_auras_key(pull_key, kind))

    def replay_auras(self, pull_key: str, kind: str) -> pl.DataFrame | None:
        """The pull's replay auras of one kind, in time order; None when that stream was not fetched."""
        data = self.blobs.get(self._replay_auras_key(pull_key, kind))
        return None if data is None else pl.read_parquet(io.BytesIO(data))


_ACTOR_SCHEMA = {
    "actor_id": pl.Int32(),
    "name": pl.Utf8(),
    "kind": pl.Utf8(),
    "wcl_type": pl.Utf8(),
    "sub_type": pl.Utf8(),
    "owner_id": pl.Int32(),
    "game_id": pl.Int32(),
}

__all__ = [
    "EVENT_SCHEMA",
    "FACING_SCHEMA",
    "FACING_VERSION",
    "POSITION_SCHEMA",
    "REPLAY_AURA_KINDS",
    "REPLAY_AURA_SCHEMA",
    "EventStore",
    "ParquetEventStore",
    "ReportLock",
    "StoredPull",
    "builds_hash",
    "empty_facing",
    "empty_positions",
    "facing_hash",
    "local_report_lock",
    "positions_hash",
    "split_pull_key",
]
