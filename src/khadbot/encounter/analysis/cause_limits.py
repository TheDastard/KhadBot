"""
encounter/analysis/cause_limits.py

Every number the wipe rule judges by, and those that shape a pull's story, in one place. ``pull_facts``, ``pull_cause``
and ``pull_story`` take them as an argument and hold none of their own, so a caller can ask what another limit would
have said. Changing one changes no record.

Health and damage are in percent of a player's full health, shares are 0 to 1.
"""

from __future__ import annotations

from dataclasses import dataclass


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


DEFAULT_LIMITS = CauseLimits()
DEFAULT_STORY_LIMITS = StoryLimits()

__all__ = ["DEFAULT_LIMITS", "DEFAULT_STORY_LIMITS", "CauseLimits", "StoryLimits"]
