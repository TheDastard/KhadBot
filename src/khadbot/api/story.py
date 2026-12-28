"""
api/story.py

The builders behind ``GET /v1/reports/{code}/pulls/{fight}/story``, ``.../deaths`` and ``.../mechanics``: gather a pull's
facts, ask the wipe rule what ended it, and word that (``encounter.analysis.pull_story``), a verdict for each death
(``encounter.analysis.death_text``) or which failures stand out (``encounter.analysis.mechanic_text``). Computed for each request from the pull's records, annotated events, positions and
builds; nothing is stored, and no digest, hash or review depends on them.

There is no ETag: the encounter file's ``fix`` lines and the rules' limits are in no hash, so one could hide an edit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from khadbot.api.caster_roles import caster_roles
from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.death_text import PullDeaths, pull_deaths
from khadbot.encounter.analysis.death_verdicts import DeathFacts, Groups, death_facts, grouped, judge
from khadbot.encounter.analysis.mechanic_list import mechanic_list
from khadbot.encounter.analysis.mechanic_text import (
    PullMechanics,
    PullPlayer,
    abilities_taken,
    pull_mechanics,
    without_file,
)
from khadbot.encounter.analysis.night import facts_and_cause, pull_players, told
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.analysis.pull_cause import PullCause
from khadbot.encounter.analysis.pull_facts import PullFacts, gather, tanks_of
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.analysis.story_text import PullStory
from khadbot.encounter.config_files import CooldownRegistry, CooldownSpecs
from khadbot.encounter.digest import PullRecords
from khadbot.encounter.models import PlayerBuild
from khadbot.encounter.spec_roles import SpecRoles


def build_story(ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None) -> PullStory:
    """The pull's story. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        store = ctx.data.store
        defensive, _, _ = ctx.data.cooldown_registries(r.pull.encounter_id)
        _, story = told(
            r,
            friendly=ctx.data.friendly_registry(),
            defensive=defensive,
            builds=store.builds(r.pull.pull_key) or (),
            roles=roles,
            positions=store.positions(r.pull.pull_key),
        )
        return story


@dataclass(frozen=True)
class _Judged:
    """A pull's facts with what its deaths' verdicts are judged from."""

    facts: PullFacts
    cause: PullCause
    deaths: Sequence[DeathFacts]
    groups: Groups


def _judged(ctx: ApiContext, r: PullRecords, builds: Sequence[PlayerBuild], roles: SpecRoles | None) -> _Judged:
    friendly = ctx.data.friendly_registry()
    gathered = gather(r, friendly)
    facts, cause = facts_and_cause(
        r,
        friendly=friendly,
        builds=builds,
        roles=roles,
        positions=ctx.data.store.positions(r.pull.pull_key),
        gathered=gathered,
    )
    found = death_facts(r, facts, gathered, ctx.data.availability(r)) if facts.deaths else ()
    return _Judged(facts, cause, found, grouped(facts, cause, kill=bool(r.pull.kill)))


def build_deaths(ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None) -> PullDeaths:
    """A verdict for each of the pull's deaths. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        builds = ctx.data.store.builds(r.pull.pull_key) or ()
        j = _judged(ctx, r, builds, roles)
        return pull_deaths(r, j.facts, j.deaths, j.groups, with_builds={b.actor_id for b in builds})


def _players(
    r: PullRecords,
    builds: Sequence[PlayerBuild],
    defensive: CooldownRegistry,
    roles: SpecRoles | None,
    specs: CooldownSpecs | None,
) -> list[PullPlayer]:
    """Who was in the pull (``pull_players``); a role it doesn't know comes from a cooldown they cast, if one shows it."""
    tanks = tanks_of(r.annotated, r.actors, builds, roles)
    players = [PullPlayer.model_validate(p, from_attributes=True) for p in pull_players(r, tanks, builds, roles)]
    if all(p.role is not None for p in players):
        return players
    spans = cast_spans(r.annotated, [defensive], r.actors)
    shown = caster_roles(
        [(c.spell_id, spans[c.ref].caster_id) for c in r.cooldowns if c.ref in spans], (), roles, specs
    )
    return [p if p.role is not None else p.model_copy(update={"role": shown.get(p.actor_id)}) for p in players]


def build_mechanics(
    ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None, specs: CooldownSpecs | None = None
) -> PullMechanics:
    """The pull's mechanics and which failures stand out. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        builds = ctx.data.store.builds(r.pull.pull_key) or ()
        defensive, _, _ = ctx.data.cooldown_registries(r.pull.encounter_id)
        players = _players(r, builds, defensive, roles, specs)
        if r.enc is None:
            return without_file(r, abilities_taken(r, ctx.data.friendly_registry()), players=players)
        j = _judged(ctx, r, builds, roles)
        story = pull_story(r, j.facts, j.cause, defensive)
        mechanics = mechanic_list(
            r.enc,
            mechanic_occurrences(r),
            j.facts,
            [judge(d, f, j.facts) for d, f in zip(j.facts.deaths, j.deaths, strict=True)],
            judged_to_ms=j.groups.judged_to_ms,
            cause=[s.id for s in story.sources if s.kind == "mechanic" and s.id],
            changes={c.mechanic_id for c in story.changes if c.mechanic_id},
            stats=r.mechanics,
        )
        return pull_mechanics(r, mechanics, story, players=players)
