"""
encounter/evidence.py

Evidence refs: parsing and resolving them, and reading the numbers out of a claim so they can be
checked against the records the refs point at (the verify rules in analyst/verify.py).

Ref kinds::

    ev:<report>:<fight>:death:<n>            n = 1-based, time order
    ev:<report>:<fight>:mech:<mechanic_id>
    ev:<report>:<fight>:cd:<spell_id>:<n>    n = 1-based per spell
    ev:<report>:<fight>:win:<window_id>:<n>  n = 1-based occurrence
    ev:<report>:<fight>:burn:<burn_id>:<n>   n = 1-based occurrence
    ev:<report>:<fight>:event:<seq>
    ev:<report>:<fight>:pull
    plan:<plan_id>:<assignment_index>        reserved for raid plans; not resolvable yet

``EncounterData`` is the read side the analyst works from. It builds the records for a pull (cached
in-process, keyed by pull and content hashes) and resolves refs against them. A ref resolves to the
same JSON-safe dict a query tool returned for it, so a claim is checked against what the model saw.

Each kind's resolved shape has a model, so the dashboard API can publish it: ``DeathRecord``,
``MechanicRecord`` (the stat, the mechanic's description, its cluster rows and its failures outside clusters), ``CooldownUse``, ``WindowCoverage``,
``BurnWindowUse``, ``EventRecord`` and ``PullRecord``. The resolver still builds plain dicts; ``RECORD_MODELS`` names each kind's model, and
a resolved dict dumps back unchanged through it (``extra="forbid"`` catches a field the model lacks).
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from khadbot.config import EncounterConfig
from khadbot.encounter.analysis.availability import Availability
from khadbot.encounter.analysis.mechanics import blame_reach_yd, mechanic_clusters, mechanic_failures
from khadbot.encounter.analysis.night import PullNight, night_key, pull_night
from khadbot.encounter.annotate import AnnotationCache
from khadbot.encounter.annotate.frame import ANNOTATION_VERSION
from khadbot.encounter.config_files import (
    CooldownBuilds,
    CooldownCategory,
    CooldownRegistry,
    EncounterFile,
    FriendlyDamageRegistry,
    cooldown_builds_hash,
    cooldowns_hash,
    encfile_hash,
    friendly_damage_hash,
    load_cooldown_builds,
    load_cooldowns,
    load_encounter_view,
    load_friendly_damage,
)
from khadbot.encounter.digest import RECORDS_VERSION, PullRecords, build_pull_records, records_inputs
from khadbot.encounter.models import (
    AggroSummary,
    BurnWindowUse,
    CooldownUse,
    DeathRecord,
    FriendlyDamage,
    MechanicCluster,
    MechanicFailure,
    MechanicStat,
    Pull,
    PullDigest,
    Ref,
    UnregisteredAbility,
    WindowCoverage,
    actor_label,
    make_ref,
)
from khadbot.encounter.records_store import RecordsStore
from khadbot.encounter.spec_roles import load_spec_roles
from khadbot.encounter.store import EventStore, StoredPull, split_pull_key

logger = logging.getLogger(__name__)

__all__ = [
    "ClaimNumber",
    "EncounterData",
    "EventRecord",
    "MechanicRecord",
    "ParsedRef",
    "PullRecord",
    "RECORD_MODELS",
    "UnresolvableRef",
    "claim_numbers",
    "event_row",
    "extract_numbers",
    "make_ref",
    "number_supported",
    "numeric_values",
    "parse_ref",
    "pull_summary",
    "resolve",
]


class UnresolvableRef(Exception):
    """A ref is malformed, or names a record that does not exist in the current data."""


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

RefKind = Literal["death", "mech", "cd", "win", "burn", "event", "pull", "plan"]

# Number of parts after ``ev:<report>:<fight>:<kind>``.
_SHAPES: dict[str, int] = {"death": 1, "mech": 1, "cd": 2, "win": 2, "burn": 2, "event": 1, "pull": 0}


@dataclass(frozen=True)
class ParsedRef:
    raw: str
    kind: RefKind
    pull_key: str | None  # None for plan refs
    key: str | None = None  # mechanic id, window id, burn window id, or plan id
    n: int | None = None  # death index, occurrence, event seq, or assignment index
    spell_id: int | None = None


def _int(text: str, ref: str, minimum: int) -> int:
    try:
        value = int(text)
    except ValueError:
        raise UnresolvableRef(f"malformed ref {ref}") from None
    if value < minimum:
        raise UnresolvableRef(f"malformed ref {ref}")
    return value


def parse_ref(ref: str) -> ParsedRef:
    """Split a ref into its parts. Raises ``UnresolvableRef`` if it does not have a known shape."""
    parts = ref.strip().split(":")
    if parts[0] == "plan":
        if len(parts) != 3 or not parts[1]:
            raise UnresolvableRef(f"malformed ref {ref}")
        return ParsedRef(ref, "plan", None, key=parts[1], n=_int(parts[2], ref, 0))
    if parts[0] != "ev" or len(parts) < 4 or not parts[1]:
        raise UnresolvableRef(f"malformed ref {ref}")
    report, fight, kind, rest = parts[1], parts[2], parts[3], parts[4:]
    if kind not in _SHAPES or len(rest) != _SHAPES[kind] or not all(rest):
        raise UnresolvableRef(f"malformed ref {ref}")
    pull_key = f"{report}:{_int(fight, ref, 0)}"
    if kind == "death":
        return ParsedRef(ref, "death", pull_key, n=_int(rest[0], ref, 1))
    if kind == "mech":
        return ParsedRef(ref, "mech", pull_key, key=rest[0])
    if kind == "cd":
        return ParsedRef(ref, "cd", pull_key, spell_id=_int(rest[0], ref, 0), n=_int(rest[1], ref, 1))
    if kind == "win":
        return ParsedRef(ref, "win", pull_key, key=rest[0], n=_int(rest[1], ref, 1))
    if kind == "burn":
        return ParsedRef(ref, "burn", pull_key, key=rest[0], n=_int(rest[1], ref, 1))
    if kind == "event":
        return ParsedRef(ref, "event", pull_key, n=_int(rest[0], ref, 0))
    return ParsedRef(ref, "pull", pull_key)


# ---------------------------------------------------------------------------
# Record views shared by resolve() and the query tools
# ---------------------------------------------------------------------------

# Event columns shown to the model, in display order. Actor IDs are replaced by names.
_EVENT_FIELDS = (
    "ability_id",
    "extra_ability_id",
    "amount",
    "absorbed",
    "overkill",
    "overheal",
    "hp_pct",
    "stack",
    "mechanic_id",
    "window_id",
    "phase_id",
)


def event_row(r: PullRecords, row: dict[str, Any]) -> dict[str, Any]:
    """One annotated event as the model sees it; null fields are dropped."""
    names = {a.actor_id: a.name for a in r.actors}
    out: dict[str, Any] = {
        "ref": make_ref(r.pull.pull_key, "event", row["seq"]),
        "seq": row["seq"],
        "t_ms": row["t_ms"],
        "type": row["type"],
    }
    if row["source_id"] is not None:
        out["source"] = actor_label(names, row["source_id"], row.get("source_instance"))
    if row["target_id"] is not None:
        out["target"] = actor_label(names, row["target_id"], row.get("target_instance"))
    if row["ability_id"] is not None and row["ability_id"] in r.abilities:
        out["ability"] = r.abilities[row["ability_id"]]
    for field in _EVENT_FIELDS:
        value = row.get(field)
        if value is None:
            continue
        out[field] = round(value, 1) if field == "hp_pct" else value
    if row.get("is_failure"):
        out["failure"] = True
        if (blamed := row.get("blamed_id")) is not None:
            out["blamed"] = names.get(blamed, f"actor-{blamed}")
    return out


def pull_summary(r: PullRecords) -> dict[str, Any]:
    """
    What a ``pull`` ref resolves to: outcome, length, progress, death counts, aggro, friendly damage (by class,
    self-inflicted per player, unclassified abilities) and unregistered damage, as the digest shows them.
    """
    d = r.digest
    return {
        "ref": make_ref(d.pull_key, "pull"),
        "pull_key": d.pull_key,
        "encounter_name": d.encounter_name,
        "outcome": d.outcome,
        "duration_ms": d.duration_ms,
        "boss_pct": d.boss_pct,
        "boss_hp_pct": d.boss_hp_pct,
        "phase_reached": d.phase_reached,
        "cutoff_ms": d.cutoff_ms,
        "deaths": len(r.deaths),
        "deaths_before_cutoff": sum(1 for x in r.deaths if not x.after_cutoff),
        "coverage": d.coverage,
        "anomalies": list(d.anomalies),
        "aggro": [g.model_dump(mode="json") for g in d.aggro],
        "friendly_damage": d.friendly_damage.model_dump(mode="json"),
        "unregistered": [u.model_dump(mode="json") for u in d.unregistered],
    }


def mechanic_detail(r: PullRecords, stat: MechanicStat) -> dict[str, Any]:
    """
    What a ``mech`` ref resolves to: the stat, the encounter file's description of the mechanic when it has one, and
    one row per cluster (with blame context where it has one), then one per failure outside clusters.
    """
    reach = blame_reach_yd(r.enc, stat.mechanic_id)
    clusters = mechanic_clusters(r.annotated, stat.mechanic_id, r.actors, reach_yd=reach)
    out = stat.model_dump(mode="json")
    mech = next((m for m in r.enc.mechanics if m.id == stat.mechanic_id), None) if r.enc is not None else None
    if mech is not None and mech.description is not None:
        out["description"] = mech.description
    failures = mechanic_failures(r.annotated, stat.mechanic_id, r.actors)
    return {
        **out,
        "cluster_rows": [c.model_dump(mode="json") for c in clusters],
        "failure_rows": [f.model_dump(mode="json") for f in failures],
    }


# ---------------------------------------------------------------------------
# Resolved record models
# ---------------------------------------------------------------------------


def _none(value: object) -> bool:
    return value is None


def _absent() -> Any:
    """An optional event field: left out of the dump when null, as ``event_row`` leaves it out."""
    return Field(None, exclude_if=_none)


class MechanicRecord(MechanicStat):
    """
    What a ``mech`` ref resolves to (``mechanic_detail``): the stat, the mechanic's description, one row per cluster
    and one per failure outside clusters.
    """

    model_config = ConfigDict(extra="forbid")

    # The encounter file's plain-text description: what the mechanic does and what a failure means. Absent when the
    # file gives none (mechanics without a failure rule may leave it out).
    description: str | None = _absent()
    cluster_rows: list[MechanicCluster]
    # The failures that are no hit (cast, aura, aura-removal and stack rules), so in no cluster, in log order.
    failure_rows: list[MechanicFailure]


class EventRecord(BaseModel):
    """
    What an ``event`` ref resolves to (``event_row``): one annotated event with actor names instead of IDs. Fields
    that are null on the event are absent.
    """

    model_config = ConfigDict(extra="forbid")

    ref: Ref
    seq: int
    t_ms: int
    type: str  # WCL event type (damage, heal, cast, death, applybuff, ...)
    source: str | None = _absent()  # actor name, with ``#<instance>`` when NPCs share an actor
    target: str | None = _absent()
    ability: str | None = _absent()  # the report's name for ``ability_id``
    ability_id: int | None = _absent()
    extra_ability_id: int | None = _absent()  # the interrupted or dispelled spell
    amount: int | None = _absent()
    absorbed: int | None = _absent()
    overkill: int | None = _absent()
    overheal: int | None = _absent()
    hp_pct: float | None = _absent()  # the target's health after the event, rounded to 0.1
    stack: int | None = _absent()
    mechanic_id: str | None = _absent()
    window_id: str | None = _absent()
    phase_id: str | None = _absent()
    failure: bool | None = _absent()  # true on a failure row
    blamed: str | None = _absent()  # the player the failure is charged to, when someone is


class PullRecord(BaseModel):
    """What a ``pull`` ref resolves to (``pull_summary``)."""

    model_config = ConfigDict(extra="forbid")

    ref: Ref
    pull_key: str
    encounter_name: str
    outcome: Literal["kill", "wipe"]
    duration_ms: int
    boss_pct: float | None  # fight progress, 0-100
    boss_hp_pct: float | None  # boss health, 0-100
    phase_reached: str | None
    cutoff_ms: int | None
    deaths: int
    deaths_before_cutoff: int
    coverage: Literal["full", "partial", "none"]
    anomalies: list[str]
    aggro: list[AggroSummary]
    friendly_damage: FriendlyDamage
    unregistered: list[UnregisteredAbility]


# The model each resolvable ref kind's record validates against. Plan refs don't resolve yet.
RECORD_MODELS: dict[str, type[BaseModel]] = {
    "death": DeathRecord,
    "mech": MechanicRecord,
    "cd": CooldownUse,
    "win": WindowCoverage,
    "burn": BurnWindowUse,
    "event": EventRecord,
    "pull": PullRecord,
}


# ---------------------------------------------------------------------------
# EncounterData
# ---------------------------------------------------------------------------


def dev_registries(enc_root: Path) -> Path | None:
    """The cooldown files' folder beside a development encounter root; None without one."""
    folder = enc_root.parent / "registries"
    return folder if folder.is_dir() else None


def dev_cooldowns(folder: Path) -> tuple[CooldownRegistry, CooldownRegistry, CooldownRegistry]:
    """The defensive, offensive and utility cooldown files of ``dev_registries``."""
    return (
        load_cooldowns("defensive", folder / "defensive_cooldowns.yaml"),
        load_cooldowns("offensive", folder / "offensive_cooldowns.yaml"),
        load_cooldowns("utility", folder / "utility_cooldowns.yaml"),
    )


class _Inputs(NamedTuple):
    enc: EncounterFile | None
    defensive: CooldownRegistry
    offensive: CooldownRegistry
    utility: CooldownRegistry
    friendly: FriendlyDamageRegistry
    cooldown_builds: CooldownBuilds
    fraction: float
    inputs: dict[str, str]


class EncounterData:
    """
    Read-only access to analysed pulls: records per pull, cached in-process, and ref resolution.

    The pull key plus ``digest.records_inputs`` (events_hash, positions_hash, builds_hash, encfile_hash, the three
    cooldown hashes, cooldown_builds_hash, friendly_damage_hash, ANNOTATION_VERSION, RECORDS_VERSION, the cutoff
    fraction, pull_hash) key the records, so re-ingesting a pull, refreshing its metadata or editing its encounter
    file or a registry rebuilds them on next use. Registries not passed in are re-checked on every lookup, like encounter files, and
    reparsed only when the file changed (path, modification time and size).

    ``dev_enc_root`` is a second encounter root, for development only (``wiring.dev_encounters``): an encounter it has a
    file for is read from there, every other from ``enc_root``. Those encounters' cooldowns are judged by the cooldown files
    in the ``registries`` folder beside it, when there is one, laid out as ``config/registries`` is beside
    ``config/encounters``; every other encounter's by ``config/`` alone. Registries passed in go before both.

    A lookup reads the in-process cache, then ``records_store`` (when given) under the same inputs, then builds
    the records and writes them there. A failed write is logged and does not fail the lookup.
    """

    def __init__(
        self,
        store: EventStore,
        *,
        enc_root: Path | None = None,
        dev_enc_root: Path | None = None,
        defensive: CooldownRegistry | None = None,
        offensive: CooldownRegistry | None = None,
        utility: CooldownRegistry | None = None,
        friendly: FriendlyDamageRegistry | None = None,
        cooldown_builds: CooldownBuilds | None = None,
        cache: AnnotationCache | None = None,
        records_store: RecordsStore | None = None,
        cutoff_fraction: float | None = None,
        max_cached: int = 32,
    ) -> None:
        self.store = store
        self.enc_root = enc_root
        self._dev_enc_root = dev_enc_root
        self._defensive = defensive
        self._offensive = offensive
        self._utility = utility
        self._friendly = friendly
        self._cooldown_builds = cooldown_builds
        self.cache = cache
        self.records_store = records_store
        self.cutoff_fraction = cutoff_fraction
        self._max_cached = max_cached
        self._records: OrderedDict[tuple[str, ...], PullRecords] = OrderedDict()

    def pull(self, pull_key: str) -> Pull | None:
        stored = self._stored(pull_key)
        return stored.pull if stored is not None else None

    def _stored(self, pull_key: str) -> StoredPull | None:
        try:
            return self.store.stored_pull(pull_key)
        except ValueError:  # not a pull key, or a code no storage key can hold (storage.InvalidKeyError)
            return None

    def encounter_root_for(self, encounter_id: int) -> Path | None:
        """The encounter root that holds ``encounter_id``'s file: ``dev_enc_root`` when it has one, else ``enc_root``."""
        if self._dev_enc_root is not None and any(self._dev_enc_root.glob(f"*/{encounter_id}-*.yaml")):
            return self._dev_enc_root
        return self.enc_root

    def _dev_registries(self, encounter_id: int | None) -> Path | None:
        """The folder of a development encounter's cooldown files; None for every other encounter, and without one."""
        root = self._dev_enc_root
        if root is None or encounter_id is None or self.encounter_root_for(encounter_id) != root:
            return None
        return dev_registries(root)

    def cooldown_registries(
        self, encounter_id: int | None = None
    ) -> tuple[CooldownRegistry, CooldownRegistry, CooldownRegistry]:
        """
        The defensive, offensive and utility cooldown files an encounter's records are built with: given ones, else a
        development encounter's own, else ``config/``, as for no encounter in particular.
        """
        folder = self._dev_registries(encounter_id)

        def load(category: CooldownCategory) -> CooldownRegistry:
            return load_cooldowns(category, folder / f"{category}_cooldowns.yaml" if folder else None)

        return (
            self._defensive or load("defensive"),
            self._offensive or load("offensive"),
            self._utility or load("utility"),
        )

    def cooldown_builds(self, encounter_id: int | None = None) -> CooldownBuilds:
        """The cooldown builds that go with ``cooldown_registries(encounter_id)``."""
        if self._cooldown_builds is not None:
            return self._cooldown_builds
        folder = self._dev_registries(encounter_id)
        if folder is None:
            return load_cooldown_builds()
        return load_cooldown_builds(folder / "cooldown_builds.yaml", self.cooldown_registries(encounter_id))

    def named_registries(self) -> tuple[CooldownRegistry, ...]:
        """Every cooldown file a stored pull may be judged by, for naming a spell ID."""
        folder = dev_registries(self._dev_enc_root) if self._dev_enc_root is not None else None
        return (*self.cooldown_registries(), *(dev_cooldowns(folder) if folder is not None else ()))

    def friendly_registry(self) -> FriendlyDamageRegistry:
        """The friendly-damage registry records are built with (the given one, else ``config/``)."""
        return self._friendly or load_friendly_damage()

    def availability(self, r: PullRecords) -> Availability:
        """Which cooldowns the pull's players had, from its stored builds and the registries its records are built with."""
        defensive, offensive, _ = self.cooldown_registries(r.pull.encounter_id)
        cooldown_builds = self.cooldown_builds(r.pull.encounter_id)
        builds = self.store.builds(r.pull.pull_key)
        return Availability(r.annotated, r.actors, builds, cooldown_builds, defensive, offensive)

    def _inputs(self, stored: StoredPull) -> _Inputs:
        """What the pull's records are built from now: its encounter file, the registries and ``records_inputs``."""
        pull = stored.pull
        defensive, offensive, utility = self.cooldown_registries(pull.encounter_id)
        friendly = self.friendly_registry()
        builds = self.cooldown_builds(pull.encounter_id)
        enc = load_encounter_view(pull.encounter_id, pull.difficulty, self.encounter_root_for(pull.encounter_id))
        fraction = EncounterConfig().cutoff_fraction if self.cutoff_fraction is None else self.cutoff_fraction
        inputs = records_inputs(stored, enc, defensive, offensive, utility, friendly, fraction, builds)
        return _Inputs(enc, defensive, offensive, utility, friendly, builds, fraction, inputs)

    # -- the night view -----------------------------------------------------------

    def night_key(self, encounter_id: int, difficulty: int | None) -> str:
        """
        What a ``PullNight`` of this encounter and difficulty is worked out with now: the encounter file, the
        registries, the cooldown builds, the specialization registry, the code versions and the cutoff. A pull's own
        stored events, positions and builds are in its records hash, not here. Reads config only, none of this object's
        per-pull caches, so unlike the other methods it needs no lock.
        """
        defensive, offensive, utility = self.cooldown_registries(encounter_id)
        enc = load_encounter_view(encounter_id, difficulty, self.encounter_root_for(encounter_id))
        fraction = EncounterConfig().cutoff_fraction if self.cutoff_fraction is None else self.cutoff_fraction
        return night_key(
            encfile_hash(enc),
            friendly_damage_hash(self.friendly_registry()),
            cooldowns_hash(defensive),
            cooldowns_hash(offensive),
            cooldowns_hash(utility),
            cooldown_builds_hash(self.cooldown_builds(encounter_id)),
            load_spec_roles().digest,
            str(ANNOTATION_VERSION),
            str(RECORDS_VERSION),
            repr(fraction),
        )

    def night(self, records: PullRecords) -> PullNight:
        """The night view's data for one pull, from its records and its stored builds and positions."""
        pull = records.pull
        defensive, _, _ = self.cooldown_registries(pull.encounter_id)
        return pull_night(
            records,
            self.night_key(pull.encounter_id, pull.difficulty),
            friendly=self.friendly_registry(),
            defensive=defensive,
            builds=self.store.builds(pull.pull_key) or (),
            roles=load_spec_roles(),
            positions=self.store.positions(pull.pull_key),
        )

    def records_stored(self, pull_key: str) -> bool:
        """
        Whether the records store holds the pull's records built from the current inputs, so a lookup reads them
        rather than building them. False with no records store, for a pull not in the event store, and for records
        built from older inputs (a ``RECORDS_VERSION`` bump, an edited encounter file or registry, a re-ingest).
        """
        return pull_key in self.records_stored_among([pull_key])

    def records_stored_among(self, pull_keys: Iterable[str]) -> set[str]:
        """
        The pull keys in ``pull_keys`` that ``records_stored`` holds true for, reading each report's ``pulls.json``
        once however many of its pulls are asked about.
        """
        if self.records_store is None:
            return set()
        by_code: dict[str, list[tuple[str, int]]] = {}
        for key in pull_keys:
            try:
                code, fight = split_pull_key(key)
            except ValueError:  # not a pull key
                continue
            by_code.setdefault(code, []).append((key, fight))
        ready: set[str] = set()
        for code, keys in by_code.items():
            try:
                stored_pulls = self.store.stored_pulls(code)
            except ValueError:  # a code no storage key can hold (storage.InvalidKeyError)
                continue
            for key, fight in keys:
                stored = stored_pulls.get(fight)
                if stored is not None and self.records_store.has(stored.pull, self._inputs(stored).inputs):
                    ready.add(key)
        return ready

    def records(self, pull_key: str) -> PullRecords:
        """Uncapped analysis records for an ingested pull. Raises ``KeyError`` if it is not ingested."""
        # The pull's record is read once and handed down, so a lookup reads ``pulls.json`` once.
        stored = self._stored(pull_key)
        if stored is None:
            raise KeyError(f"pull {pull_key} is not in the event store; ingest it first")
        pull = stored.pull
        pull_key = pull.pull_key
        enc, defensive, offensive, utility, friendly, builds, fraction, inputs = self._inputs(stored)
        key = (pull_key, *inputs.values())
        if (hit := self._records.get(key)) is not None:
            self._records.move_to_end(key)
            return hit
        records = None
        if self.records_store is not None:
            records = self.records_store.get(
                stored, inputs, store=self.store, enc=enc, cache=self.cache, cutoff_fraction=fraction
            )
        if records is None:
            started = time.perf_counter()
            records = build_pull_records(
                pull_key,
                self.store,
                self.encounter_root_for(pull.encounter_id),
                defensive,
                offensive=offensive,
                utility=utility,
                friendly=friendly,
                cooldown_builds=builds,
                cache=self.cache,
                cutoff_fraction=self.cutoff_fraction,
                stored=stored,
            )
            # Expected in a process job. In an API request it means the pull's stored records are missing or out of date.
            took = round((time.perf_counter() - started) * 1000)
            logger.info(
                "Built the records of %s in %d ms",
                pull_key,
                took,
                extra={"event": "records.build", "duration_ms": took},
            )
            if self.records_store is not None:
                self.records_store.put(records)
        self._records[key] = records
        while len(self._records) > self._max_cached:
            self._records.popitem(last=False)
        return records

    def digest(self, pull_key: str) -> PullDigest:
        return self.records(pull_key).digest

    def resolve(self, ref: Ref) -> dict[str, Any]:
        """The record a ref names, as JSON-safe data. Raises ``UnresolvableRef``."""
        p = parse_ref(ref)
        if p.kind == "plan" or p.pull_key is None:
            raise UnresolvableRef(f"plan refs cannot be resolved yet: {ref}")
        try:
            r = self.records(p.pull_key)
        except KeyError:
            raise UnresolvableRef(f"unknown pull in ref {ref}") from None

        if p.kind == "pull":
            return pull_summary(r)
        if p.kind == "death" and p.n is not None and p.n <= len(r.deaths):
            return r.deaths[p.n - 1].model_dump(mode="json")
        if p.kind == "mech":
            stat = next((m for m in r.mechanics if m.mechanic_id == p.key), None)
            if stat is not None:
                return mechanic_detail(r, stat)
        if p.kind == "cd" and p.n is not None:
            uses = [c for c in r.cooldowns if c.spell_id == p.spell_id]
            if p.n <= len(uses):
                return uses[p.n - 1].model_dump(mode="json")
        if p.kind == "win":
            win = next((w for w in r.windows if w.window_id == p.key and w.occurrence == p.n), None)
            if win is not None:
                return win.model_dump(mode="json")
        if p.kind == "burn":
            burn = next((b for b in r.burns if b.burn_id == p.key and b.occurrence == p.n), None)
            if burn is not None:
                return burn.model_dump(mode="json")
        if p.kind == "event":
            rows = r.annotated.frame.filter(pl.col("seq") == p.n)
            if rows.height:
                return event_row(r, rows.row(0, named=True))
        raise UnresolvableRef(f"no record for ref {ref}")


def resolve(ref: Ref, data: EncounterData | EventStore) -> dict[str, Any]:
    """Resolve ``ref`` against ``data``; a bare store uses the authored files under ``config/``."""
    if not isinstance(data, EncounterData):
        data = EncounterData(data)
    return data.resolve(ref)


# ---------------------------------------------------------------------------
# Numbers in claims
# ---------------------------------------------------------------------------

_REF_IN_TEXT = re.compile(r"\b(?:ev|plan):[^\s,;()\[\]]+")
_NUMBER = re.compile(
    r"(?<![\w.:-])"  # not part of a name (Healbot2, p2), a decimal, a clock or a hyphenated word
    r"(?:(?P<clock>\d{1,2}:\d{2}(?:\.\d+)?)|(?P<num>-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?))"
    r"(?:(?P<unit>%|ms|s|k|K|m|M)|\s(?P<word>ms|secs?|seconds?))?"
    r"(?![\w%])"
)

Unit = Literal["", "%", "ms", "s", "k", "m"]
_WORD_UNITS: dict[str, Unit] = {"ms": "ms", "sec": "s", "secs": "s", "second": "s", "seconds": "s"}
# Divisors applied to a record value before comparing it with a claim number in that unit. Seconds
# match a millisecond field (t_ms / 1000) or a value already in seconds.
_SCALES: dict[Unit, tuple[float, ...]] = {"": (1,), "%": (1,), "ms": (1,), "s": (1000, 1), "k": (1000,), "m": (1e6,)}


@dataclass(frozen=True)
class ClaimNumber:
    text: str
    value: float
    decimals: int
    unit: Unit


def _decimals(text: str) -> int:
    return len(text.rsplit(".", 1)[1]) if "." in text else 0


def claim_numbers(text: str) -> list[ClaimNumber]:
    """
    Numbers stated in a claim. Ref strings and digits inside names are ignored. ``1,234`` is 1234;
    ``12.4s``, ``12.4 seconds`` and ``2:14`` are seconds; ``45%`` is a percentage; ``1.2k``/``3.4m``
    are thousands/millions.
    """
    out = []
    for m in _NUMBER.finditer(_REF_IN_TEXT.sub(" ", text)):
        if m["clock"]:
            minutes, seconds = m["clock"].split(":")
            out.append(ClaimNumber(m[0], int(minutes) * 60 + float(seconds), _decimals(seconds), "s"))
            continue
        number = m["num"].replace(",", "")
        unit: Unit = _WORD_UNITS[m["word"]] if m["word"] else (m["unit"] or "").lower()  # type: ignore[assignment]
        out.append(ClaimNumber(m[0].strip(), float(number), _decimals(number), unit))
    return out


def extract_numbers(text: str) -> list[str]:
    """The number tokens in ``text`` as written (``1,234``, ``12.4s``, ``45%``)."""
    return [n.text for n in claim_numbers(text)]


def numeric_values(obj: Any) -> set[float]:
    """Every number in a resolved record: numeric fields, and digit runs inside its strings."""
    out: set[float] = set()
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, int | float):
        out.add(float(obj))
    elif isinstance(obj, str):
        out.update(float(x) for x in re.findall(r"\d+(?:\.\d+)?", obj))
    elif isinstance(obj, dict):
        for value in obj.values():
            out |= numeric_values(value)
    elif isinstance(obj, list | tuple):
        for value in obj:
            out |= numeric_values(value)
    return out


def number_supported(n: ClaimNumber, values: set[float]) -> bool:
    """True if some record value, in the claim's unit and rounded to its precision, equals the claim."""
    tolerance = 0.5 * 10**-n.decimals + 1e-9
    return any(abs(x / scale - n.value) <= tolerance for x in values for scale in _SCALES[n.unit])
