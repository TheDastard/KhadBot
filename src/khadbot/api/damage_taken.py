"""
api/damage_taken.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/damage-taken``: what the pull's raid cooldowns met
(``encounter.analysis.damage_taken``), in words (``encounter.analysis.damage_text``). Computed for each request from the
pull's records and annotated events, like the story (``api/story.py``), and like it stored nowhere and without an ETag.
"""

from __future__ import annotations

from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.damage_taken import damage_facts, raid_casts, raid_spells
from khadbot.encounter.analysis.damage_text import PullDamageTaken, pull_damage
from khadbot.encounter.analysis.per_second import per_second
from khadbot.encounter.analysis.pull_facts import gather, pull_facts


def build_damage_taken(ctx: ApiContext, code: str, fight: int) -> PullDamageTaken:
    """What the pull's raid cooldowns met. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        friendly = ctx.data.friendly_registry()
        defensive, _, _ = ctx.data.cooldown_registries(r.pull.encounter_id)
        gathered = gather(r, friendly)
        facts = pull_facts(r, friendly, gathered=gathered)
        found = damage_facts(
            r,
            facts,
            raid_casts(r, defensive),
            per_second(r.annotated, friendly).damage_taken,
            gathered.full_health,
            raid_spells(defensive),
        )
        return pull_damage(r, facts, found)
