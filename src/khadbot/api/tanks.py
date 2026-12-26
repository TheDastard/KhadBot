"""
api/tanks.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/tanks``: who held the pull's bosses and what the swap
mechanics did (``encounter.analysis.tank_hits``), in words (``encounter.analysis.tank_text``). Computed for each request
from the pull's records and annotated events, and stored nowhere, so it has no ETag.
"""

from __future__ import annotations

from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.aggro import boss_bands, boss_taunts
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.analysis.tank_hits import defensives_up, stacks_mechanics, tank_facts
from khadbot.encounter.analysis.tank_text import PullTanks, pull_tanks


def build_tanks(ctx: ApiContext, code: str, fight: int) -> PullTanks:
    """Who held the pull's bosses. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        defensive, _, _ = ctx.data.cooldown_registries(r.pull.encounter_id)
        bands = boss_bands(r.annotated, r.actors)
        found = tank_facts(
            r,
            bands,
            boss_taunts(r.annotated, {b.npc_id for b in bands}),
            mechanic_occurrences(r, only=stacks_mechanics(r)),
            defensives_up(r, defensive),
        )
        return pull_tanks(r, found)
