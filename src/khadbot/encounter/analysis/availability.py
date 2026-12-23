"""
encounter/analysis/availability.py

Cooldown availability: which defensive and offensive cooldowns a player had ready, and which they had spent shortly
before, at the moments that matter (a damage window's first hit, a death, a burn window). The rules are in
docs/encounter/analysis-rules.md ("Cooldown availability"); in short:

- **Knows**: the player cast the spell in the pull (``cast``); or their build has a node entry in the spell's
  ``talents`` and none in its ``replaced_by`` (``talent``); or the spell is baseline for their class and spec
  (``baseline``). Without the player's build only casts count.
- **Ready** at ``t``: knows it, alive at ``t``, and a charge left when the cooldown takes its longest (the fewest
  charges, the base recovery plus every lengthening modifier the build has or may have).
- **On cooldown** at ``t``: no charge left even when it takes its shortest (every shortening and charge-adding static
  modifier the build has or may have). ``exact`` when no proc or haste modifier the build has or may have touches
  the spell, else ``prompt``. Between the two, nothing is claimed.

Charges are counted by replaying the player's uses with one recharge running at a time, so a spell with one charge is
ready when its last use is at least the longest recovery before ``t`` and on cooldown when it is less than the
shortest. All cooldowns are ready at the pull's start, except one whose aura the player had up then (a CombatantInfo
aura they cast, or a Buffs remove with no apply), which counts as a use at 0.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

from khadbot.encounter.analysis.cooldowns import CastSpan, _Cast, _casts, cast_spans
from khadbot.encounter.annotate import Annotated, is_hit, type_is
from khadbot.encounter.config_files import (
    CooldownBuild,
    CooldownBuilds,
    CooldownEntry,
    CooldownModifier,
    CooldownRegistry,
)
from khadbot.encounter.models import (
    Actor,
    BurnWindowSpan,
    BurnWindowUse,
    Certainty,
    DeathRecord,
    KnownBy,
    PlayerBuild,
    PlayerReadyCooldown,
    ReadyCooldown,
    SpentCooldown,
    UsedCooldown,
    WindowCoverage,
)

# What shows a player who died is alive again: a cast of their own, or a resurrect landing on them (as blame does).
_ALIVE_AGAIN_SOURCE = ("cast", "begincast")
_ALIVE_AGAIN_TARGET = ("resurrect",)
# Modifier kinds valued exactly, and which value they change.
_COOLDOWN_KINDS = ("cooldown_flat_ms", "cooldown_pct")
_CHARGE_COOLDOWN_KINDS = ("charge_cooldown_flat_ms", "charge_cooldown_pct")

Applies = Literal["yes", "no", "maybe"]


# ---------------------------------------------------------------------------
# Recovery bounds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Recovery:
    """One player's bounds on one spell's cooldown: the slowest it can come back and the fastest."""

    longest_ms: int
    base_charges: int
    shortest_ms: int
    max_charges: int
    certainty: Certainty


def _class_key(name: str | None) -> str:
    """A class name as both WCL (``DeathKnight``) and SimC (``Death Knight``) write it."""
    return (name or "").replace(" ", "").lower()


def modifier_applies(m: CooldownModifier, build: PlayerBuild | None) -> Applies:
    """
    Whether the player has modifier ``m``: ``yes``, ``no``, or ``maybe`` when their build (or its spec) is unknown.
    The modifier's spell is of the player's class, so a ``baseline`` modifier turns only on the spec.
    """
    if build is None:
        return "maybe"
    if m.spec_ids:
        if build.spec_id is None:
            spec: Applies = "maybe"
        else:
            spec = "yes" if build.spec_id in m.spec_ids else "no"
    else:
        spec = "yes"
    if spec == "no":
        return "no"
    if m.source == "talent":
        has = m.node_entry in build.talents
    elif m.source == "set":
        has = build.sets.get(m.set_id or 0, 0) >= (m.pieces or 0)
    else:
        has = True
    return spec if has else "no"


def _recovery_ms(cooldown: float, charge_cooldown: float, charges: int) -> int:
    """Time to get one use back, as ``CooldownBuild.base_recovery_ms`` gives it for base values."""
    if charges > 1 and charge_cooldown:
        return max(0, math.floor(charge_cooldown))
    return max(0, math.floor(max(cooldown, charge_cooldown)))


def _apply(cb: CooldownBuild, mods: Sequence[CooldownModifier]) -> tuple[float, float, int]:
    """``cb``'s cooldown, charge cooldown and charges with ``mods`` applied: flat changes first, then percentages."""
    cd, ccd, charges = float(cb.cooldown_ms or 0), float(cb.charge_cooldown_ms or 0), cb.charges or 1
    cd_pct, ccd_pct = 1.0, 1.0
    for m in mods:
        value = m.value or 0.0
        if m.kind == "cooldown_flat_ms":
            cd += value
        elif m.kind == "charge_cooldown_flat_ms":
            ccd += value
        elif m.kind == "cooldown_pct":
            cd_pct *= 1 + value / 100
        elif m.kind == "charge_cooldown_pct":
            ccd_pct *= 1 + value / 100
        elif m.kind == "charges":
            charges += round(value)
    return max(cd * cd_pct, 0.0), max(ccd * ccd_pct, 0.0), max(charges, 1)


def _lengthens(m: CooldownModifier) -> bool:
    return not m.proc and m.kind in (*_COOLDOWN_KINDS, *_CHARGE_COOLDOWN_KINDS) and (m.value or 0) > 0


def _shortens(m: CooldownModifier) -> bool:
    if m.proc:
        return False
    if m.kind == "charges":
        return (m.value or 0) > 0
    return m.kind in (*_COOLDOWN_KINDS, *_CHARGE_COOLDOWN_KINDS) and (m.value or 0) < 0


def recovery(cb: CooldownBuild, build: PlayerBuild | None) -> Recovery | None:
    """
    The bounds on ``cb``'s recovery for a player with ``build`` (None: unknown build), or None when the spell has no
    recovery to judge (no base values, or none at all).

    The longest applies every lengthening static modifier the player has or may have, at base charges; the shortest
    every shortening or charge-adding one. ``prompt`` when a proc modifier the player has or may have touches the
    spell, or its cooldown scales (or may scale) with haste.
    """
    if cb.base_recovery_ms is None or cb.base_recovery_ms <= 0:
        return None
    applies = [(m, modifier_applies(m, build)) for m in cb.modifiers]
    held = [m for m, a in applies if a != "no"]
    base_charges = cb.charges or 1
    cd, ccd, _ = _apply(cb, [m for m in held if _lengthens(m)])
    longest = _recovery_ms(cd, ccd, base_charges)
    cd, ccd, charges = _apply(cb, [m for m in held if _shortens(m)])
    shortest = _recovery_ms(cd, ccd, charges)
    exact = cb.hasted is False and not any(m.proc for m in held)
    return Recovery(
        longest, base_charges, min(shortest, longest), max(charges, base_charges), "exact" if exact else "prompt"
    )


def charges_left(uses: Sequence[int], t: int, max_charges: int, recovery_ms: int) -> int:
    """
    Charges left just before ``t`` after ``uses`` (times before ``t``, sorted), with ``max_charges`` and one recharge
    of ``recovery_ms`` running at a time from the first spent charge. A use with no charge left in this count (the
    player's build recovers faster than assumed) leaves 0 and restarts the recharge at that use.
    """
    charges, recharge_from = max_charges, None
    for u in [*uses, t]:
        while recharge_from is not None and recharge_from + recovery_ms <= u:
            charges += 1
            recharge_from = recharge_from + recovery_ms if charges < max_charges else None
        if u == t:
            break
        if charges > 0:
            charges -= 1
            if recharge_from is None:
                recharge_from = u
        else:
            recharge_from = u
    return charges


# ---------------------------------------------------------------------------
# Lives: who was alive when
# ---------------------------------------------------------------------------


class Lives:
    """
    When each player of a pull was alive: from the pull's start, and again after a death once a cast of their own or a
    resurrect landing on them shows it.
    """

    def __init__(self, deaths: dict[int, list[int]], alive_again: dict[int, list[int]]) -> None:
        """
        Args:
            deaths: Each player's death times, sorted.
            alive_again: Each player's times of rows that show them alive (their casts, resurrects on them), sorted.
        """
        self._deaths, self._alive_again = deaths, alive_again

    @classmethod
    def of(cls, a: Annotated) -> Lives:
        """The lives of the pull's players, from its death, cast and resurrect rows."""
        f = a.frame
        players = list(a.pull.friendly_player_ids)
        deaths: dict[int, list[int]] = {}
        for t, target in (
            f.filter(type_is("death") & pl.col("target_id").is_in(players)).select("t_ms", "target_id").rows()
        ):
            deaths.setdefault(target, []).append(t)
        alive: dict[int, list[int]] = {}
        rows = f.filter(
            (type_is(*_ALIVE_AGAIN_SOURCE) & pl.col("source_id").is_in(players))
            | (type_is(*_ALIVE_AGAIN_TARGET) & pl.col("target_id").is_in(players))
        ).select("t_ms", pl.col("type").cast(pl.Utf8), "source_id", "target_id")
        for t, typ, source, target in rows.rows():
            alive.setdefault(target if typ in _ALIVE_AGAIN_TARGET else source, []).append(t)
        for v in (*deaths.values(), *alive.values()):
            v.sort()
        return cls(deaths, alive)

    def alive_at(self, player: int, t: int) -> bool:
        """Whether the player was alive just before ``t``: no death before it, or a cast or resurrect after the last."""
        deaths = self.deaths_of(player)
        i = bisect_left(deaths, t)
        if i == 0:
            return True
        died = deaths[i - 1]
        again = self._alive_again.get(player, [])
        j = bisect_right(again, died)
        return j < len(again) and again[j] < t

    def back_at(self, player: int, died: int) -> int | None:
        """When the player was next seen alive after a death at ``died``; None if they never were."""
        again = self._alive_again.get(player, [])
        i = bisect_right(again, died)
        return again[i] if i < len(again) else None

    def deaths_of(self, player: int) -> list[int]:
        return self._deaths.get(player, [])


# ---------------------------------------------------------------------------
# Players: what they know, when they were alive, when they used what
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Use:
    t_ms: int
    cast: _Cast | None  # None for an aura up at the pull's start
    end_ms: int  # when its effect ended (the cast's time when unknown)


class _Spell:
    def __init__(self, entry: CooldownEntry, cb: CooldownBuild) -> None:
        self.entry, self.cb = entry, cb


class Availability:
    """The players of one pull, the cooldowns they know and their uses; answers ready and on-cooldown questions."""

    def __init__(
        self,
        a: Annotated,
        actors: list[Actor],
        builds: list[PlayerBuild] | None,
        cooldown_builds: CooldownBuilds,
        defensive: CooldownRegistry,
        offensive: CooldownRegistry,
    ) -> None:
        self.a = a
        self.players = list(a.pull.friendly_player_ids)
        self.names = {x.actor_id: x.name for x in actors}
        self.classes = {x.actor_id: _class_key(x.sub_type) for x in actors}
        self.builds = {b.actor_id: b for b in builds} if builds is not None else {}
        registries = [defensive, offensive]
        self.spells: dict[int, _Spell] = {}
        for r in registries:
            for entry in r.cooldowns:
                if (cb := cooldown_builds.get(entry.spell_id)) is not None:
                    self.spells[entry.spell_id] = _Spell(entry, cb)
        casts = [c for c in _casts(a, registries, actors) if c.entry.spell_id in self.spells]
        spans: dict[str, CastSpan] = cast_spans(a, registries, actors)
        self.uses: dict[tuple[int, int], list[_Use]] = {}
        for c in casts:
            end = spans[c.ref].end_ms if c.ref in spans else None
            self.uses.setdefault((c.source_id, c.entry.spell_id), []).append(
                _Use(c.t_ms, c, c.t_ms if end is None else max(end, c.t_ms))
            )
        for (player, spell), end in self._auras_at_start(registries).items():
            self.uses.setdefault((player, spell), []).insert(0, _Use(0, None, end))
        for v in self.uses.values():
            v.sort(key=lambda u: u.t_ms)
        self._recoveries: dict[tuple[int, int], Recovery | None] = {}
        self.lives = Lives.of(a)

    # -- inputs ---------------------------------------------------------------

    def _auras_at_start(self, registries: Sequence[CooldownRegistry]) -> dict[tuple[int, int], int]:
        """
        (caster, spell) -> when the aura ended, for every registry aura a player had up at the pull's start from their
        own cast: a CombatantInfo aura they are the source of, or a Buffs remove with no apply before it.
        """
        aura_ids = {aura: spell for r in registries for aura, spell in r.aura_ids().items() if spell in self.spells}
        out: dict[tuple[int, int], int] = {}
        for b in self.builds.values():
            for aura in b.auras_at_start:
                if (spell := aura_ids.get(aura.spell_id)) is not None and aura.source_id in self.players:
                    out.setdefault((aura.source_id, spell), 0)
        if not aura_ids:
            return out
        rows = (
            self.a.frame.filter(type_is("applybuff", "removebuff") & pl.col("ability_id").is_in(list(aura_ids)))
            .sort("seq")
            .select("t_ms", pl.col("type").cast(pl.Utf8), "source_id", "target_id", "ability_id")
            .rows()
        )
        applied: set[tuple[int, int]] = set()
        for t, typ, source, target, aura in rows:
            if typ == "applybuff":
                applied.add((target, aura))
            elif (target, aura) not in applied and source in self.players:
                key = (source, aura_ids[aura])
                out[key] = max(out.get(key, 0), t)
        return out

    # -- questions --------------------------------------------------------------

    def alive_at(self, player: int, t: int) -> bool:
        """Whether the player was alive just before ``t`` (``Lives.alive_at``)."""
        return self.lives.alive_at(player, t)

    def alive_throughout(self, player: int, start: int, end: int) -> bool:
        """Alive just before ``start`` and no death in ``[start, end]``."""
        deaths = self.deaths_of(player)
        return self.alive_at(player, start) and bisect_left(deaths, start) == bisect_right(deaths, end)

    def deaths_of(self, player: int) -> list[int]:
        return self.lives.deaths_of(player)

    def known_by(self, player: int, spell_id: int) -> KnownBy | None:
        """How the player is known to have the spell, or None (rules in the module docstring)."""
        if self.uses.get((player, spell_id)):
            return "cast"
        build = self.builds.get(player)
        if build is None:
            return None
        cb = self.spells[spell_id].cb
        if any(n in build.talents for n in cb.replaced_by):
            return None
        if any(n in build.talents for n in cb.talents):
            return "talent"
        if cb.baseline_spec_ids is None or self.classes.get(player) != _class_key(cb.class_name):
            return None
        if not cb.baseline_spec_ids or build.spec_id in cb.baseline_spec_ids:
            return "baseline"
        return None

    def recovery(self, player: int, spell_id: int) -> Recovery | None:
        key = (player, spell_id)
        if key not in self._recoveries:
            self._recoveries[key] = recovery(self.spells[spell_id].cb, self.builds.get(player))
        return self._recoveries[key]

    def uses_before(self, player: int, spell_id: int, t: int) -> list[_Use]:
        return [u for u in self.uses.get((player, spell_id), []) if u.t_ms < t]

    def used_in(self, player: int, spell_id: int, start: int, end: int) -> list[_Use]:
        """Casts whose effect covers part of ``[start, end]``."""
        return [
            u
            for u in self.uses.get((player, spell_id), [])
            if u.cast is not None and u.t_ms <= end and u.end_ms >= start
        ]

    def ready(self, player: int, spell_id: int, t: int) -> KnownBy | None:
        """How the player knows the spell if it was ready just before ``t``, else None."""
        known = self.known_by(player, spell_id)
        rec = self.recovery(player, spell_id)
        if known is None or rec is None or not self.alive_at(player, t):
            return None
        times = [u.t_ms for u in self.uses_before(player, spell_id, t)]
        return known if charges_left(times, t, rec.base_charges, rec.longest_ms) >= 1 else None

    def spent(self, player: int, spell_id: int, t: int) -> tuple[_Use, Certainty] | None:
        """The cast that left the spell on cooldown just before ``t``, with the claim's certainty; None otherwise."""
        rec = self.recovery(player, spell_id)
        uses = self.uses_before(player, spell_id, t)
        if rec is None or not uses or uses[-1].cast is None or not self.alive_at(player, t):
            return None
        if charges_left([u.t_ms for u in uses], t, rec.max_charges, rec.shortest_ms) > 0:
            return None
        return uses[-1], rec.certainty

    def spell_ids(self, category: str, targets: Sequence[str]) -> list[int]:
        return [s for s, sp in self.spells.items() if sp.cb.category == category and sp.entry.target in targets]

    # -- record parts ------------------------------------------------------------

    def name(self, player: int) -> str:
        return self.names.get(player, f"actor-{player}")

    def ready_unused(self, spells: Sequence[int], start: int, end: int) -> list[tuple[int, PlayerReadyCooldown]]:
        """
        Every player's ``spells`` ready just before ``start`` and not used in ``[start, end]``, with the player's
        actor ID, by player (pull order) then spell.
        """
        out = []
        for p in self.players:
            for s in spells:
                if self.used_in(p, s, start, end):
                    continue
                if (known := self.ready(p, s, start)) is not None:
                    name = self.spells[s].entry.name
                    out.append(
                        (p, PlayerReadyCooldown(player=self.name(p), spell_id=s, spell_name=name, known_by=known))
                    )
        return out

    def spent_before(self, spells: Sequence[int], start: int, end: int) -> list[SpentCooldown]:
        """``spells`` on cooldown at ``start`` because of a cast whose effect ended before it, latest cast first."""
        out = []
        for p in self.players:
            for s in spells:
                if self.used_in(p, s, start, end) or (hit := self.spent(p, s, start)) is None:
                    continue
                use, certainty = hit
                assert use.cast is not None
                out.append(
                    SpentCooldown(
                        player=self.name(p),
                        spell_id=s,
                        spell_name=self.spells[s].entry.name,
                        cast_ref=use.cast.ref,
                        before_ms=start - use.t_ms,
                        certainty=certainty,
                    )
                )
        return sorted(out, key=lambda x: (x.before_ms, x.player, x.spell_id))


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


def window_availability(av: Availability, windows: list[WindowCoverage]) -> list[WindowCoverage]:
    """``windows`` with ``ready_unused`` and ``spent_before`` filled for raid and external defensives."""
    spells = av.spell_ids("defensive", ("raid", "external"))
    hits = (
        av.a.frame.filter(is_hit() & pl.col("window_id").is_not_null())
        .group_by("window_id", "window_occurrence")
        .agg(pl.col("t_ms").max().alias("last"))
    )
    last = {(w, n): t for w, n, t in hits.rows()}
    out = []
    for w in windows:
        end = max(last.get((w.window_id, w.occurrence), w.t_ms), w.t_ms)
        out.append(
            w.model_copy(
                update={
                    "ready_unused": [r for _, r in av.ready_unused(spells, w.t_ms, end)],
                    "spent_before": av.spent_before(spells, w.t_ms, end),
                }
            )
        )
    return out


def death_availability(av: Availability, deaths: list[DeathRecord]) -> list[DeathRecord]:
    """
    ``deaths`` with the personal defensives ready at the death and unused in its window: ``personals_ready``, and
    ``short_personals_ready`` for those with a short cooldown (``CooldownEntry.short``).
    """
    spells = av.spell_ids("defensive", ("personal",))
    out = []
    for d in deaths:
        earlier = [t for t in av.deaths_of(d.actor_id) if t < d.t_ms]
        start = max(d.t_ms - d.window_ms, earlier[-1] + 1) if earlier else d.t_ms - d.window_ms
        ready: list[ReadyCooldown] = []
        short: list[ReadyCooldown] = []
        for s in spells:
            if av.used_in(d.actor_id, s, start, d.t_ms):
                continue
            if (known := av.ready(d.actor_id, s, d.t_ms)) is not None:
                entry = av.spells[s].entry
                (short if entry.short else ready).append(
                    ReadyCooldown(spell_id=s, spell_name=entry.name, known_by=known)
                )
        out.append(d.model_copy(update={"personals_ready": ready, "short_personals_ready": short}))
    return out


def burn_availability(av: Availability, spans: list[BurnWindowSpan]) -> list[BurnWindowUse]:
    """
    One record per burn-window occurrence: offensives whose effect covered part of it, personal and external
    offensives held through it, and offensives spent before it. Raid offensives (Bloodlust and its kin) are never
    held: a raid-wide debuff the cooldown data doesn't show decides when they can be cast again.
    """
    every = av.spell_ids("offensive", ("personal", "external", "raid"))
    holdable = av.spell_ids("offensive", ("personal", "external"))
    out = []
    for b in spans:
        used = [
            UsedCooldown(
                player=av.name(p),
                spell_id=s,
                spell_name=av.spells[s].entry.name,
                cast_ref=u.cast.ref,
                t_ms=u.t_ms,
            )
            for p in av.players
            for s in every
            for u in av.used_in(p, s, b.start_ms, b.end_ms)
            if u.cast is not None
        ]
        held = [
            r
            for p, r in av.ready_unused(holdable, b.start_ms, b.end_ms)
            if av.alive_throughout(p, b.start_ms, b.end_ms)
        ]
        out.append(
            BurnWindowUse(
                **b.model_dump(),
                offensives_used=sorted(used, key=lambda x: (x.t_ms, x.cast_ref)),
                held=held,
                spent_before=av.spent_before(every, b.start_ms, b.end_ms),
            )
        )
    return out
