"""
encounter/analyst/verify.py

Verify rules for analyst findings (``VERIFY_RULES_VERSION`` in versioning.py; bump it on any rule change):

1. Every ref in a finding resolves, to a pull inside the request. Otherwise the finding is rejected
   with ``unresolvable ref <ref>``.
2. Every number in the claim matches a value in the resolved records at the claim's precision (times
   may be written in seconds). The number of refs cited, overall and per kind, also counts as a value,
   so "3 players died" citing three death refs passes. Otherwise ``unsupported number <n>``.
3. A claim that says a cooldown was ready, unused, held, spent or (off) cooldown, and names defensive or offensive
   registry cooldowns (by name or spell ID), must cite a record whose availability lists (``ready_unused``,
   ``spent_before``, ``personals_ready``, ``short_personals_ready``, ``held``) hold at least one of them. Otherwise
   ``availability claim cites no record listing <names>``.

Pure functions over ``EncounterData``: the analyst graph applies them before accepting a report.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable
from typing import Any

from khadbot.encounter.evidence import (
    EncounterData,
    UnresolvableRef,
    claim_numbers,
    number_supported,
    numeric_values,
    parse_ref,
)
from khadbot.encounter.models import (
    AnalysisReport,
    Finding,
)

# Words that make a claim about a cooldown's availability (rule 3).
_AVAILABILITY_WORDS = re.compile(r"\b(?:ready|unused|held|spent|available|(?:on|off) cooldown)\b", re.IGNORECASE)
# The record fields that list a cooldown's availability.
_AVAILABILITY_LISTS = ("ready_unused", "spent_before", "personals_ready", "short_personals_ready", "held")


def _named_cooldowns(claim: str, data: EncounterData, encounter_id: int | None) -> dict[int, str]:
    """Defensive and offensive registry cooldowns the claim names, by spell ID or as a whole word or phrase."""
    defensive, offensive, _ = data.cooldown_registries(encounter_id)
    out = {}
    for entry in (*defensive.cooldowns, *offensive.cooldowns):
        for text in (entry.name, str(entry.spell_id)):
            if re.search(rf"(?<!\w){re.escape(text)}(?!\w)", claim, re.IGNORECASE):
                out[entry.spell_id] = entry.name
    return out


def _listed(records: Iterable[dict[str, Any]]) -> set[int]:
    """Spell IDs in the availability lists of resolved records."""
    return {
        item["spell_id"]
        for record in records
        for field in _AVAILABILITY_LISTS
        for item in record.get(field) or []
        if isinstance(item, dict) and "spell_id" in item
    }


def check_finding(finding: Finding, data: EncounterData, pulls: Collection[str] | None = None) -> str | None:
    """The reason ``finding`` fails verification, or None if it passes."""
    values: set[float] = set()
    kinds: Counter[str] = Counter()
    records: list[dict[str, Any]] = []
    for ref in finding.refs:
        try:
            parsed = parse_ref(ref)
            if pulls is not None and parsed.pull_key not in pulls:
                return f"unresolvable ref {ref} (pull is not part of this request)"
            record = data.resolve(ref)
        except UnresolvableRef:
            return f"unresolvable ref {ref}"
        values |= numeric_values(record)
        records.append(record)
        kinds[parsed.kind] += 1
    values |= {float(len(finding.refs)), *(float(n) for n in kinds.values())}
    for number in claim_numbers(finding.claim):
        if not number_supported(number, values):
            return f"unsupported number {number.text}"
    if _AVAILABILITY_WORDS.search(finding.claim):
        pull = data.pull(parsed.pull_key) if finding.refs else None
        named = _named_cooldowns(finding.claim, data, pull.encounter_id if pull is not None else None)
        if named and not named.keys() & _listed(records):
            return f"availability claim cites no record listing {', '.join(sorted(named.values()))}"
    return None


def verify_report(
    report: AnalysisReport, data: EncounterData, pulls: Collection[str] | None = None
) -> tuple[AnalysisReport, list[str]]:
    """
    Apply the verify rules to every finding.

    Returns the report with failing findings moved to ``rejected`` (as ``<id> "<claim>": <reason>``)
    and the list of new rejection reasons. ``pulls`` limits refs to the request's pulls.
    """
    kept: list[Finding] = []
    reasons: list[str] = []
    for finding in report.findings:
        reason = check_finding(finding, data, pulls)
        if reason is None:
            kept.append(finding)
        else:
            reasons.append(f'{finding.id} "{finding.claim}": {reason}')
    return report.model_copy(update={"findings": kept, "rejected": [*report.rejected, *reasons]}), reasons
