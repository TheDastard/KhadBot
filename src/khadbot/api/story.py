"""
api/story.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/story``: gathers a pull's facts, asks the wipe rule what
ended it and words the answer (``encounter.analysis.pull_story``). Computed for each request from the pull's records,
annotated events, positions and builds; nothing is stored, and no digest, hash or review depends on it.

There is no ETag: the encounter file's ``fix`` lines are in no hash, so one could hide an edited line.
"""

from __future__ import annotations

from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import pull_facts
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.analysis.story_text import PullStory
from khadbot.encounter.spec_roles import SpecRoles


def build_story(ctx: ApiContext, code: str, fight: int, roles: SpecRoles | None) -> PullStory:
    """The pull's story. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        store = ctx.data.store
        defensive, _, _ = ctx.data.cooldown_registries()
        facts = pull_facts(
            r,
            ctx.data.friendly_registry(),
            builds=store.builds(r.pull.pull_key) or (),
            roles=roles,
            positions=store.positions(r.pull.pull_key),
        )
        # A kill has no cause to look for.
        cause = PullCause() if r.pull.kill else pull_cause(facts)
        return pull_story(r, facts, cause, defensive)
