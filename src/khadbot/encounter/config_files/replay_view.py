"""
encounter/config_files/replay_view.py

What the replay draws from one difficulty's encounter file, and the day a pull began.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from khadbot.encounter.config_files.encounter_file import EncounterFile
from khadbot.encounter.config_files.replay_fields import (
    ReplayFrontalTarget,
    ReplayView,
    ReplayViewDebuff,
    ReplayViewEnemyBuff,
    ReplayViewFrontal,
    ReplayViewSoak,
    ReplayViewTankStacks,
    _on_difficulty,
)

# Which failure rules say who belongs in a mechanic's frontal; under any other rule nothing does.
_FRONTAL_RULES: dict[str, ReplayFrontalTarget] = {
    "hits_on_non_target": "target",
    "hits_on_non_tank": "target",
    "soak_count_lt": "soakers",
}

# Hotfix notes are dated by Blizzard's day, in California. An hour off in summer, when it makes no odds.
_NOTES_CLOCK = timedelta(hours=-8)


def pull_day(report_start_ms: float, pull_start_ms: int) -> date:
    """The day a pull began, on the clock hotfix notes are dated by. ``pull_start_ms`` counts from the report's start."""
    return (datetime.fromtimestamp((report_start_ms + pull_start_ms) / 1000, UTC) + _NOTES_CLOCK).date()


def _replay_view(enc: EncounterFile, day: date | None) -> ReplayView:
    """``enc`` is one difficulty's view, so each mechanic lists that difficulty alone."""
    debuffs: dict[int, ReplayViewDebuff] = {}
    soaks: dict[int, ReplayViewSoak] = {}
    frontals: dict[int, ReplayViewFrontal] = {}
    enemy_buffs: dict[int, ReplayViewEnemyBuff] = {}
    for mech in enc.mechanics:
        rule = mech.failure
        judged = rule is not None and rule.rule == "enemy_aura_applied"
        authored = {b.ability_id: b for b in mech.replay.enemy_buffs} if mech.replay else {}
        for ability_id in [*(mech.ability_ids if judged else []), *authored]:
            buff = authored.get(ability_id)
            enemy_buffs[ability_id] = ReplayViewEnemyBuff(
                mechanic_id=mech.id,
                name=mech.name,
                judged=judged and ability_id in mech.ability_ids,
                kind=buff.kind if buff else None,
                label=buff.label if buff else None,
            )
        if rule is not None and rule.rule == "soak_count_lt" and rule.value is not None:
            soak = ReplayViewSoak(mechanic_id=mech.id, name=mech.name, needed=rule.value, phases=rule.phases)
            soaks.update(dict.fromkeys(mech.ability_ids, soak))
        if mech.replay is None:
            continue
        limit = rule.value if rule is not None and rule.rule == "debuff_stacks_gt" else None
        for debuff in (d.on(mech.difficulties[0], day) for d in mech.replay.debuffs):
            lasts = debuff.lasts_s
            stacks = debuff.tank_stacks
            debuffs[debuff.ability_id] = ReplayViewDebuff(
                mechanic_id=mech.id,
                name=mech.name,
                dispellable=mech.kind == "dispel" if debuff.dispellable is None else debuff.dispellable,
                lasts_ms=round(lasts * 1000) if isinstance(lasts, float) else None,
                no_fixed_length=lasts == "no_fixed_length",
                then=debuff.then,
                radius=debuff.radius,
                stack_limit=_on_difficulty(debuff.stack_limit, mech.difficulties[0]),
                tank_stacks=ReplayViewTankStacks(label=stacks.label or mech.name, limit=limit) if stacks else None,
            )
        if (frontal := mech.replay.frontal) is not None:
            frontals[frontal.ability_id] = ReplayViewFrontal(
                mechanic_id=mech.id,
                name=mech.name,
                aim=frontal.aim,
                turns=frontal.turns,
                cone=frontal.cone,
                meant_for=_FRONTAL_RULES.get(rule.rule) if rule is not None else None,
            )
    return ReplayView(debuffs=debuffs, soaks=soaks, frontals=frontals, enemy_buffs=enemy_buffs)
