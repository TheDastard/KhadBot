"""
api/burn_windows.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/burn-windows``: what the pull's burn windows came to
(``encounter.analysis.burn_results``), in words (``encounter.analysis.burn_text``). Computed for each request from the
pull's records and annotated events, and stored nowhere, so it has no ETag.
"""

from __future__ import annotations

from khadbot.api.views import ApiContext
from khadbot.encounter.analysis.burn_results import burn_results, enemy_damage_stored, raid_offensives, set_openings
from khadbot.encounter.analysis.burn_text import PullBurnWindows, pull_burns


def build_burn_windows(ctx: ApiContext, code: str, fight: int) -> PullBurnWindows:
    """What the pull's burn windows came to. Raises ``report_not_found`` and ``pull_not_found``."""
    with ctx.lock:
        r = ctx.records(code, fight)
        _, offensive, _ = ctx.data.cooldown_registries(r.pull.encounter_id)
        openings = set_openings(r.annotated, r.enc.burn_windows if r.enc else [])
        found = burn_results(r, raid_offensives(offensive), openings=openings)
        return pull_burns(r, found, enemy_damage_stored=enemy_damage_stored(r.annotated))
