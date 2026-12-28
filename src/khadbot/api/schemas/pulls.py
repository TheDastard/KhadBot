"""
api/schemas/pulls.py

One pull's views: the timeline markers, event pages, evidence and cached findings.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, RootModel

from khadbot.api.schemas.common import Coverage, Outcome
from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS
from khadbot.encounter.config_files import CooldownTarget, UtilityRole
from khadbot.encounter.evidence import EventRecord, MechanicRecord, PullRecord
from khadbot.encounter.models import (
    BlameState,
    BurnWindowUse,
    CooldownUse,
    DeathRecord,
    LateCooldown,
    PlayerReadyCooldown,
    PullFindings,
    ReadyCooldown,
    SpentCooldown,
    Stakes,
    UnregisteredAbility,
    UsedCooldown,
    WindowCoverage,
)

# What the availability lists mean, shared by every marker that carries them.
_READY_UNUSED = (
    "Raid and external defensive cooldowns ready at the window's first hit (known to the player, off cooldown, the "
    "player alive) and not used on this occurrence"
)
_SPENT_BEFORE = (
    "Cooldowns still on cooldown at the moment that mattered because of a cast before it; before_ms is the moment "
    "minus the cast's time. certainty exact: the build's shortest cooldown says so; prompt: something in the build "
    "could have brought it back, a question for the reviewer, never a failure"
)


class Place(BaseModel):
    """
    Where a unit was, from one recorded position sample, in the game's world coordinates in yards. A place is never
    interpolated or guessed: a marker whose record has no usable sample has none.
    """

    x: float = Field(description="World X in yards (north): WCL's y / 100")
    y: float = Field(description="World Y in yards (west): WCL's x / -100")
    uimap_id: int = Field(description="The UiMap (floor) the sample was taken on, WCL's mapID")
    sample_age_ms: int = Field(
        description="How old the sample is at the marker's moment, in ms; 0 for a sample from the marker's own row"
    )


class FailedHit(BaseModel):
    """One hit of a cluster that is a failure, with where it landed and, for a position rule, what it was judged by."""

    event_ref: str = Field(description="The event ref of the hit's own log row")
    t_ms: int
    target: str = Field(description="The player hit")
    player: str | None = Field(
        description="The player charged with the failure (the nearest carrier for nearest_carrier blame); null when "
        "the rule charges no one"
    )
    place: Place | None = Field(
        description="Where the player hit was, from the hit's own row (sample_age_ms 0); null when the row carries no "
        "position"
    )
    distance_yd: float | None = Field(
        description="For a failure judged by position, the distance the rule measured, in yards (0.1) exactly as "
        "annotation recorded it: for a range rule from the hit player to the NPC or the nearest other aura carrier; "
        "for nearest_carrier blame from the occurrence's victim to the carrier charged. Null for other rules"
    )
    blamed_place: Place | None = Field(
        description="With distance_yd, where the rule placed the player charged: the sample it measured from, "
        "sample_age_ms as old at the hit. Null for other rules, or when the player charged is not the one the rule "
        "placed"
    )


class PhaseMarker(BaseModel):
    id: str
    name: str | None
    start_ms: int
    end_ms: int


class DeathMarker(BaseModel):
    t_ms: int
    name: str
    after_cutoff: bool
    ref: str
    personals_ready: list[ReadyCooldown] = Field(
        description="The player's personal defensives ready at the death (known, off cooldown) and not used in its "
        "window, except those with a cooldown under 60 s, which the death record lists"
    )
    place: Place | None = Field(
        default=None,
        description="Where the player was: their latest position sample at or before the death, at most 1,000 ms "
        "old (death rows carry none); null when there is no such sample",
    )


class MechanicMarker(BaseModel):
    """
    One cluster of a mechanic's hits. Its ``ref`` is the mechanic's ``mech`` ref; the cluster's row in that record
    (``cluster_rows``) carries ``event_ref``, the event row of its first hit.
    """

    mechanic_id: str
    name: str | None
    cluster: int
    t_ms: int
    end_ms: int
    hits: int
    failures: int
    failed_players: list[str] = Field(
        description="The players charged with the cluster's failures, sorted; empty when it has none or they are "
        "charged to no one"
    )
    ref: str
    blame_state: BlameState | None = Field(
        description="On per_cluster mechanics, where the player charged (failed_players) was at the cluster's first "
        "hit, or no_holder when the blame spec found no one; null elsewhere"
    )
    place: Place | None = Field(
        default=None,
        description="Where the cluster's first hit (its event_ref) landed: the player hit, from that row's own "
        "position; null when the row carries none",
    )
    failed_hits: list[FailedHit] = Field(
        default_factory=list, description="The cluster's hits that are failures, in log order"
    )


class FailureMarker(BaseModel):
    """A mechanic failure that is not a hit (cast, aura, aura-removal or stack failure), so belongs to no cluster."""

    t_ms: int
    mechanic_id: str
    player: str | None = Field(
        description="The player charged with the failure, as the mechanic's stats count it; null when the rule "
        "charges no one (a debuff stacking too high, an uninterrupted cast)"
    )
    target: str | None = Field(
        description="The friendly actor the failure row lands on, such as the carrier of a debuff that stacked too "
        "high, whoever is charged; null when it lands on no friendly actor"
    )
    ref: str = Field(description="The mechanic's mech ref")
    failure: int = Field(
        description="1-based, in log order among the mechanic's failures outside clusters: the number of its row in "
        "the mechanic's failure_rows"
    )
    event_ref: str = Field(description="The event ref of the failure's own log row")
    place: Place | None = Field(
        default=None,
        description="For a failure on a cast row (an enemy cast not interrupted or completed), where the caster was, "
        "from that row's own position; null for aura and stack rows, which carry none, or a row without one",
    )


class DispelMarker(BaseModel):
    """One dispel of an aura on a friendly actor."""

    event_ref: str = Field(
        description="The event ref of the dispel's own log row; it resolves like any event ref, so a dispel opens "
        "and is shared through it"
    )
    t_ms: int
    aura_id: int = Field(description="Spell ID of the dispelled aura")
    aura: str | None = Field(description="The dispelled aura's name; null when the report names no such ability")
    applied_ms: int | None = Field(
        description="ms from fight start of the aura's latest application on the player before the dispel; null "
        "when the log has none"
    )
    player: str = Field(description="Who the aura was dispelled from")
    dispeller: str | None = Field(description="Who dispelled it (a pet's owner); null when the log names no one")
    spell_id: int = Field(description="Spell ID of the dispel")
    spell: str | None = Field(description="The dispel's name; null when the report names no such ability")


class CooldownMarker(BaseModel):
    t_ms: int
    spell_id: int
    spell: str
    category: Literal["defensive", "offensive", "utility"]  # the cooldown file the spell is in
    caster: str
    ref: str
    target: CooldownTarget = Field(
        description="Who the cooldown file says its effect lands on: the caster (personal), one ally (external), "
        "an area or the raid (raid), or for utility cooldowns one enemy (enemy) or several (enemies)"
    )
    role: UtilityRole | None = Field(description="What a utility cooldown does (its file's role); null otherwise")
    end_ms: int | None = Field(
        description="ms from fight start when the cast's effect ended: its aura's removal (on the caster for a "
        "personal, the recipient for an external, the last one for a raid cooldown), else the cast plus the "
        "cooldown file's duration, else null"
    )
    recipient: str | None = Field(
        description="The player an external or a battle resurrection was cast on, from the cast's target; null for "
        "other cooldowns or a cast with no target"
    )
    reached: int | None = Field(
        default=None,
        description="For a raid-wide offensive (Bloodlust and its kin) whose buff reached fewer than half the pull's "
        "players, how many it reached (most of the raid was Sated: a second lust for a battle-rezzed player); null "
        "otherwise. A cast whose buff reached no one is not listed",
    )
    caster_role: Literal["tank", "healer", "damage"] | None = Field(
        default=None,
        description="The caster's role: their specialization's when the pull stored their build; otherwise healer when "
        "they cast a raid or external defensive in this pull that only healing specializations can have; otherwise "
        "null, not known",
    )
    health_pct: float | None = Field(
        default=None,
        description="For a personal defensive, the caster's health in percent as they cast it: their last reading "
        f"before the cast, no more than {DEFAULT_LIMITS.reading_age_ms} ms before it. Null when the log has none that "
        "near, and for every other cast",
    )
    met: str | None = Field(
        default=None,
        description="What a defensive or offensive cast was up for, in a few words, such as `up for Imbibe #3`: the "
        "damage windows whose first hit a personal or external was up for, after who an external was cast on, or the "
        "burn windows an offensive was active in, else `between burn windows`. A cast after the pull was decided says "
        "only that. Null when the log shows nothing to say, which is no mistake, for a utility cast, and for a raid "
        "defensive before the pull was decided, whose answer is the damage-taken route's",
    )


class WindowMarker(BaseModel):
    t_ms: int = Field(description="ms from fight start of the occurrence's first hit")
    end_ms: int = Field(description="ms from fight start of the occurrence's last hit; t_ms for a one-hit occurrence")
    window_id: str
    name: str | None
    occurrence: int
    covered: bool
    defensive_cooldowns_active: list[int] = Field(
        description="Spell IDs of the defensive raid cooldowns active at the window's first hit"
    )
    defensive_cooldowns_late: list[LateCooldown] = Field(
        description="Defensive raid cooldowns not active at the first hit whose aura started during the occurrence; "
        "late_ms is ms after the first hit"
    )
    ready_unused: list[PlayerReadyCooldown] = Field(description=_READY_UNUSED)
    spent_before: list[SpentCooldown] = Field(description=_SPENT_BEFORE)
    ref: str


class BurnMarker(BaseModel):
    """One occurrence of a burn window (a stretch to spend offensive cooldowns in) and the offensives around it."""

    burn_id: str
    name: str | None = Field(description="The encounter file's name for the burn window; null without one")
    occurrence: int = Field(description="1-based")
    start_ms: int = Field(description="ms from fight start of the occurrence's first marker event")
    end_ms: int = Field(description="ms from fight start of the occurrence's last marker event")
    stakes: Stakes = Field(
        description="What missing the window costs, from the encounter file. critical: the raid wipes, directly or "
        "through an enrage that leaves no room to miss it, so a held offensive is a missed use; optimal: using it "
        "eases or shortens the fight, so a held offensive is a question for the reviewer"
    )
    offensives_used: list[UsedCooldown] = Field(
        description="Offensive cooldown casts whose effect covered part of the occurrence, in cast order"
    )
    held: list[PlayerReadyCooldown] = Field(
        description="Personal and external offensives ready for the whole occurrence, their player alive throughout, "
        "not cast in it; a missed use when stakes is critical, a question when it is optimal"
    )
    spent_before: list[SpentCooldown] = Field(description=_SPENT_BEFORE)
    ref: str


class TankHoldMarker(BaseModel):
    """One stretch in which a player held a boss, from the Threat data: its melee swings and taunts."""

    npc_id: int
    npc_instance: int | None
    npc: str
    player_id: int
    player: str
    start_ms: int = Field(description="ms from fight start of the swing or taunt that began it")
    end_ms: int = Field(
        description="The next player's first swing or taunt, the player's death, their last one before a quiet gap, or "
        "the pull's end"
    )
    start: Literal["melee", "taunt"] = Field(description="What began it")
    swings: int = Field(description="The boss's melee swing attempts at them in it")
    ref: str = Field(description="The row that began it")


class TauntMarker(BaseModel):
    """A taunt that landed on a boss."""

    t_ms: int
    npc_id: int
    npc_instance: int | None
    npc: str
    player_id: int
    player: str
    ref: str


class PullDeathBrief(BaseModel):
    """One player death, without its hits and defensives (``GET .../deaths`` and the death's ref have those)."""

    ref: str
    name: str
    t_ms: int
    phase_id: str | None
    after_cutoff: bool
    mechanic_ids: list[str] = Field(description="Mechanics that hit the player in the window before the death")


class PullOverview(BaseModel):
    """What every page of a pull shows around its own content. No list is capped."""

    pull_key: str
    encounter_name: str
    outcome: Outcome
    duration_ms: int
    phase_reached: str | None = Field(
        description="The encounter file's ID of the last phase reached; WCL's name for it without a file"
    )
    boss_pct: float | None = Field(description="WCL's fightPercentage: how much of the whole fight was left")
    boss_hp_pct: float | None = Field(description="WCL's bossPercentage: the main boss's own health")
    cutoff_ms: int | None = Field(description="When the pull was decided, half the raid dead; null when it never was")
    deaths: list[PullDeathBrief] = Field(description="Every player death, in time order")
    windows: list[WindowCoverage] = Field(description="Every damage window's occurrences and what covered them")
    unregistered: list[UnregisteredAbility] = Field(
        description="Every ability that damaged players and that the encounter file does not name, by damage"
    )
    coverage: Coverage = Field(description="How much of the damage taken the encounter file names")
    anomalies: list[str] = Field(description="What is missing or unsure in the pull's data, as `kind` or `kind:detail`")


class PullTimeline(BaseModel):
    """Markers for one pull, built from its uncapped records."""

    pull_key: str
    duration_ms: int
    cutoff_ms: int | None
    ref: str
    phases: list[PhaseMarker]
    deaths: list[DeathMarker]
    mechanics: list[MechanicMarker]
    cooldowns: list[CooldownMarker]
    windows: list[WindowMarker]
    burns: list[BurnMarker] = Field(description="Burn-window occurrences in time order; empty without burn windows")
    failures: list[FailureMarker] = Field(
        description="Mechanic failures that are not hits, in time order; hit failures are on their cluster"
    )
    dispels: list[DispelMarker] = Field(description="Dispels of auras on friendly actors, in time order")
    tank_holds: list[TankHoldMarker] = Field(
        description="Who held each boss that swung at a player, in time order per boss; empty without Threat data. Their "
        "swings add up to its total for each player"
    )
    taunts: list[TauntMarker] = Field(description="Taunts that landed on those bosses, in time order")
    damage_taken_per_s: list[int] = Field(
        description="Damage players took in each whole second of the pull (index i covers ms [i*1000, (i+1)*1000)), "
        "amount plus absorbed, without the friendly damage the friendly-damage registry lists"
    )
    healing_per_s: list[int] = Field(
        description="Healing players received in each whole second of the pull, heals plus absorbs (shields "
        "soaking damage), overheal left out; same length as damage_taken_per_s"
    )


class EventsPage(BaseModel):
    """Event rows exactly as their ``event`` refs resolve, capped (see ``truncated`` and ``total``)."""

    rows: list[dict[str, Any]]
    refs: list[str]
    truncated: bool
    total: int
    note: str | None = None


class DeathEvidence(BaseModel):
    """A ``death`` ref: one player death with its window, top hits, killer and defensives."""

    kind: Literal["death"]
    ref: str
    record: DeathRecord


class MechanicEvidence(BaseModel):
    """A ``mech`` ref: the mechanic's stat and one row per cluster of its hits."""

    kind: Literal["mech"]
    ref: str
    record: MechanicRecord


class CooldownEvidence(BaseModel):
    """A ``cd`` ref: one cast of a cooldown-file spell."""

    kind: Literal["cd"]
    ref: str
    record: CooldownUse


class WindowEvidence(BaseModel):
    """A ``win`` ref: one occurrence of a damage window and the defensive raid cooldowns that covered it."""

    kind: Literal["win"]
    ref: str
    record: WindowCoverage


class BurnEvidence(BaseModel):
    """A ``burn`` ref: one occurrence of a burn window and the offensive cooldowns used, held and spent before it."""

    kind: Literal["burn"]
    ref: str
    record: BurnWindowUse


class EventEvidence(BaseModel):
    """An ``event`` ref: one annotated event."""

    kind: Literal["event"]
    ref: str
    record: EventRecord


class PullEvidence(BaseModel):
    """A ``pull`` ref: the pull summary."""

    kind: Literal["pull"]
    ref: str
    record: PullRecord


class Evidence(
    RootModel[
        Annotated[
            DeathEvidence
            | MechanicEvidence
            | CooldownEvidence
            | WindowEvidence
            | BurnEvidence
            | EventEvidence
            | PullEvidence,
            Field(discriminator="kind"),
        ]
    ]
):
    """
    The record a ref names, exactly as the analyst's verify step resolves it, typed by ``kind``. Plan refs have no
    member: the route answers them 501 ``plan_refs_unavailable`` until raid plans exist.
    """


class CachedFindings(PullFindings):
    """Cached findings for a pull; ``stale`` when the pull's events or encounter file changed since."""

    stale: bool


class FindingsList(BaseModel):
    findings: list[CachedFindings]  # newest first
    truncated: bool
    total: int
