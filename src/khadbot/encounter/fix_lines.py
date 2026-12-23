"""
encounter/fix_lines.py

The one line that says what to do about a mechanic on the next pull: the encounter file's ``fix``, else a default for
its failure rule. A default says only what the rule knows (the mechanic's name and the rule's parameters), as an
instruction that charges nobody. It is for readers only: nothing here reaches a prompt, a digest or a cache key.
"""

from __future__ import annotations

from khadbot.encounter.config_files import FailureRule, HitRange, Mechanic


def fix_line(mechanic: Mechanic) -> tuple[str, bool] | None:
    """
    The mechanic's line and whether it is authored; None when it has neither a ``fix`` nor a ``failure`` rule.
    """
    if mechanic.fix is not None:
        return mechanic.fix, True
    if mechanic.failure is None:
        return None
    return default_fix(mechanic.name, mechanic.failure), False


def default_fix(name: str, rule: FailureRule) -> str:
    """
    The default line for a mechanic called ``name`` under ``rule``. A rule limited to a range or to phases says so,
    since what it forbids is fine elsewhere.
    """
    text = _rule_line(name, rule)
    if rule.range is not None:
        text += _range_clause(rule.range)
    if rule.phases is not None:
        text += " in the phases where it counts"
    return f"{text}."


def _seconds(ms: int | None) -> str:
    return f"{(ms or 0) / 1000:g} s"


def _range_clause(spec: HitRange) -> str:
    side = f"within {spec.within_yd:g} yd" if spec.within_yd is not None else f"beyond {spec.beyond_yd:g} yd"
    of = "the enemy" if spec.npc_game_id is not None else "another carrier"
    return f" {side} of {of}"


def _rule_line(name: str, rule: FailureRule) -> str:
    """One template per rule, without the final stop (``docs/encounter/analysis-rules.md``, "What-to-do lines")."""
    value, ms = rule.value, rule.ms
    match rule.rule:
        case "any_hit":
            return f"Avoid every hit from {name}"
        case "hits_per_cluster_gt":
            if not value:
                return f"Avoid every hit from {name}"
            return f"Take no more than {value} {'hit' if value == 1 else 'hits'} from each {name}"
        case "hit_amount_gt":
            return f"Avoid {name} hits over {value:,} before mitigation"
        case "hit_while_aura":
            return f"No one carrying the wrong effect should be hit by {name}"
        case "hit_without_aura":
            return f"Only players with the right effect should be hit by {name}"
        case "hits_on_non_tank":
            return f"Only the tank should be hit by {name}"
        case "hits_on_non_target":
            return f"Only the target should be hit by {name}"
        case "soak_count_lt":
            return f"Get at least {value} players into each {name}"
        case "per_cluster":
            return f"Don't let {name} happen"
        case "aura_applied":
            return f"Avoid {name}"
        case "debuff_duration_gt":
            return f"Clear {name} within {_seconds(ms)}"
        case "debuff_stacks_gt":
            if not value:
                return f"Don't let {name} stack at all"
            return f"Keep {name} at {value} {'stack' if value == 1 else 'stacks'} or fewer"
        case "aura_removed_by":
            return f"Keep {name} from being broken"
        case "enemy_aura_applied":
            if ms is not None:
                return f"Don't let an enemy keep {name} longer than {_seconds(ms)}"
            return f"Don't let an enemy gain {name}"
        case "not_interrupted":
            return f"Interrupt every {name}"
        case "cast_completed":
            return f"Don't let {name} finish casting"
        case "debuff_duration_lt":
            return f"Keep {name} on for at least {_seconds(ms)}"
        case "aura_applied_within":
            return f"Leave at least {_seconds(ms)} between players taking {name}"
    raise AssertionError(f"no default fix line for rule {rule.rule!r}")  # RuleName is exhaustive above
