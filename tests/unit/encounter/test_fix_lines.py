"""
tests/unit/encounter/test_fix_lines.py

The what-to-do line of a mechanic: the authored ``fix``, else the default for its failure rule. A ``fix`` is for
readers only, so on SYNTH01 adding one changes no digest, record, verify result or findings cache key, and its text
reaches no model call.
"""

from __future__ import annotations

from typing import get_args

import pytest
import yaml
from helpers.encounter.review_fakes import P1, P2, kind_of, respond
from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE, install_synth_encounter, synth_registries
from helpers.fake_scripts import calls, fake_model

from khadbot.encounter.analyst.query_tools import AnalystScope, get_digest_result, query_mechanic_result
from khadbot.encounter.analyst.review_graph import pull_cache_key, review
from khadbot.encounter.analyst.verify import verify_report
from khadbot.encounter.config_files import FailureRule, Mechanic, RuleName, load_all_encounters
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.encounter.fix_lines import default_fix, fix_line
from khadbot.encounter.models import AnalysisReport, AnalysisRequest, Finding, ProducedBy

NAME = "Swirl"
# One rule per case, with the parameters its default fills in.
DEFAULTS: list[tuple[dict, str]] = [
    ({"rule": "any_hit"}, "Avoid every hit from Swirl."),
    ({"rule": "hits_per_cluster_gt", "value": 0}, "Avoid every hit from Swirl."),
    ({"rule": "hits_per_cluster_gt", "value": 1}, "Take no more than 1 hit from each Swirl."),
    ({"rule": "not_interrupted"}, "Interrupt every Swirl."),
    ({"rule": "debuff_duration_gt", "ms": 7900}, "Clear Swirl within 7.9 s."),
    ({"rule": "soak_count_lt", "value": 5}, "Get at least 5 players into each Swirl."),
    ({"rule": "hit_amount_gt", "value": 250000}, "Avoid Swirl hits over 250,000 before mitigation."),
    ({"rule": "aura_applied"}, "Avoid Swirl."),
    ({"rule": "hits_on_non_tank", "ms": 8000}, "Only the tank should be hit by Swirl."),
    ({"rule": "per_cluster", "blame": {"by": "nobody"}}, "Don't let Swirl happen."),
    ({"rule": "debuff_stacks_gt", "value": 0}, "Don't let Swirl stack at all."),
    ({"rule": "debuff_stacks_gt", "value": 1}, "Keep Swirl at 1 stack or fewer."),
    ({"rule": "debuff_stacks_gt", "value": 6}, "Keep Swirl at 6 stacks or fewer."),
    ({"rule": "hit_while_aura", "aura_ids": [4]}, "No one carrying the wrong effect should be hit by Swirl."),
    ({"rule": "aura_removed_by", "ability_ids": [3]}, "Keep Swirl from being broken."),
    ({"rule": "hit_without_aura", "aura_ids": [4]}, "Only players with the right effect should be hit by Swirl."),
    ({"rule": "hits_on_non_target", "ms": 2000}, "Only the target should be hit by Swirl."),
    ({"rule": "cast_completed"}, "Don't let Swirl finish casting."),
    ({"rule": "debuff_duration_lt", "ms": 4000}, "Keep Swirl on for at least 4 s."),
    ({"rule": "aura_applied_within", "ms": 1000}, "Leave at least 1 s between players taking Swirl."),
    ({"rule": "enemy_aura_applied"}, "Don't let an enemy gain Swirl."),
    ({"rule": "enemy_aura_applied", "ms": 10000}, "Don't let an enemy keep Swirl longer than 10 s."),
    (
        {"rule": "hit_amount_gt", "value": 300000, "range": {"npc_game_id": 1, "within_yd": 27}},
        "Avoid Swirl hits over 300,000 before mitigation within 27 yd of the enemy.",
    ),
    (
        {"rule": "any_hit", "range": {"aura_ids": [4], "beyond_yd": 2.5}},
        "Avoid every hit from Swirl beyond 2.5 yd of another carrier.",
    ),
    (
        {"rule": "per_cluster", "blame": {"by": "nobody"}, "phases": ["p1"]},
        "Don't let Swirl happen in the phases where it counts.",
    ),
]


def _mechanic(**extra) -> Mechanic:
    base = {"id": "swirl", "name": NAME, "difficulties": ["heroic"], "ability_ids": [1], "kind": "avoidable"}
    return Mechanic.model_validate({**base, **extra})


@pytest.mark.parametrize(("rule", "text"), DEFAULTS)
def test_default_line_fills_in_the_rule(rule, text):
    assert default_fix(NAME, FailureRule.model_validate(rule)) == text


def test_every_rule_type_has_a_default():
    assert {rule["rule"] for rule, _ in DEFAULTS} == set(get_args(RuleName))


def test_every_configured_mechanic_with_a_rule_has_a_line():
    for enc in load_all_encounters().values():
        for m in enc.mechanics:
            line = fix_line(m)
            assert (line is None) == (m.failure is None and m.fix is None), m.id
            if line:
                assert line[0].endswith(".") and "None" not in line[0] and m.name in line[0] or line[1], (m.id, line)


def test_an_authored_line_replaces_the_default():
    failure = {"rule": "any_hit"}
    plain = _mechanic(failure=failure, description="A swirl.")
    assert fix_line(plain) == ("Avoid every hit from Swirl.", False)
    fixed = _mechanic(failure=failure, description="A swirl.", fix="Step out early.")
    assert fix_line(fixed) == ("Step out early.", True)


def test_a_mechanic_without_a_rule_has_only_an_authored_line():
    assert fix_line(_mechanic()) is None
    assert fix_line(_mechanic(fix="Use a personal.")) == ("Use a personal.", True)


# ---------------------------------------------------------------------------
# A fix line changes nothing that analysis computes, stores or sends to a model
# ---------------------------------------------------------------------------

MARKER = "Zzyzx first."


def _with_fix_lines() -> str:
    data = yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))
    for mechanic in data["mechanics"]:
        mechanic["fix"] = MARKER
    return yaml.safe_dump(data, sort_keys=False)


async def test_a_fix_line_changes_no_record_digest_verify_result_prompt_or_cache_key(
    synth_ingested, tmp_path, role_fakes
):
    root = tmp_path / "enc"
    model = fake_model(respond, model_name="model-a")
    role_fakes["analyst"] = model
    findings = SqliteFindingsStore(tmp_path / "khadbot.sqlite")
    request = AnalysisRequest(request_id="abcdef0123456789", question="What repeats?", pulls=[P1, P2])

    def snapshot() -> dict:
        data = EncounterData(synth_ingested, enc_root=root, **synth_registries())
        scope = AnalystScope(data=data, pulls=[P1, P2])
        out: dict = {}
        for pull in (P1, P2):
            r = data.records(pull)
            refs = [f"ev:{pull}:pull", *(m.ref for m in r.mechanics)]
            out[pull] = {
                "key": pull_cache_key(data, pull, model_id="m", version="v", depth="standard"),
                "digest": r.digest.model_dump_json(),
                "digest_tool": get_digest_result(scope, pull).model_dump_json(),
                "mechanic_tool": [
                    query_mechanic_result(scope, pull, m.mechanic_id).model_dump_json() for m in r.mechanics
                ],
                "resolved": [data.resolve(ref) for ref in refs],
            }
            finding = Finding(id="aaaa0000-1", claim="Seen", refs=refs, confidence="high", scope="pull")
            produced_by = ProducedBy(
                model_id="m", prompt_version="v", graph_version="1", encfile_hash=None, events_hashes={}
            )
            report = AnalysisReport(
                request_id="abcdef01", findings=[finding], unknowns=[], partial=False, produced_by=produced_by
            )
            out[pull]["verify"] = verify_report(report, data)
        return out

    install_synth_encounter(root)
    before = snapshot()
    await review(request, store=EncounterData(synth_ingested, enc_root=root, **synth_registries()), findings=findings)
    install_synth_encounter(root, _with_fix_lines())
    calls(model).clear()

    after = snapshot()
    await review(request, store=EncounterData(synth_ingested, enc_root=root, **synth_registries()), findings=findings)

    assert after == before
    assert MARKER not in repr(after)
    assert [kind_of(msgs) for _, msgs in calls(model)] == ["synthesis"]  # both pulls' findings were cached
    assert MARKER not in repr(calls(model))
