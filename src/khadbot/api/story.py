"""
api/story.py

The builders behind ``GET /v1/reports/{code}/pulls/{fight}/story`` and ``.../deaths``: gather a pull's facts, ask the
wipe rule what ended it, and word that (``encounter.analysis.pull_story``) or a verdict for each death
(``encounter.analysis.death_text``). Computed for each request from the pull's records, annotated events, positions and
builds; nothing is stored, and no digest, hash or review depends on them.

There is no ETag: the encounter file's ``fix`` lines and the rules' limits are in no hash, so one could hide an edit.
"""

from __future__ import annotations

from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.death_text import PullDeaths, pull_deaths
from khadbot.encounter.analysis.death_verdicts import death_facts, grouped
from khadbot.encounter.analysis.night import facts_and_cause, told
from khadbot.encounter.analysis.pull_facts import gather
from khadbot.encounter.analysis.story_text import PullStory
from khadbot.encounter.spec_roles import SpecRoles


def build_story(ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None) -> PullStory:
    """The pull's story. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        store = ctx.data.store
        defensive, _, _ = ctx.data.cooldown_registries()
        _, story = told(
            r,
            friendly=ctx.data.friendly_registry(),
            defensive=defensive,
            builds=store.builds(r.pull.pull_key) or (),
            roles=roles,
            positions=store.positions(r.pull.pull_key),
        )
        return story


def build_deaths(ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None) -> PullDeaths:
    """A verdict for each of the pull's deaths. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        store, friendly = ctx.data.store, ctx.data.friendly_registry()
        builds = store.builds(r.pull.pull_key) or ()
        gathered = gather(r, friendly)
        facts, cause = facts_and_cause(
            r,
            friendly=friendly,
            builds=builds,
            roles=roles,
            positions=store.positions(r.pull.pull_key),
            gathered=gathered,
        )
        found = death_facts(r, facts, gathered, ctx.data.availability(r)) if facts.deaths else ()
        groups = grouped(facts, cause, kill=bool(r.pull.kill))
        return pull_deaths(r, facts, found, groups, with_builds={b.actor_id for b in builds})
