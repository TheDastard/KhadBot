"""
tests/unit/encounter/annotate/test_annotate.py

Annotation: cluster boundaries, each failure rule positive and negative, blame context, damage and burn windows,
the wipe cutoff, enc=None, and the on-disk annotation cache.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.events import BOSS, make_actors, make_events, make_positions, make_pull

from khadbot.encounter.analysis.burn_windows import burn_spans
from khadbot.encounter.annotate import ANNOTATION_COLUMNS, AnnotationCache, annotate, annotate_pull
from khadbot.encounter.annotate import cache as annotate_mod
from khadbot.encounter.config_files import encfile_hash, parse_encounter

ACTORS = make_actors()


def enc_with(mechanics=(), windows=(), phases=(), burns=()):
    return parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": [
                {"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}},
                *({**ph, "difficulties": ["heroic"]} for ph in phases),
            ],
            "mechanics": [{**m, "difficulties": ["heroic"]} for m in mechanics],
            "damage_windows": [{**w, "difficulties": ["heroic"]} for w in windows],
            "burn_windows": [{**b, "difficulties": ["heroic"]} for b in burns],
        }
    )


def mech(failure=None, *, ability=100, mid="m", window_ms=1000, kind="avoidable"):
    out = {"id": mid, "name": mid, "ability_ids": [ability], "kind": kind, "cluster_window_ms": window_ms}
    if failure:
        out["failure"] = failure
        out["description"] = f"Test mechanic {mid}."
    return out


def hit(t, target, ability=100, amount=1000):
    return {
        "t_ms": t,
        "type": "damage",
        "source_id": BOSS,
        "target_id": target,
        "ability_id": ability,
        "amount": amount,
    }


def run(rows, enc, **pull_kw):
    return annotate(make_pull(**pull_kw), make_events(rows), enc, ACTORS)


def col(a, name):
    return a.frame[name].to_list()


# ===========================================================================
# Columns and clusters
# ===========================================================================


def test_adds_annotation_columns():
    a = run([hit(0, 1)], enc_with([mech()]))
    for name, dtype in ANNOTATION_COLUMNS.items():
        assert a.frame.schema[name] == dtype
    assert a.frame["seq"].to_list() == [0]


def test_cluster_boundaries_gap_inclusive():
    # Gaps of 900 and 1000 stay in the cluster (<= window); 1100 starts a new one.
    a = run([hit(0, 1), hit(900, 2), hit(1900, 3), hit(3000, 1)], enc_with([mech()]))
    assert col(a, "cluster_id") == [1, 1, 1, 2]


def test_clusters_are_per_mechanic():
    enc = enc_with([mech(mid="a", ability=100), mech(mid="b", ability=200)])
    a = run([hit(0, 1, 100), hit(500, 1, 200), hit(5000, 1, 100), hit(5100, 1, 200)], enc)
    assert col(a, "mechanic_id") == ["a", "b", "a", "b"]
    assert col(a, "cluster_id") == [1, 1, 2, 2]


def test_cluster_per_source_splits_hits_by_npc_and_instance():
    def from_npc(t, target, src, inst):
        return {**hit(t, target), "source_id": src, "source_instance": inst}

    rows = [
        from_npc(0, 1, 11, 1),
        from_npc(100, 2, 11, 2),  # another instance: its own cluster
        from_npc(200, 3, 12, 1),  # another actor: its own cluster
        from_npc(2_900, 1, 11, 1),  # 2.9 s after instance 1's last hit: same cluster
        from_npc(3_000, 4, 11, 2),
        from_npc(9_000, 1, 11, 1),  # past the window: a new cluster
    ]
    per_source = {
        **mech({"rule": "per_cluster", "blame": {"by": "nobody"}}, window_ms=3_000),
        "cluster_per_source": True,
    }
    a = run(rows, enc_with([per_source]))
    assert col(a, "cluster_id") == [1, 2, 3, 1, 2, 4]  # numbered by first hit
    assert a.frame.filter(pl.col("is_failure"))["t_ms"].to_list() == [0, 100, 200, 9_000]
    # Without the setting the first five hits are one cluster.
    plain = run(rows, enc_with([mech({"rule": "per_cluster", "blame": {"by": "nobody"}}, window_ms=3_000)]))
    assert col(plain, "cluster_id") == [1, 1, 1, 1, 1, 2]


def test_only_friendly_damage_is_clustered():
    rows = [
        {"t_ms": 0, "type": "begincast", "source_id": BOSS, "ability_id": 100},
        hit(100, BOSS),  # not a friendly target
        hit(200, 1),
    ]
    a = run(rows, enc_with([mech({"rule": "any_hit"})]))
    assert col(a, "mechanic_id") == ["m", "m", "m"]
    assert col(a, "cluster_id") == [None, None, 1]
    assert col(a, "is_failure") == [False, False, True]


# ===========================================================================
# Failure rules
# ===========================================================================


def test_any_hit():
    a = run([hit(0, 1), hit(10, 2, ability=999)], enc_with([mech({"rule": "any_hit"})]))
    assert col(a, "is_failure") == [True, False]


def test_no_failure_rule_means_no_failures():
    a = run([hit(0, 1)], enc_with([mech(None, kind="unavoidable")]))
    assert col(a, "is_failure") == [False]


def test_hits_per_cluster_gt():
    rows = [hit(0, 1), hit(100, 1), hit(200, 1), hit(300, 2), hit(5000, 1)]
    a = run(rows, enc_with([mech({"rule": "hits_per_cluster_gt", "value": 1})]))
    # Player 1 is hit 3 times in cluster 1: one failure, on the 2nd hit. Player 2 once; cluster 2 once.
    assert col(a, "is_failure") == [False, True, False, False, False]


def test_soak_count_lt():
    rows = [hit(0, 1), hit(10, 2), hit(5000, 1), hit(5010, 2), hit(5020, 3)]
    a = run(rows, enc_with([mech({"rule": "soak_count_lt", "value": 3}, kind="soak")]))
    # Cluster 1 has 2 players (failure on its first row); cluster 2 has 3 (fine).
    assert col(a, "is_failure") == [True, False, False, False, False]


def _cast(t, src=11):
    return {"t_ms": t, "type": "cast", "source_id": src, "ability_id": 100}


def _kick(t):
    return {
        "t_ms": t,
        "type": "interrupt",
        "source_id": 1,
        "target_id": 11,
        "ability_id": 7,
        "extra_ability_id": 100,
        "data_type": "Interrupts",
    }


def test_not_interrupted():
    rows = [
        _kick(950),
        _cast(1000),  # interrupted 50 ms before: fine
        _kick(1800),
        _cast(2000),  # interrupt 200 ms before: outside tolerance, failure
        _cast(5000),  # no interrupt: failure
        _cast(6000, src=1),  # a friendly cast of the same ID never counts
        _kick(7000),  # interrupt with no completed cast (the normal case): nothing to flag
    ]
    a = run(rows, enc_with([mech({"rule": "not_interrupted"}, kind="interrupt")]))
    assert a.frame.filter(pl.col("is_failure"))["t_ms"].to_list() == [2000, 5000]


def test_not_interrupted_matches_the_interrupt_to_its_caster():
    # Two adds share actor 11 as instances 1 and 2; an interrupt names the instance it stopped.
    def cast(t, inst):
        return {**_cast(t), "source_instance": inst}

    def kick(t, inst):
        return {**_kick(t), "target_instance": inst}

    rows = [
        kick(950, 2),
        cast(1_000, 1),  # another add was kicked 50 ms before: still a failure
        kick(1_950, 1),
        cast(2_000, 1),  # its own kick 50 ms before: fine
        {**kick(2_950, 1), "target_id": 12},
        cast(3_000, 1),  # a kick on another actor with the same instance: failure
    ]
    a = run(rows, enc_with([mech({"rule": "not_interrupted"}, kind="interrupt")]))
    assert a.frame.filter(pl.col("is_failure"))["t_ms"].to_list() == [1_000, 3_000]


def test_cast_completed():
    rows = [
        {**_cast(500), "type": "begincast"},  # a cast begun is not judged
        _cast(1_000),
        _kick(1_990),
        _cast(2_000),  # an interrupt changes nothing: every completed cast is a failure
        _cast(3_000, src=1),  # a friendly cast never counts
    ]
    a = run(rows, enc_with([mech({"rule": "cast_completed"})]))
    assert blamed(a) == [(1, None), (3, None)]


def _aura(t, typ, target):
    return {"t_ms": t, "type": typ, "source_id": BOSS, "target_id": target, "ability_id": 100, "data_type": "Debuffs"}


def test_debuff_duration_lt():
    rows = [
        _aura(0, "applydebuff", 1),
        _aura(0, "applydebuff", 2),
        _aura(0, "applydebuff", 3),
        _aura(5_000, "removedebuff", 1),  # full 5 s: fine
        _aura(2_000, "removedebuff", 2),  # 2 s: failure on the remove row, charged to the carrier
        {"t_ms": 2_900, "type": "death", "target_id": 3, "data_type": "Deaths"},
        _aura(3_000, "removedebuff", 3),  # ended 100 ms after the carrier's death: failure charged to no one
        _aura(57_000, "applydebuff", 4),  # still open at the pull end: not judged
        _aura(58_000, "removedebuff", 5),  # a removal with no apply: not judged
    ]
    rows.sort(key=lambda r: r["t_ms"])
    a = run(rows, enc_with([mech({"rule": "debuff_duration_lt", "ms": 4_000}, kind="debuff")]))
    flagged = a.frame.filter(pl.col("is_failure")).select("t_ms", pl.col("type").cast(pl.Utf8), "blamed_id").rows()
    assert flagged == [(2_000, "removedebuff", 2), (3_000, "removedebuff", None)]


def test_aura_applied_within():
    rows = [
        _aura(0, "applydebuff", 1),
        _aura(600, "applydebuff", 2),  # 600 ms after player 1's: failure, charged to player 2
        _stack(1_200, 2, 2),  # player 2 again: judged against player 1's at 0 ms (1,200 ms): fine
        _aura(1_300, "refreshdebuff", 3),  # a refresh is not an application
        _stack(1_900, 1, 2),  # 700 ms after player 2's stack: failure
        _aura(5_000, "applydebuff", 3),
        _aura(5_000, "applydebuff", 4),  # same millisecond, later row: failure
        _aura(5_000, "applydebuff", BOSS),  # not a player
    ]
    a = run(rows, enc_with([mech({"rule": "aura_applied_within", "ms": 1_000}, kind="soak")]))
    assert blamed(a) == [(1, 2), (4, 1), (6, 4)]


def test_debuff_duration_gt():
    rows = [
        _aura(0, "applydebuff", 1),
        _aura(0, "applydebuff", 2),
        _aura(5_000, "removedebuff", 2),  # 5 s: fine
        _aura(10_000, "removedebuff", 1),  # 10 s: failure
        _aura(50_000, "applydebuff", 3),  # never removed; pull ends at 60 s -> 10 s: failure
        _aura(55_000, "applydebuff", 4),  # never removed; 5 s left: fine
    ]
    a = run(rows, enc_with([mech({"rule": "debuff_duration_gt", "ms": 8000}, kind="debuff")]))
    flagged = a.frame.filter(pl.col("is_failure")).select("target_id", pl.col("type").cast(pl.Utf8)).rows()
    assert flagged == [(1, "applydebuff"), (3, "applydebuff")]


def blamed(a):
    """(seq, blamed_id) of every failure row."""
    return a.frame.filter(pl.col("is_failure")).select("seq", "blamed_id").rows()


def test_victim_rules_blame_the_player_hit():
    a = run([hit(0, 1), hit(10, BOSS), hit(20, 2)], enc_with([mech({"rule": "any_hit"})]))
    assert blamed(a) == [(0, 1), (2, 2)]
    assert col(a, "blamed_id") == [1, None, 2]


def test_not_interrupted_blames_no_one():
    a = run([_cast(1_000)], enc_with([mech({"rule": "not_interrupted"}, kind="interrupt")]))
    assert blamed(a) == [(0, None)]


def test_hit_amount_gt():
    rows = [
        {**hit(0, 1), "unmitigated": 1_500_000},
        {**hit(5, 2), "unmitigated": 400_000},
        {**hit(10, 3, amount=900_000), "absorbed": 200_000},  # no unmitigated: amount + absorbed
        {**hit(15, 4, amount=900_000)},
    ]
    a = run(rows, enc_with([mech({"rule": "hit_amount_gt", "value": 1_000_000})]))
    assert blamed(a) == [(0, 1), (2, 3)]


def test_aura_applied():
    rows = [
        _aura(0, "applydebuff", 3),
        _aura(500, "removedebuff", 3),
        {**_aura(600, "applydebuff", BOSS)},  # not a player
        hit(700, 2),  # the mechanic's damage is not itself a failure
    ]
    a = run(rows, enc_with([mech({"rule": "aura_applied"}, kind="unavoidable")]))
    assert blamed(a) == [(0, 3)]


def test_enemy_aura_applied_counts_each_application_on_an_enemy_and_charges_no_one():
    def buff(t, typ, target, **kw):
        return {"t_ms": t, "type": typ, "source_id": target, "target_id": target, "ability_id": 100, **kw}

    rows = [
        buff(1_000, "applybuff", BOSS),
        buff(1_000, "applybuff", BOSS),  # WCL logs a two-stack start as two applies: one application
        buff(2_000, "applybuffstack", BOSS, stack=2),  # the same application stacking
        buff(3_000, "refreshbuff", BOSS),  # and refreshed
        buff(4_000, "removebuff", BOSS),
        buff(5_000, "applybuff", 11, target_instance=1),  # an add
        buff(5_000, "applybuff", 11, target_instance=2),  # a second add of that kind: its own application
        buff(6_000, "applybuff", 3),  # the aura on a player is not this rule's
        hit(7_000, 2),  # nor is the mechanic's damage
        {**buff(8_000, "applydebuff", BOSS), "data_type": "Threat"},  # nor a debuff on an enemy
    ]
    a = run(rows, enc_with([mech({"rule": "enemy_aura_applied"}, kind="unavoidable")]))
    assert blamed(a) == [(0, None), (5, None), (6, None)]
    assert a.frame.filter(pl.col("is_failure"))["cluster_id"].null_count() == 3


def test_enemy_aura_applied_with_ms_counts_only_buffs_kept_past_it():
    def buff(t, typ, inst):
        return {"t_ms": t, "type": typ, "source_id": 11, "target_id": 11, "target_instance": inst, "ability_id": 100}

    rows = [
        buff(1_000, "applybuff", 1),
        buff(2_000, "applybuff", 2),
        buff(4_000, "removebuff", 2),  # instance 2 broken after 2 s: fine
        buff(9_500, "removebuff", 1),  # instance 1 kept 8.5 s: failure
        buff(50_000, "applybuff", 3),  # never removed; the pull ends at 60 s, 10 s on: failure
        buff(55_000, "applybuff", 4),  # never removed; 5 s on at the pull end: fine
    ]
    a = run(rows, enc_with([mech({"rule": "enemy_aura_applied", "ms": 8_000}, kind="unavoidable")]))
    assert blamed(a) == [(0, None), (4, None)]


def _stack(t, target, stack, typ="applydebuffstack"):
    return {**_aura(t, typ, target), "stack": stack}


def test_debuff_stacks_gt():
    rows = [
        _aura(0, "applydebuff", 1),  # no stack: never a failure
        _stack(1_000, 1, 2),  # at the limit: fine
        _stack(2_000, 1, 3),  # past it: occurrence 1
        _stack(2_400, 2, 3),  # 400 ms later: same occurrence
        _stack(3_400, 3, 4),  # 1,000 ms gap (<= window): same occurrence
        {**_stack(3_500, BOSS, 5)},  # not a player
        _stack(9_000, 4, 3, typ="applydebuff"),  # an applydebuff that carries a stack: occurrence 2
        hit(9_100, 4),  # the mechanic's damage is not judged
    ]
    a = run(rows, enc_with([mech({"rule": "debuff_stacks_gt", "value": 2}, kind="debuff")]))
    assert blamed(a) == [(2, None), (6, None)]
    # Stack failures are not hits, so they belong to no cluster.
    assert a.frame.filter(pl.col("is_failure"))["cluster_id"].to_list() == [None, None]


def test_debuff_stacks_gt_splits_on_the_gap():
    rows = [_stack(0, 1, 3), _stack(1_000, 2, 3), _stack(2_001, 3, 3)]
    a = run(rows, enc_with([mech({"rule": "debuff_stacks_gt", "value": 2}, kind="debuff")]))
    assert blamed(a) == [(0, None), (2, None)]


def test_debuff_stacks_gt_none_past_the_limit():
    rows = [_stack(0, 1, 2), _stack(500, 2, 1)]
    a = run(rows, enc_with([mech({"rule": "debuff_stacks_gt", "value": 2}, kind="debuff")]))
    assert blamed(a) == []


AURA = 777


def _held(t, typ, target, ability=AURA):
    return {**_aura(t, typ, target), "ability_id": ability}


def hit_while(rows, aura_ids=(AURA,), **kw):
    rule = {"rule": "hit_while_aura", "aura_ids": list(aura_ids)}
    return blamed(run(rows, enc_with([mech(rule, kind="soak", **kw)])))


def test_hit_while_aura():
    rows = [
        _held(0, "applydebuff", 1),
        hit(1_000, 1),  # carrying the aura: failure, charged to the player hit
        hit(1_000, 2),  # no aura: fine
        hit(1_500, 1),  # same player, same cluster: judged once
        _held(2_000, "removedebuff", 1),
        hit(10_000, 1),  # aura gone: fine
    ]
    assert hit_while(rows) == [(1, 1)]


def test_hit_while_aura_refresh_keeps_it_active():
    rows = [_held(0, "applydebuff", 1), _held(4_000, "refreshdebuff", 1), hit(5_000, 1)]
    assert hit_while(rows) == [(2, 1)]


def test_hit_while_aura_never_removed_lasts_to_pull_end():
    assert hit_while([_held(0, "applybuff", 1), hit(59_000, 1)]) == [(1, 1)]


def test_hit_while_aura_edges():
    rows = [
        _held(5_000, "applydebuff", 1),
        hit(5_000, 1),  # same millisecond as the apply: active
        _held(6_000, "applydebuff", 2),
        _held(7_000, "removedebuff", 2),
        hit(7_001, 2),  # one millisecond after the remove: not active
    ]
    assert hit_while(rows) == [(1, 1)]


def test_hit_while_aura_remove_without_apply_counts_from_pull_start():
    assert hit_while([hit(1_000, 1), _held(2_000, "removedebuff", 1)]) == [(0, 1)]


def _copy(row):
    """The same removal as the Healing data carries it."""
    return {**row, "data_type": "Healing"}


@pytest.mark.parametrize("copy_first", [False, True])
def test_a_removal_the_log_carries_twice_closes_one_aura(copy_first):
    gone = {**_held(2_000, "removedebuff", 1), "data_type": "Debuffs"}
    pair = [_copy(gone), gone] if copy_first else [gone, _copy(gone)]
    rows = [hit(500, 1), _held(1_000, "applydebuff", 1), *pair, hit(5_000, 1)]
    assert hit_while(rows) == []  # carried from 1,000 to 2,000 only, not from the pull's start
    assert hit_without(rows) == [(0, 1), (4, 1)]


@pytest.mark.parametrize("copy_first", [False, True])
def test_an_aura_up_before_the_pull_still_counts_when_its_removal_is_carried_twice(copy_first):
    gone = {**_held(2_000, "removedebuff", 1), "data_type": "Debuffs"}
    pair = [_copy(gone), gone] if copy_first else [gone, _copy(gone)]
    rows = [hit(500, 1), *pair, hit(5_000, 1)]
    assert hit_while(rows) == [(0, 1)]
    assert hit_without(rows) == [(3, 1)]


def test_a_later_removal_without_an_apply_adds_nothing():
    rows = [
        _held(1_000, "applydebuff", 1),
        _held(2_000, "removedebuff", 1),
        hit(5_000, 1),
        _held(8_000, "removedebuff", 1),  # the log left the apply out: not up since the pull began
    ]
    assert hit_while(rows) == []


def test_hit_while_aura_ignores_other_auras_and_players():
    rows = [
        _held(0, "applydebuff", 1, ability=778),  # a different aura
        {**_held(0, "applydebuff", BOSS)},  # the aura on a non-player
        hit(1_000, 1),
        hit(1_000, BOSS),
    ]
    assert hit_while(rows) == []


def test_hit_while_aura_judges_only_damage_rows():
    # The aura is also one of the mechanic's own abilities; its aura rows are never failures.
    rule = {"rule": "hit_while_aura", "aura_ids": [100]}
    rows = [_aura(0, "applydebuff", 1), hit(500, 1), _aura(800, "removedebuff", 1)]
    assert blamed(run(rows, enc_with([mech(rule, kind="soak")]))) == [(1, 1)]


def hit_without(rows, aura_ids=(AURA,), **kw):
    rule = {"rule": "hit_without_aura", "aura_ids": list(aura_ids)}
    return blamed(run(rows, enc_with([mech(rule, kind="unavoidable", **kw)])))


def test_hit_without_aura():
    rows = [
        _held(0, "applydebuff", 1),
        hit(1_000, 1),  # protected: fine
        hit(1_000, 2),  # unprotected: failure, charged to the player hit
        hit(1_500, 2),  # same player, same cluster: judged once
        hit(1_000, BOSS),  # not a player: never judged
        _held(2_000, "removedebuff", 1),
        hit(10_000, 1),  # the aura is gone: failure
    ]
    assert hit_without(rows) == [(2, 2), (6, 1)]


def test_hit_without_aura_edges():
    rows = [
        _held(5_000, "applydebuff", 1),
        hit(5_000, 1),  # same millisecond as the apply: protected
        _held(6_000, "applydebuff", 2),
        hit(7_000, 2),  # the hit consumes the aura in the same millisecond: protected
        _held(7_000, "removedebuff", 2),
        hit(7_001, 3, ability=100),  # another player, never protected: failure
    ]
    assert hit_without(rows, window_ms=10) == [(5, 3)]


def test_hit_without_aura_any_listed_aura_protects():
    rows = [_held(0, "applybuff", 1, ability=778), hit(1_000, 1), hit(1_000, 2)]
    assert hit_without(rows, aura_ids=(AURA, 778)) == [(2, 2)]
    assert hit_without(rows) == [(1, 1), (2, 2)]  # 778 not listed: no protection


def test_hit_without_aura_judges_only_damage_rows():
    # The aura is also one of the mechanic's abilities (Extinguish lists its debuff); aura rows are never failures.
    rule = {"rule": "hit_without_aura", "aura_ids": [100]}
    rows = [_aura(0, "applydebuff", 1), hit(500, 1), _aura(500, "removedebuff", 1), hit(500, 2)]
    assert blamed(run(rows, enc_with([mech(rule, kind="unavoidable")]))) == [(3, 2)]


def test_grace_keeps_an_aura_active_after_its_removal():
    rows = [
        _held(0, "applydebuff", 1),
        _held(1_000, "removedebuff", 1),
        hit(1_050, 1),  # 50 ms after the mark ends: protected with a 50 ms grace
        _held(5_000, "applydebuff", 2),
        _held(6_000, "removedebuff", 2),
        hit(6_051, 2),  # 51 ms after: unprotected
    ]
    assert hit_without(rows, window_ms=10) == [(2, 1), (5, 2)]
    rule = {"rule": "hit_without_aura", "aura_ids": [AURA], "grace_ms": 50}
    assert blamed(run(rows, enc_with([mech(rule, kind="unavoidable", window_ms=10)]))) == [(5, 2)]
    while_rule = {"rule": "hit_while_aura", "aura_ids": [AURA], "grace_ms": 50}
    assert blamed(run(rows, enc_with([mech(while_rule, kind="soak", window_ms=10)]))) == [(2, 1)]


def test_min_age_ignores_an_aura_that_opened_just_before_the_hit():
    # The soak's own debuff opens in the hit's millisecond; a debuff from the soak before is older.
    rows = [
        _held(1_000, "applydebuff", 1),
        hit(1_000, 1),  # own debuff, age 0: ignored with min_age_ms 1
        _held(1_000, "applydebuff", 2),
        hit(1_000, 2),
        _held(5_000, "refreshdebuff", 2),  # still carrying the first one: the span keeps its start
        hit(5_000, 2),  # age 4,000 ms: failure
    ]
    assert hit_while(rows) == [(1, 1), (3, 2), (5, 2)]
    rule = {"rule": "hit_while_aura", "aura_ids": [AURA], "min_age_ms": 1}
    assert blamed(run(rows, enc_with([mech(rule, kind="soak")]))) == [(5, 2)]
    rule = {"rule": "hit_while_aura", "aura_ids": [AURA], "min_age_ms": 4_001}
    assert blamed(run(rows, enc_with([mech(rule, kind="soak")]))) == []


def test_phases_keep_only_failures_inside_them():
    phases = [
        {"id": "int", "name": "Int", "start": {"trigger": "time", "t_ms": 10_000}},
        {"id": "p2", "name": "P2", "start": {"trigger": "time", "t_ms": 20_000}},
    ]
    rows = [hit(5_000, 1), hit(10_000, 2), hit(15_000, 3), hit(25_000, 4)]
    for limit, expected in ((None, [1, 2, 3, 4]), (["int"], [2, 3]), (["p1", "p2"], [1, 4])):
        rule = {"rule": "any_hit"} | ({"phases": limit} if limit else {})
        a = run(rows, enc_with([mech(rule)], phases=phases))
        assert a.frame.filter(pl.col("is_failure"))["target_id"].to_list() == expected


SHELL, BREAKER, POOL, HATCH = 100, 200, 300, 400


def _row(t, typ, target, ability):
    data = "DamageTaken" if typ == "damage" else "Debuffs"
    return {"t_ms": t, "type": typ, "source_id": BOSS, "target_id": target, "ability_id": ability, "data_type": data}


def removed_by(rows, followed_by=None, on_death=False):
    rule = {"rule": "aura_removed_by", "ability_ids": [BREAKER, POOL], "on_death": on_death}
    if followed_by is not None:
        rule["followed_by_ids"] = followed_by
    return run(rows, enc_with([mech(rule, ability=SHELL, kind="unavoidable")]))


def _death(t, target):
    return {"t_ms": t, "type": "death", "source_id": BOSS, "target_id": target, "ability_id": 1, "data_type": "Deaths"}


def test_aura_removed_by_on_death_counts_but_charges_no_one():
    rows = [
        _death(1_000, 1),
        _row(1_005, "removedebuff", 1, SHELL),  # lost at the carrier's death
        _row(5_000, "removedebuff", 2, SHELL),
        _row(5_010, "damage", 2, BREAKER),  # broken by a hit, then died: still charged to them
        _death(5_050, 2),
        _row(9_000, "removedebuff", 3, SHELL),
        _death(9_201, 3),  # 201 ms after: not at the removal
    ]
    assert blamed(removed_by(rows, on_death=True)) == [(1, None), (2, 2)]
    # Without on_death, the death removal is no failure.
    assert blamed(removed_by(rows)) == [(2, 2)]


def test_aura_removed_by_on_death_needs_the_follow_up_aura_too():
    rows = [
        _death(1_000, 1),
        _row(1_000, "removedebuff", 1, SHELL),
        _row(1_050, "applydebuff", 5, HATCH),  # confirmed
        _death(5_000, 2),
        _row(5_000, "removedebuff", 2, SHELL),  # nothing hatched
    ]
    assert blamed(removed_by(rows, followed_by=[HATCH], on_death=True)) == [(1, None)]


def test_aura_removed_by_charges_the_player_who_lost_the_aura():
    rows = [
        _row(0, "applydebuff", 1, SHELL),
        _row(0, "applydebuff", 2, SHELL),
        _row(0, "applydebuff", 3, SHELL),
        _row(1_000, "damage", 1, SHELL),  # the shell's own tick is not judged
        _row(5_000, "removedebuff", 1, SHELL),  # broken by a hit just after: failure
        _row(5_030, "damage", 1, BREAKER),
        _row(8_000, "applydebuff", 2, POOL),  # an aura landing just before counts too
        _row(8_050, "removedebuff", 2, SHELL),  # failure
        _row(9_000, "removedebuff", 3, SHELL),  # lost with nothing on the carrier: fine
        _row(9_010, "damage", 1, BREAKER),  # the hit was on someone else
    ]
    a = removed_by(rows)
    assert blamed(a) == [(4, 1), (7, 2)]
    # The remove rows are not hits, so the failures belong to no cluster.
    assert a.frame.filter(pl.col("is_failure"))["cluster_id"].to_list() == [None, None]


def test_aura_removed_by_counts_a_removal_the_log_carries_twice_once():
    gone = _row(5_000, "removedebuff", 1, SHELL)
    rows = [gone, {**gone, "data_type": "Healing"}, _row(5_030, "damage", 1, BREAKER)]
    assert blamed(removed_by(rows)) == [(0, 1)]


def test_aura_removed_by_window_edges():
    rows = [
        _row(1_000, "removedebuff", 1, SHELL),
        _row(1_200, "damage", 1, BREAKER),  # 200 ms after: counts
        _row(5_000, "damage", 2, BREAKER),  # 200 ms before: counts
        _row(5_200, "removedebuff", 2, SHELL),
        _row(9_000, "removedebuff", 3, SHELL),
        _row(9_201, "damage", 3, BREAKER),  # 201 ms after: too late
        _row(12_000, "damage", 4, BREAKER),  # 201 ms before: too early
        _row(12_201, "removedebuff", 4, SHELL),
    ]
    assert blamed(removed_by(rows)) == [(0, 1), (3, 2)]


def test_aura_removed_by_followed_by_needs_the_aura_after_the_removal():
    rows = [
        _row(1_000, "removedebuff", 1, SHELL),
        _row(1_010, "damage", 1, BREAKER),
        _row(1_200, "applydebuff", 5, HATCH),  # on any player, 200 ms after: confirmed
        _row(4_900, "applydebuffstack", 5, HATCH),  # before the removal: does not confirm it
        _row(5_000, "removedebuff", 2, SHELL),
        _row(5_010, "damage", 2, BREAKER),
        _row(9_000, "removedebuff", 3, SHELL),
        _row(9_010, "damage", 3, BREAKER),
        _row(9_201, "refreshdebuff", 5, HATCH),  # 201 ms after: too late
    ]
    assert blamed(removed_by(rows, followed_by=[HATCH])) == [(0, 1)]


def test_aura_removed_by_ignores_other_auras_and_non_players():
    rows = [
        _row(1_000, "removedebuff", 1, 999),  # not the mechanic's aura
        _row(1_000, "damage", 1, BREAKER),
        _row(2_000, "removedebuff", BOSS, SHELL),  # not a player
        _row(2_000, "damage", BOSS, BREAKER),
        _row(3_000, "removebuff", 2, SHELL),  # a buff removal counts like a debuff's
        _row(3_000, "damage", 2, BREAKER),
    ]
    assert blamed(removed_by(rows)) == [(4, 2)]


def _swing(t, target, src=11, inst=None):
    """An NPC melee swing from the Threat data."""
    return {
        "t_ms": t,
        "type": "cast",
        "source_id": src,
        "source_instance": inst,
        "target_id": target,
        "ability_id": 1,
        "data_type": "Threat",
    }


def _taunt(t, player, npc=11, inst=None):
    """A taunt debuff landing on an NPC, from the Threat data."""
    return {
        "t_ms": t,
        "type": "applydebuff",
        "source_id": player,
        "target_id": npc,
        "target_instance": inst,
        "ability_id": 9,
        "data_type": "Threat",
    }


def test_hits_on_non_tank():
    rows = [
        _swing(0, 1, inst=1),  # two adds sharing actor ID 11: instance 1 tanked by player 1,
        _swing(500, 5, inst=2),  # instance 2 by player 5
        {**hit(1_000, 1), "source_id": 11, "source_instance": 1},  # its own tank: fine
        {**hit(1_000, 5), "source_id": 11, "source_instance": 1},  # the other add's tank: failure
        {**hit(1_000, 2), "source_id": 11, "source_instance": 1},  # failure
        {**hit(2_000, 2), "source_id": 11, "source_instance": 1},  # same player, same cluster: no second failure
        {**hit(2_000, 3), "source_id": BOSS},  # the boss has no aggro holder: failure
        _swing(9_000, 4, inst=1),
        {**hit(20_000, 4), "source_id": 11, "source_instance": 1},  # holder's last swing 11 s ago: failure
        _taunt(29_000, 3, inst=1),
        {**hit(30_000, 3), "source_id": 11, "source_instance": 1},  # taunted it a second ago: fine
    ]
    a = run(rows, enc_with([mech({"rule": "hits_on_non_tank", "ms": 10_000}, window_ms=1_000)]))
    assert blamed(a) == [(3, 5), (4, 2), (6, 3), (8, 4)]


DEVASTATION, BLAST = 300, 100  # the boss's targeted cast and the hit that follows it


def _targeted(t, target, src=BOSS, ability=DEVASTATION):
    return {"t_ms": t, "type": "cast", "source_id": src, "target_id": target, "ability_id": ability}


def non_target(rows, ms=5_000):
    rule = {"rule": "hits_on_non_target", "ms": ms}
    m = {**mech(rule, window_ms=1_000), "ability_ids": [BLAST, DEVASTATION]}
    return blamed(run(rows, enc_with([m])))


def test_hits_on_non_target_spares_the_casts_target():
    rows = [
        _swing(0, 1, src=BOSS),  # player 1 tanks the boss ...
        {"t_ms": 500, "type": "begincast", "source_id": BOSS, "ability_id": DEVASTATION},  # no target logged
        _taunt(2_000, 2, npc=BOSS),  # ... player 2 taunts during the cast and holds the boss at the impact
        _targeted(4_000, 1),  # the cast completes on its original target
        hit(4_300, 1),  # the cast's target: fine, though no longer the aggro holder
        hit(4_300, 3),  # too close: failure
        hit(4_800, 3),  # same player, same cluster: judged once
        hit(4_300, 2),  # the taunting tank stood in it too: failure
    ]
    assert non_target(rows) == [(5, 3), (7, 2)]


def test_hits_on_non_target_uses_the_latest_cast_in_the_window():
    rows = [
        _targeted(0, 2),  # an older cast, outside the 5 s window of the second impact
        hit(300, 1),  # the first impact: player 2 was the target, so player 1 fails
        _targeted(10_000, 1),
        _targeted(9_000, 3, src=1),  # a friendly cast of the same ID never counts
        hit(10_300, 1),
        hit(10_300, 2),
    ]
    assert non_target(rows) == [(1, 1), (5, 2)]


def test_hits_on_non_target_without_a_cast_is_not_judged():
    rows = [
        _targeted(0, 1),  # 9.7 s before the impact, outside the window
        {**_targeted(9_000, None), "target_id": None},  # a targetless cast names no one
        hit(9_700, 1),
        hit(9_700, 2),
    ]
    assert non_target(rows) == []


def test_per_cluster_blames_nobody():
    rule = {"rule": "per_cluster", "blame": {"by": "nobody"}}
    rows = [hit(0, 1), hit(100, 2), hit(1_900, 3), hit(9_000, 4)]
    a = run(rows, enc_with([mech(rule, window_ms=2_000, kind="debuff")]))
    # One failure per occurrence, on its first hit, charged to no one and with no blame context.
    assert blamed(a) == [(0, None), (3, None)]
    assert a.frame["blame_state"].null_count() == a.frame.height


def test_per_cluster_blames_cast_target():
    cast = {"t_ms": 1_000, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 555}
    rows = [
        {**cast, "target_id": 2, "t_ms": 0},  # older cast at a different target
        cast,
        hit(1_400, 3),
        hit(1_400, 4),
        hit(1_800, 5),
        hit(30_000, 3),  # second occurrence, no cast in the 5 s before
    ]
    rule = {"rule": "per_cluster", "blame": {"by": "cast_target", "ability_id": 555, "ms": 5_000}}
    a = run(rows, enc_with([mech(rule, window_ms=2_000)]))
    assert blamed(a) == [(2, 1), (5, None)]
    assert a.frame.filter(pl.col("is_failure"))["cluster_id"].to_list() == [1, 2]


def test_per_cluster_blames_aggro_holder():
    rows = [
        _swing(0, 1),
        _swing(2_000, 2),  # the add (game ID 2) swung at player 2 ...
        _taunt(3_000, 3),  # ... then player 3 taunted it and never reached melee
        _swing(3_500, 4, src=BOSS),  # a different NPC
        {**hit(4_000, 5, ability=1), "source_id": 11},  # a melee damage hit is not aggro evidence
        hit(5_000, 4),
        hit(5_000, 5),
    ]
    rule = {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 2, "ms": 30_000}}
    a = run(rows, enc_with([mech(rule, ability=100)]))
    assert blamed(a) == [(5, 3)]


def test_per_cluster_aggro_holder_outside_lookback_or_after_death():
    rule = {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 2, "ms": 5_000}}
    old = [_swing(0, 1), hit(10_000, 4)]  # last swing 10 s before, lookback 5 s
    assert blamed(run(old, enc_with([mech(rule)]))) == [(1, None)]
    died = [_swing(0, 1), {"t_ms": 500, "type": "death", "target_id": 11, "data_type": "Threat"}, hit(1_000, 4)]
    assert blamed(run(died, enc_with([mech(rule)]))) == [(2, None)]


def test_per_cluster_without_a_match_still_fails():
    rule = {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 2}}
    a = run([hit(0, 1), hit(10, 2)], enc_with([mech(rule)]))
    assert blamed(a) == [(0, None)]


# ===========================================================================
# Blame context (where the blamed player was at the hit)
# ===========================================================================

NPC_AT_ORIGIN = (0, 11, 0, 0)  # the add (actor 11, game ID 2) samples its spot on its swing at t=0


def holder_rule(reach=10.0):
    blame = {"by": "aggro_holder", "npc_game_id": 2, "ms": 30_000}
    if reach is not None:
        blame["reach_yd"] = reach
    return {"rule": "per_cluster", "blame": blame}


def context(rows, positions, rule=None, **pull_kw):
    """(blame_state, blame_dist_yd, blame_pos_age_ms) of every row that has a blame_state."""
    enc = enc_with([mech(rule or holder_rule())])
    a = annotate(make_pull(**pull_kw), make_events(rows), enc, ACTORS, positions=make_positions(positions))
    rows_with = a.frame.filter(pl.col("blame_state").is_not_null())
    return [(s, None if d is None else round(d, 1), age) for s, d, age in rows_with.select(
        "blame_state", "blame_dist_yd", "blame_pos_age_ms"
    ).rows()]  # fmt: skip


HELD = [_swing(0, 1), hit(5_000, 4), hit(5_000, 1)]  # player 1 holds the add; the raid hit lands at 5 s


def test_blame_state_beyond_reach():
    assert context(HELD, [NPC_AT_ORIGIN, (4_900, 1, 1_500, 0)]) == [("beyond_reach", 15.0, 100)]


def test_blame_state_in_reach():
    assert context(HELD, [NPC_AT_ORIGIN, (5_000, 1, 300, 400)]) == [("in_reach", 5.0, 0)]


def test_blame_context_keeps_the_blamed_players_sample():
    enc = enc_with([mech(holder_rule())])
    positions = make_positions([NPC_AT_ORIGIN, (4_900, 1, 1_500, 0, None, 3), (4_950, 1, 1_400, 0, None, 3)])
    positions = positions.with_columns(pl.lit(3, dtype=pl.Int32).alias("map_id"))  # the add on map 3 too
    a = annotate(make_pull(), make_events(HELD), enc, ACTORS, positions=positions)
    cols = ("blamed_id", "blame_dist_yd", "blame_pos_age_ms", "blame_x", "blame_y", "blame_map_id")
    got = a.frame.filter(pl.col("blame_state").is_not_null()).select(cols).rows()
    assert [(b, round(d, 1), *rest) for b, d, *rest in got] == [(1, 14.0, 50, 1_400, 0, 3)]


def test_blame_state_alive_without_reach():
    assert context(HELD, [NPC_AT_ORIGIN, (4_900, 1, 1_500, 0)], holder_rule(None)) == [("alive", 15.0, 100)]


def test_blame_state_dead():
    died = [*HELD[:1], {"t_ms": 4_000, "type": "death", "source_id": BOSS, "target_id": 1}, *HELD[1:]]
    assert context(died, [NPC_AT_ORIGIN, (3_900, 1, 100, 0)]) == [("dead", None, None)]


def test_blame_state_resurrected_holder_is_alive():
    death = {"t_ms": 2_000, "type": "death", "source_id": BOSS, "target_id": 1}
    rez = {"t_ms": 3_000, "type": "resurrect", "source_id": 2, "target_id": 1, "data_type": "Casts"}
    own_cast = {"t_ms": 3_000, "type": "cast", "source_id": 1, "ability_id": 77}
    positions = [NPC_AT_ORIGIN, (4_900, 1, 1_500, 0)]
    for since in (rez, own_cast):
        assert context([HELD[0], death, since, *HELD[1:]], positions) == [("beyond_reach", 15.0, 100)]
    # A death after the rez counts again.
    again = {**death, "t_ms": 4_000}
    assert context([HELD[0], death, rez, again, *HELD[1:]], positions) == [("dead", None, None)]


def test_blame_state_dead_through_casts_that_show_no_life():
    death = {"t_ms": 2_000, "type": "death", "source_id": BOSS, "target_id": 1}
    souls = {"t_ms": 3_000, "type": "cast", "source_id": 1, "ability_id": 209693}
    dying = {"t_ms": 2_033, "type": "cast", "source_id": 1, "ability_id": 77}
    for row in (souls, dying):
        assert context([HELD[0], death, row, *HELD[1:]], [NPC_AT_ORIGIN]) == [("dead", None, None)]


def test_blame_state_no_position():
    stale = [NPC_AT_ORIGIN, (3_499, 1, 1_500, 0)]  # 1,501 ms old at the hit
    assert context(HELD, stale) == [("no_position", None, None)]
    assert context(HELD, [(4_900, 1, 1_500, 0)]) == [("no_position", None, None)]  # the NPC was never sampled
    other_map = [(0, 11, 0, 0, None, 2), (4_900, 1, 1_500, 0)]
    assert context(HELD, other_map) == [("no_position", None, None)]


def test_blame_state_npc_that_moved_to_another_map_is_not_measured_from_its_old_spot():
    # The add stood at the origin on map 1, then was sampled on map 2; the player is still on map 1.
    moved = [NPC_AT_ORIGIN, (3_000, 11, 200, 0, None, 2), (4_900, 1, 1_500, 0)]
    assert context(HELD, moved) == [("no_position", None, None)]
    # Back on map 1 later: measured from there.
    back = [*moved, (4_000, 11, 300, 0)]
    assert context(HELD, back) == [("beyond_reach", 12.0, 100)]


def test_blame_state_measures_from_the_npc_on_the_players_map():
    # Two units of the add: instance 1 on the player's map, instance 2 sampled later on another map.
    split = [(0, 11, 0, 0, 1, 1), (4_000, 11, 1_400, 0, 2, 2), (4_900, 1, 1_500, 0)]
    assert context(HELD, split) == [("beyond_reach", 15.0, 100)]
    # The player on map 2 is measured from instance 2.
    there = [(0, 11, 0, 0, 1, 1), (4_000, 11, 1_400, 0, 2, 2), (4_900, 1, 1_500, 0, None, 2)]
    assert context(HELD, there) == [("in_reach", 1.0, 100)]


def test_blame_state_no_holder():
    assert context(HELD[1:], [NPC_AT_ORIGIN, (4_900, 1, 1_500, 0)]) == [("no_holder", None, None)]


def test_blame_state_cast_target_measures_from_the_caster():
    cast = {"t_ms": 4_000, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 555}
    rule = {"rule": "per_cluster", "blame": {"by": "cast_target", "ability_id": 555, "ms": 5_000, "reach_yd": 10}}
    positions = [(4_000, BOSS, 1_000, 0), (0, 11, 4_000, 0), (5_000, 1, 1_000, 1_200)]
    assert context([cast, hit(5_000, 1)], positions, rule) == [("beyond_reach", 12.0, 0)]


def test_blame_context_only_on_per_cluster_failure_rows():
    rows = [*HELD, hit(5_500, 2), hit(9_000, 3, ability=200)]
    enc = enc_with([mech(holder_rule()), mech({"rule": "any_hit"}, mid="other", ability=200)])
    a = annotate(make_pull(), make_events(rows), enc, ACTORS, positions=make_positions([NPC_AT_ORIGIN]))
    assert col(a, "blame_state") == [None, "no_position", None, None, None]
    assert a.frame["blame_dist_yd"].null_count() == a.frame.height


def test_annotate_without_positions_marks_living_players_no_position():
    a = annotate(make_pull(), make_events(HELD), enc_with([mech(holder_rule())]), ACTORS)
    assert col(a, "blame_state") == [None, "no_position", None]


# ===========================================================================
# Damage windows
# ===========================================================================


def test_damage_window_occurrences_on_hits_only():
    window = {"id": "w", "name": "W", "ability_ids": [300], "cluster_window_ms": 2000}
    rows = [
        {"t_ms": 0, "type": "cast", "source_id": BOSS, "ability_id": 300},
        hit(1000, 1, 300),
        hit(1000, 2, 300),
        hit(10_000, 1, 300),
    ]
    a = run(rows, enc_with(windows=[window]))
    assert col(a, "window_id") == [None, "w", "w", "w"]
    assert col(a, "window_occurrence") == [None, 1, 1, 2]
    assert col(a, "mechanic_id") == [None] * 4


def _burn(**kw):
    return {"id": "b", "name": "B", "stakes": "optimal", "ability_ids": [300], "cluster_window_ms": 5000, **kw}


def test_burn_window_markers_are_player_hits_and_enemy_casts():
    rows = [
        {"t_ms": 0, "type": "begincast", "source_id": BOSS, "ability_id": 300},  # not a marker
        {"t_ms": 1000, "type": "cast", "source_id": BOSS, "ability_id": 300},
        hit(3000, 1, 300),
        {"t_ms": 4000, "type": "cast", "source_id": 1, "ability_id": 300},  # a friendly cast never marks
        {"t_ms": 4500, "type": "damage", "source_id": 1, "target_id": BOSS, "ability_id": 300},  # nor damage to it
        hit(7000, 2, 300),  # 4 s gap: same occurrence
        hit(12_001, 1, 300),  # 5,001 ms gap: a new one
    ]
    a = run(rows, enc_with(burns=[_burn()]))
    assert col(a, "burn_id") == [None, "b", "b", None, None, "b", "b"]
    assert col(a, "burn_occurrence") == [None, 1, 1, None, None, 1, 2]
    assert col(a, "window_id") == [None] * 7


def test_burn_and_damage_windows_tag_one_ability_apart():
    window = {"id": "w", "name": "W", "ability_ids": [300], "cluster_window_ms": 500}
    a = run([hit(0, 1, 300), hit(1000, 1, 300)], enc_with(windows=[window], burns=[_burn()]))
    assert col(a, "window_occurrence") == [1, 2]
    assert col(a, "burn_occurrence") == [1, 1]


def test_burn_window_phases_keep_only_markers_in_them():
    phases = [{"id": "p2", "name": "P2", "start": {"trigger": "time", "t_ms": 10_000}}]
    rows = [hit(1000, 1, 300), hit(11_000, 1, 300), hit(12_000, 2, 300)]
    a = run(rows, enc_with(phases=phases, burns=[_burn(phases=["p2"])]))
    assert col(a, "burn_id") == [None, "b", "b"]
    assert col(a, "burn_occurrence") == [None, 1, 1]


def aura(t, typ, target, ability=700, inst=None):
    return {
        "t_ms": t,
        "type": typ,
        "source_id": target,
        "target_id": target,
        "ability_id": ability,
        "target_instance": inst,
    }


def _aura_burn(**kw):
    return {"id": "a", "name": "A", "stakes": "critical", "aura_ids": [700], "cluster_window_ms": 2000, **kw}


def _spans(a, enc):
    return [(b.burn_id, b.occurrence, b.start_ms, b.end_ms) for b in burn_spans(a, enc, ACTORS)]


def test_aura_burn_window_spans_apply_to_remove():
    rows = [
        aura(5000, "applybuff", BOSS),
        hit(6000, 1, 300),  # not an aura row: untagged
        aura(7000, "refreshbuff", BOSS),
        aura(9000, "removebuff", BOSS),
        aura(20_000, "applybuff", BOSS),
        aura(25_000, "removebuff", BOSS),
    ]
    enc = enc_with(burns=[_aura_burn()])
    a = run(rows, enc)
    assert col(a, "burn_id") == ["a", None, "a", "a", "a", "a"]
    assert col(a, "burn_occurrence") == [1, None, 1, 1, 2, 2]
    assert _spans(a, enc) == [("a", 1, 5000, 9000), ("a", 2, 20_000, 25_000)]


def test_aura_burn_window_open_ends_reach_the_pull_edges():
    # A remove with no apply before it: up before the pull. An apply never removed: up until the pull ends.
    rows = [aura(3000, "removebuff", BOSS), aura(40_000, "applybuff", BOSS), aura(45_000, "applybuffstack", BOSS)]
    enc = enc_with(burns=[_aura_burn()])
    a = run(rows, enc)
    assert col(a, "burn_occurrence") == [1, 2, 2]
    assert _spans(a, enc) == [("a", 1, 0, 3000), ("a", 2, 40_000, 60_000)]


def test_aura_burn_window_repeated_remove_adds_nothing():
    rows = [aura(1000, "applybuff", BOSS), aura(2000, "removebuff", BOSS), aura(9000, "removebuff", BOSS)]
    enc = enc_with(burns=[_aura_burn()])
    a = run(rows, enc)
    assert col(a, "burn_occurrence") == [1, 1, None]
    assert _spans(a, enc) == [("a", 1, 1000, 2000)]


def test_aura_spans_merge_across_holders_within_the_cluster_window():
    # Debuffs on players count too; spans 2 s apart or closer merge, whoever holds them.
    rows = [
        aura(1000, "applydebuff", 1),
        aura(2000, "applydebuff", 2),
        aura(4000, "removedebuff", 1),
        aura(6000, "removedebuff", 2),
        aura(8000, "applydebuff", 3),  # 2 s after the last end: same occurrence
        aura(9000, "removedebuff", 3),
        aura(11_001, "applydebuff", 1),  # 2,001 ms: a new one
        aura(12_000, "removedebuffstack", 1),  # a stack removed: still up
        aura(13_000, "removedebuff", 1),
    ]
    enc = enc_with(burns=[_aura_burn()])
    a = run(rows, enc)
    assert col(a, "burn_occurrence") == [1, 1, 1, 1, 1, 1, 2, 2, 2]
    assert _spans(a, enc) == [("a", 1, 1000, 9000), ("a", 2, 11_001, 13_000)]


def test_aura_spans_pair_by_instance():
    rows = [
        aura(1000, "applybuff", 11, inst=1),
        aura(2000, "applybuff", 11, inst=2),
        aura(3000, "removebuff", 11, inst=1),  # instance 2 stays up
    ]
    enc = enc_with(burns=[_aura_burn()])
    assert _spans(run(rows, enc), enc) == [("a", 1, 1000, 60_000)]


def test_aura_burn_window_npc_game_id_limits_holders():
    rows = [aura(1000, "applybuff", 11), aura(2000, "removebuff", 11), aura(10_000, "applybuff", BOSS)]
    enc = enc_with(burns=[_aura_burn(npc_game_id=1)])  # the boss's game ID, not the add's
    a = run(rows, enc)
    assert col(a, "burn_occurrence") == [None, None, 1]
    assert _spans(a, enc) == [("a", 1, 10_000, 60_000)]


def test_aura_burn_window_phases_keep_spans_starting_in_them():
    phases = [{"id": "p2", "name": "P2", "start": {"trigger": "time", "t_ms": 10_000}}]
    rows = [
        aura(5000, "applybuff", BOSS),  # starts in p1: dropped, though it ends in p2
        aura(12_000, "removebuff", BOSS),
        aura(20_000, "applybuff", BOSS),
        aura(22_000, "removebuff", BOSS),
    ]
    enc = enc_with(phases=phases, burns=[_aura_burn(phases=["p2"])])
    a = run(rows, enc)
    assert col(a, "burn_occurrence") == [None, None, 1, 1]
    assert _spans(a, enc) == [("a", 1, 20_000, 22_000)]


def test_burn_window_with_abilities_and_auras_merges_both():
    rows = [
        {"t_ms": 1000, "type": "cast", "source_id": BOSS, "ability_id": 300},
        aura(2000, "applybuff", BOSS),
        aura(8000, "removebuff", BOSS),
        hit(9500, 1, 300),  # 1.5 s after the aura ends: same occurrence
        hit(30_000, 1, 300),
    ]
    enc = enc_with(burns=[_aura_burn(ability_ids=[300])])
    a = run(rows, enc)
    assert col(a, "burn_id") == ["a"] * 5
    assert col(a, "burn_occurrence") == [1, 1, 1, 1, 2]
    assert _spans(a, enc) == [("a", 1, 1000, 9500), ("a", 2, 30_000, 30_000)]


def test_aura_and_ability_burn_windows_tag_side_by_side():
    rows = [aura(1000, "applybuff", BOSS), hit(1500, 1, 300), aura(3000, "removebuff", BOSS)]
    enc = enc_with(burns=[_burn(), _aura_burn()])
    a = run(rows, enc)
    assert col(a, "burn_id") == ["a", "b", "a"]
    assert col(a, "burn_occurrence") == [1, 1, 1]
    assert _spans(a, enc) == [("a", 1, 1000, 3000), ("b", 1, 1500, 1500)]


# ===========================================================================
# Cutoff
# ===========================================================================


def _death(t, target):
    return {"t_ms": t, "type": "death", "source_id": BOSS, "target_id": target}


def test_cutoff_on_wipe_is_nth_player_death():
    rows = [_death(5_000, 1), _death(6_000, 99), _death(7_000, 2), _death(9_000, 3), _death(12_000, 4)]
    a = run(rows, enc_with())  # 5 players, fraction 0.5 -> 3rd death; actor 99 is not a player
    assert a.cutoff_ms == 9_000


def test_cutoff_needs_enough_deaths():
    assert run([_death(5_000, 1), _death(6_000, 2)], enc_with()).cutoff_ms is None


def test_no_cutoff_on_kill():
    rows = [_death(1, 1), _death(2, 2), _death(3, 3)]
    assert run(rows, enc_with(), kill=True).cutoff_ms is None


def test_cutoff_fraction():
    rows = [_death(1_000, 1), _death(2_000, 2)]
    a = annotate(make_pull(), make_events(rows), None, ACTORS, cutoff_fraction=0.2)
    assert a.cutoff_ms == 1_000


# ===========================================================================
# No encounter file
# ===========================================================================


def test_without_encounter_file():
    rows = [hit(0, 1), _death(1_000, 1), _death(2_000, 2), _death(3_000, 3)]
    a = annotate(make_pull(), make_events(rows), None, ACTORS)
    assert a.phases == []
    assert a.encfile_hash == "none"
    assert a.unmatched_phase is None
    for name in ANNOTATION_COLUMNS:
        if name != "is_failure":
            assert a.frame[name].null_count() == a.frame.height
    assert not a.frame["is_failure"].any()
    assert a.cutoff_ms == 3_000


# ===========================================================================
# SYNTH01 and the cache
# ===========================================================================


@pytest.mark.parametrize(("fight", "cutoff"), [(1, 41_000), (2, None)])
def test_synth(synth_ingested, synth_enc, fight, cutoff):
    a = annotate_pull(f"SYNTH01:{fight}", synth_ingested, synth_enc)
    assert a.cutoff_ms == cutoff
    assert a.unmatched_phase is None
    frame = a.frame
    assert frame.filter(pl.col("t_ms") >= a.phases[1].start_ms)["phase_id"].unique().to_list() == ["p2"]
    missed = frame.filter(pl.col("is_failure") & (pl.col("mechanic_id") == "shadow_bolt"))
    assert missed["t_ms"].to_list() == ([32_000] if fight == 1 else [])
    curse = frame.filter(pl.col("is_failure") & (pl.col("mechanic_id") == "curse"))
    assert curse.height == (1 if fight == 1 else 0)
    occurrences = frame.filter(pl.col("window_id") == "cataclysm")["window_occurrence"].unique().sort()
    assert occurrences.to_list() == [1, 2]


def test_cache_round_trip_and_invalidation(synth_ingested, synth_enc, tmp_path, monkeypatch):
    cache = AnnotationCache(tmp_path / "annotated")
    first = annotate_pull("SYNTH01:1", synth_ingested, synth_enc, cache=cache)
    stem = f"1__{encfile_hash(synth_enc)}"
    assert (tmp_path / "annotated" / "SYNTH01" / f"{stem}.parquet").exists()
    assert not list((tmp_path / "annotated").rglob("*.tmp"))

    def boom(*args, **kwargs):
        raise AssertionError("cache miss")

    monkeypatch.setattr(annotate_mod, "annotate", boom)
    second = annotate_pull("SYNTH01:1", synth_ingested, synth_enc, cache=cache)
    assert second.frame.equals(first.frame)
    assert second.phases == first.phases
    assert second.cutoff_ms == first.cutoff_ms

    # A different cutoff fraction, events_hash or positions_hash is a miss.
    with pytest.raises(AssertionError, match="cache miss"):
        annotate_pull("SYNTH01:1", synth_ingested, synth_enc, cache=cache, cutoff_fraction=0.4)
    ev_hash = synth_ingested.events_hash("SYNTH01:1")
    pos_hash = synth_ingested.positions_hash("SYNTH01:1")
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash=pos_hash) is not None
    assert cache.get(first.pull, first.encfile_hash, "other-hash", 0.5, positions_hash=pos_hash) is None
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash="other-hash") is None
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash=None) is None


def test_cache_misses_after_annotation_version_change(synth_ingested, synth_enc, tmp_path, monkeypatch):
    cache = AnnotationCache(tmp_path / "annotated")
    first = annotate_pull("SYNTH01:1", synth_ingested, synth_enc, cache=cache)
    ev_hash = synth_ingested.events_hash("SYNTH01:1")
    pos_hash = synth_ingested.positions_hash("SYNTH01:1")
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash=pos_hash) is not None
    monkeypatch.setattr(annotate_mod, "ANNOTATION_VERSION", annotate_mod.ANNOTATION_VERSION + 1)
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash=pos_hash) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("start_ms", 1),
        ("end_ms", 1),
        ("duration_ms", 1),
        ("kill", True),
        ("phase_transitions", [(1, 5)]),
        ("friendly_player_ids", [901]),
    ],
)
def test_cache_misses_when_pull_metadata_changes(synth_ingested, synth_enc, tmp_path, field, value):
    cache = AnnotationCache(tmp_path / "annotated")
    first = annotate_pull("SYNTH01:1", synth_ingested, synth_enc, cache=cache)
    ev_hash = synth_ingested.events_hash("SYNTH01:1")
    pos_hash = synth_ingested.positions_hash("SYNTH01:1")
    assert cache.get(first.pull, first.encfile_hash, ev_hash, 0.5, positions_hash=pos_hash) is not None
    changed = first.pull.model_copy(update={field: value})
    assert getattr(changed, field) != getattr(first.pull, field)
    assert cache.get(changed, first.encfile_hash, ev_hash, 0.5, positions_hash=pos_hash) is None


def test_annotate_pull_unknown_pull(synth_ingested, synth_enc):
    with pytest.raises(KeyError, match="SYNTH01:99"):
        annotate_pull("SYNTH01:99", synth_ingested, synth_enc)
