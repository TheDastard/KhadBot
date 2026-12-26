"""
encounter/analysis/cause_limits.py

Every number the wipe rule, the death verdicts, a pull's damage taken and its tank view judge by, those that shape a
pull's story, and those that decide which failures stand out, in one place. ``pull_facts``, ``pull_cause``,
``pull_story``, ``death_verdicts``, ``mechanic_list``, ``damage_taken`` and ``tank_hits`` take them as an argument and
hold none of their own, so a caller can ask what another limit would have said. Changing one changes no record.

Health and damage are in percent of a player's full health, shares are 0 to 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from pydantic import Field


@dataclass(frozen=True)
class CauseLimits:
    """The defaults were set on 281 stored wipes, 139 of them read by hand; docs/encounter/analysis-rules.md has the rule."""

    # -- Tanks, when no build says who they are -------------------------------------------------------
    tank_swing_share: float = 0.10  # least share of the bosses' melee swings taken in the pull

    # -- What killed each player ----------------------------------------------------------------------
    health_drop_pct: float = 5  # a hit that took this much shows how much health the player has
    health_samples: int = 3  # hits needed to use the player's own, not the raid's
    fatal_ms: int = 10_000  # the damage before a death that counts as killing the player
    last_ms: int = 3_000  # the damage that counts as killing a tank
    reading_age_ms: int = 2_000  # a death no hit explains: a health reading this long before it...
    # (the timeline also reads it as how old a reading may be and still be the health a personal was cast at)
    explaining_ms: int = 2_100  # ...less the hits since...
    unexplained_pct: float = 25  # ...still leaves more than this

    # -- Was it a loss --------------------------------------------------------------------------------
    short_ms: int = 30_000  # a pull shorter than this is a reset, unless it was lost
    lost_share: float = 0.5  # share of the raid dead at once at which the pull counts as lost
    tie_ms: int = 1_500  # deaths this soon after that point still belong to it
    called_share: float = 0.60  # share of the last deaths no hit explains: players jumped
    least_players: int = 3  # no claim rests on fewer

    # -- Off the platform -----------------------------------------------------------------------------
    fall_ms: int = 6_000  # a player's positions this long before their death may be from the fall
    floor_yd: float = 8  # the platform reaches this far from...
    floor_samples: int = 20  # ...where the living were seen at least this often
    off_share: float = 0.60  # share of the deaths off the platform for that to be the cause
    push_yd_s: float = 10  # the raid was pushed when it moved as one this fast; players run at 7
    push_span_ms: int = 2_000  # its speed is measured over this long
    push_players: int = 5  # from at least this many of the living
    push_before_ms: int = 6_000  # a push this long before the first of those deaths led to them

    # -- Which deaths lost it -------------------------------------------------------------------------
    gap_ms: int = 15_000  # deaths this close belong to one collapse
    collapse_share: float = 0.25  # least share of the raid in a collapse; else deaths added up one by one
    healthy_pct: float = 80  # the living raid's average health when it was fine

    # -- Which source did it --------------------------------------------------------------------------
    usual_span_ms: int = 10_000  # each source's usual damage is its median over stretches this long...
    usual_weight: float = 1.0  # ...and this much of it is left out of what killed a player
    back_ms: int = 15_000  # a failure this long before the raid was last fine can still have started it
    after_first_half_ms: int = 200  # and one this long after half the collapse had died
    enrage_late_ms: int = 1_000  # an enrage this long after the first death still led to it
    steady_failures: int = 8  # a failure charged to no one seen more often is steady damage
    failed_share: float = 0.20  # least share of the fatal damage to name a failed mechanic
    source_share: float = 0.30  # least share to name anything else
    failed_weight: float = 1.5  # how much more a failed mechanic scores
    lethal_pct: float = 80  # a failed hit this big needs no share: half the killing blows are enough
    hand_share: float = 0.20  # a source had a hand in a death from this share of what killed the player
    hand_in: float = 0.40  # and must have had one in this share of the deaths
    sure_score: float = 0.50  # score from which it is "Lost to", not "Probably lost to"

    # -- Tanks ----------------------------------------------------------------------------------------
    tank_gap_ms: int = 20_000  # how long before the collapse a tank's death can start it
    melee_share: float = 0.30  # share of the later deaths melee hits had a hand in
    melee_against_best: float = 0.8  # and melee's share of the damage against the best other source's

    # -- Two together, and healing falling behind -----------------------------------------------------
    pair_share: float = 0.45  # least share of the fatal damage the two did
    pair_hand_share: float = 0.40  # the two had a hand in a death from this share
    behind_ms: int = 15_000  # health was down this long before the first death


@dataclass(frozen=True)
class StoryLimits:
    """How much of a pull its story tells, and what on a kill is worth cleaning up."""

    steps: int = 5
    changes: int = 3
    off: int = 3  # fewer deaths off the platform than this aren't told
    names: int = 3  # players or sources named before the rest are counted
    checks: int = 2  # cooldowns asked about, when the log can't tell whether they were back
    window_before_ms: int = 25_000  # an uncovered damage window this long before the deaths belongs to the story
    health_fell_pct: float = 10  # a drop in the raid's average health worth telling

    # -- A kill's closest calls -----------------------------------------------------------------------
    close_pct: float = 40  # the living raid's average health below this
    close_deaths: int = 3  # or a run of this many deaths
    close_gap_ms: int = 10_000  # moments this close are one
    close_calls: int = 3

    # -- What to change -------------------------------------------------------------------------------
    raid_failures: int = 8  # a failure charged to no one that happened more often is steady damage
    own_failures: int = 4  # a player failing a mechanic at least this often...
    own_share: float = 0.40  # ...and on more than this share of its occurrences
    killed_failing: int = 2  # with no cause named: deaths to a mechanic charged to the players it killed


@dataclass(frozen=True)
class DeathLimits:
    """The numbers a death's verdict is judged by."""

    # The API serves these beside the verdicts, so their descriptions are part of the contract. The defaults were read
    # against 122 deaths by hand; docs/encounter/analysis-rules.md ("Death verdicts") has the rule.
    bar_ms: Annotated[
        int, Field(description="How far before a death the damage that killed the player is looked for")
    ] = 20_000
    own_ms: Annotated[
        int, Field(description="A failure charged to the player this long before can have killed them")
    ] = 20_000
    raid_ms: Annotated[int, Field(description="A failure of the raid's this long before can have killed them")] = 25_000
    late_ms: Annotated[int, Field(description="A failure logged this soon after the death still belongs to it")] = 100
    own_share: Annotated[
        float, Field(description="Least share of that damage for the player's own failure, 0 to 1")
    ] = 0.40
    raid_share: Annotated[
        float,
        Field(description="Least share for a failure of the raid's or a damage window short of cooldowns, 0 to 1"),
    ] = 0.40
    mass_ms: Annotated[int, Field(description="Charges for one mechanic this close together are one occurrence")] = (
        1_500
    )
    mass_players: Annotated[int, Field(description="An occurrence charged to this many players or more...")] = 5
    mass_share: Annotated[float, Field(description="...and to this share of the living is the raid's, 0 to 1")] = 0.50
    low_pct: Annotated[
        float, Field(description="Health below which the player could see they were in danger, percent")
    ] = 90
    time_ms: Annotated[int, Field(description="How long below it gives time to press something")] = 1_500
    press_ms: Annotated[int, Field(description="A cooldown must have been ready this long before the death")] = 1_500
    used_ms: Annotated[int, Field(description="A cooldown whose effect was up this long before the death was used")] = (
        10_000
    )
    together_ms: Annotated[int, Field(description="Hits this close to the death landed together")] = 100
    told_share: Annotated[
        float, Field(description="Shares below this are served but not told in a sentence, 0 to 1")
    ] = 0.10
    fold_ms: Annotated[
        int, Field(description="Deaths to one killer this close together are one row in a list of the pull's deaths")
    ] = 1_500


@dataclass(frozen=True)
class MechanicLimits:
    """
    When a charged failure stands out on its own. One that killed someone or was the raid's always does, by
    ``DeathLimits``. In no key: they only sort what is stored.
    """

    # Served beside the lists, so their descriptions are part of the contract; docs/encounter/mechanic-lists.md has the
    # rule. Looser than the story's clean-up limits, so what a kill's story names is always on the list.
    often_failures: Annotated[
        int, Field(description="A failure repeated by one player counts from this many occurrences they failed, or...")
    ] = 4
    own_failures: Annotated[int, Field(description="...from this many of them...")] = 2
    own_share: Annotated[
        float,
        Field(
            description="...when that is more than this share of those they could have failed, or of the times anyone "
            "failed it where the log can't say who could, 0 to 1"
        ),
    ] = 0.40
    job_failures: Annotated[
        int,
        Field(description="A mechanic whose failures fall on a different player each time counts from this many..."),
    ] = 2
    job_share: Annotated[
        float, Field(description="...when that is more than this share of its occurrences, 0 to 1")
    ] = 0.50


@dataclass(frozen=True)
class ThroughputLimits:
    """What a pull's damage taken is told by. The API serves these beside the answer, as it does ``DeathLimits``."""

    # The defaults were read against 463 stored pulls; docs/encounter/damage-taken.md has the rule.
    span_s: Annotated[int, Field(description="A big hit is the damage taken over this many seconds")] = 5
    big_share: Annotated[
        float, Field(description="Least share of the raid's full health for damage over `span_s` to be big, 0 to 1")
    ] = 0.80
    apart_s: Annotated[int, Field(description="Big hits are at least this many seconds apart, the biggest first")] = 10
    after_ms: Annotated[
        int, Field(description="A cooldown cast up to this long after a hit is told as coming after it")
    ] = 5_000
    before_ms: Annotated[
        int, Field(description="A cooldown whose effect ended up to this long before a hit is told as ending before it")
    ] = 5_000


@dataclass(frozen=True)
class TankLimits:
    """What a pull's tank view is told by. The API serves these beside the answer."""

    # Sits between the raid's stacks rules and the tanks' on stored pulls; docs/encounter/burns-and-tanks.md has it.
    holder_share: Annotated[
        float,
        Field(
            description="A stacks rule counts as the tanks' when at least this share of the players it was put on held a "
            "boss at that moment, 0 to 1"
        ),
    ] = 0.25
    moments: Annotated[
        int, Field(description="Hits past the stack limit told step by step before the rest are folded")
    ] = 3
    holders: Annotated[
        int, Field(description="Players who held a boss given a row of defensives before the rest fold")
    ] = 4


DEFAULT_LIMITS = CauseLimits()
DEFAULT_STORY_LIMITS = StoryLimits()
DEFAULT_DEATH_LIMITS = DeathLimits()
DEFAULT_MECHANIC_LIMITS = MechanicLimits()
DEFAULT_THROUGHPUT_LIMITS = ThroughputLimits()
DEFAULT_TANK_LIMITS = TankLimits()

__all__ = [
    "DEFAULT_DEATH_LIMITS",
    "DEFAULT_LIMITS",
    "DEFAULT_MECHANIC_LIMITS",
    "DEFAULT_STORY_LIMITS",
    "DEFAULT_TANK_LIMITS",
    "DEFAULT_THROUGHPUT_LIMITS",
    "CauseLimits",
    "DeathLimits",
    "MechanicLimits",
    "StoryLimits",
    "TankLimits",
    "ThroughputLimits",
]
