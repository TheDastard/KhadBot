"""
encounter/analysis/night.py

What a night view keeps of one pull: what ended it in a word or two, its mechanic occurrences and its players. Hosted
mode stores it beside the pull's read-model rows (``db/read_models.py``).

It is worked out from more than the pull's records hold as hashes: the wipe rule and its limits live in code. So each
``PullNight`` carries a ``key`` over everything that decides it (``night_key``); a stored one whose key differs from
the current one is stale. Bump ``NIGHT_VERSION`` when the wipe rule, its wording of ``short`` or the occurrence rules
change.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

import polars as pl

from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS, DEFAULT_STORY_LIMITS
from khadbot.encounter.analysis.occurrences import MechanicOccurrence, mechanic_occurrences
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import Gathered, PullFacts, pull_facts
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.analysis.story_text import PullStory
from khadbot.encounter.spec_roles import SpecRoles

if TYPE_CHECKING:
    from khadbot.encounter.config_files import CooldownRegistry, FriendlyDamageRegistry
    from khadbot.encounter.digest import PullRecords
    from khadbot.encounter.models import PlayerBuild

NIGHT_VERSION = 1


# ---------------------------------------------------------------------------
# The stored answer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ShortCause:
    """What the pull's story says ended it, as much of it as a list shows."""

    short: str  # ``PullStory.short``
    basis: str  # ``PullStory.basis``
    sure: bool
    cause: str | None  # ``PullStory.cause``
    sources: tuple[tuple[str, str], ...]  # (kind, id) of each of ``PullStory.sources``


@dataclass(frozen=True)
class NightPlayer:
    actor_id: int
    name: str
    class_name: str | None
    role: str | None  # the build's specialization's, else tank by the boss's swings, else unknown


@dataclass(frozen=True)
class PullNight:
    key: str
    cause: ShortCause
    players: tuple[NightPlayer, ...]
    occurrences: tuple[MechanicOccurrence, ...]


# ---------------------------------------------------------------------------
# Working it out
# ---------------------------------------------------------------------------


def facts_and_cause(
    r: PullRecords,
    *,
    friendly: FriendlyDamageRegistry,
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    positions: pl.DataFrame | None = None,
    gathered: Gathered | None = None,
) -> tuple[PullFacts, PullCause]:
    """
    The pull's facts and what ended it. Every view of a pull's cause starts here: its story, the stored short cause and
    how its deaths are grouped.
    """
    facts = pull_facts(r, friendly, builds=builds, roles=roles, positions=positions, gathered=gathered)
    # A kill has no cause to look for.
    return facts, PullCause() if r.pull.kill else pull_cause(facts)


def told(
    r: PullRecords,
    *,
    friendly: FriendlyDamageRegistry,
    defensive: CooldownRegistry,
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    positions: pl.DataFrame | None = None,
) -> tuple[PullFacts, PullStory]:
    """
    The pull's facts and its story. The story route and the stored short cause both come from here, so a list and the
    page it links to can't name different causes.
    """
    facts, cause = facts_and_cause(r, friendly=friendly, builds=builds, roles=roles, positions=positions)
    return facts, pull_story(r, facts, cause, defensive)


def pull_players(
    r: PullRecords, tanks: Collection[int], builds: Sequence[PlayerBuild] = (), roles: SpecRoles | None = None
) -> tuple[NightPlayer, ...]:
    """
    Who was in the pull, by actor ID, each with the role that is known: their build's specialization's, else ``tank``
    for one of ``tanks`` (``PullFacts.tanks``), else none. Nobody is called a healer or a damage dealer by guesswork.
    """
    spec_of = {b.actor_id: b.spec_id for b in builds}
    actors = {a.actor_id: a for a in r.actors}
    players = []
    for actor_id in sorted(r.pull.friendly_player_ids):
        actor = actors.get(actor_id)
        if actor is None or actor.kind != "player":
            continue
        role = roles.role(spec_of.get(actor_id)) if roles is not None else None
        if role is None and actor_id in tanks:
            role = "tank"
        players.append(NightPlayer(actor_id, actor.name, actor.sub_type, role))
    return tuple(players)


def pull_night(
    r: PullRecords,
    key: str,
    *,
    friendly: FriendlyDamageRegistry,
    defensive: CooldownRegistry,
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    positions: pl.DataFrame | None = None,
) -> PullNight:
    """One pull's ``PullNight`` under ``key``. Reads the annotated frame."""
    facts, story = told(r, friendly=friendly, defensive=defensive, builds=builds, roles=roles, positions=positions)
    players = pull_players(r, facts.tanks, builds, roles)
    cause = ShortCause(story.short, story.basis, story.sure, story.cause, tuple((s.kind, s.id) for s in story.sources))
    return PullNight(key, cause, players, tuple(mechanic_occurrences(r)))


# ---------------------------------------------------------------------------
# Staleness
# ---------------------------------------------------------------------------


def night_key(*inputs: str) -> str:
    """
    A hash over ``NIGHT_VERSION``, the wipe rule's limits and ``inputs``: the hashes and versions of whatever else
    decides a pull's ``PullNight`` (``EncounterData.night_key``).
    """
    parts = [str(NIGHT_VERSION), repr(asdict(DEFAULT_LIMITS)), repr(asdict(DEFAULT_STORY_LIMITS)), *inputs]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]
