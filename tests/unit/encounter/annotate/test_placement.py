"""
tests/unit/encounter/annotate/test_placement.py

Position-based failure rules: a hit rule's ``range`` (from an NPC or from another aura carrier, placed or not) and
``per_cluster`` blame ``by: nearest_carrier``, through ``annotate``.
"""

from __future__ import annotations

import polars as pl
from helpers.encounter.events import BOSS, make_actors, make_events, make_positions, make_pull

from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import parse_encounter

ACTORS = make_actors()  # players 1-5; the boss (actor 10, game ID 1); the add (actor 11, game ID 2)
ADD = 11
AURA = 900_777


P1 = {"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}}


def enc_with(failure, *, ability=900_100, window_ms=1_000, phases=(P1,)):
    mech = {
        "id": "m",
        "name": "m",
        "description": "Test mechanic.",
        "ability_ids": [ability],
        "kind": "avoidable",
        "cluster_window_ms": window_ms,
        "failure": failure,
        "difficulties": ["heroic"],
    }
    return parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": list(phases),
            "mechanics": [mech],
        }
    )


def hit(t, target, *, source=BOSS, instance=None, ability=900_100):
    return {
        "t_ms": t,
        "type": "damage",
        "source_id": source,
        "source_instance": instance,
        "target_id": target,
        "ability_id": ability,
        "amount": 1_000,
    }


def aura(t, typ, target):
    return {"t_ms": t, "type": typ, "source_id": BOSS, "target_id": target, "ability_id": AURA, "data_type": "Debuffs"}


def annotated(rows, failure, positions, **kw):
    table = None if positions is None else make_positions(positions)
    return annotate(make_pull(), make_events(rows), enc_with(failure, **kw), ACTORS, positions=table)


def failures(a):
    """(seq, blamed_id) of every failure row."""
    return a.frame.filter(pl.col("is_failure")).select("seq", "blamed_id").rows()


def ranges(a):
    """(seq, range_state, range_dist_yd) of every row that has a range_state."""
    rows = a.frame.filter(pl.col("range_state").is_not_null()).select("seq", "range_state", "range_dist_yd").rows()
    return [(seq, state, None if d is None else round(d, 1)) for seq, state, d in rows]


def contexts(a):
    """(seq, blamed_id, blame_state, blame_dist_yd, blame_pos_age_ms) of every failure row."""
    rows = a.frame.filter(pl.col("is_failure")).select(
        "seq", "blamed_id", "blame_state", "blame_dist_yd", "blame_pos_age_ms"
    )
    return [(s, b, st, None if d is None else round(d, 1), age) for s, b, st, d, age in rows.rows()]


# ===========================================================================
# Hit range from an NPC
# ===========================================================================

ADD_AT_ORIGIN = (0, ADD, 0, 0)  # the add samples its spot at t=0
NEAR_AND_FAR = [ADD_AT_ORIGIN, (5_000, 1, 500, 0), (5_000, 2, 1_500, 0)]  # player 1 at 5 yd, player 2 at 15 yd


def npc_range(**side):
    return {"rule": "any_hit", "range": {"npc_game_id": 2, **side}}


def test_range_within_judges_only_the_hits_inside():
    a = annotated([hit(5_000, 1), hit(5_000, 2)], npc_range(within_yd=10), NEAR_AND_FAR)
    assert failures(a) == [(0, 1)]
    assert ranges(a) == [(0, "within", 5.0), (1, "beyond", 15.0)]


def test_range_beyond_judges_only_the_hits_outside():
    a = annotated([hit(5_000, 1), hit(5_000, 2)], npc_range(beyond_yd=10), NEAR_AND_FAR)
    assert failures(a) == [(1, 2)]
    assert ranges(a) == [(0, "within", 5.0), (1, "beyond", 15.0)]


def test_range_limit_is_inclusive_within():
    a = annotated([hit(5_000, 1)], npc_range(within_yd=5), NEAR_AND_FAR)
    assert failures(a) == [(0, 1)]
    a = annotated([hit(5_000, 1)], npc_range(beyond_yd=5), NEAR_AND_FAR)
    assert failures(a) == []


def test_range_unplaced_hits_are_not_judged():
    rows = [hit(5_000, 1), hit(5_000, 2), hit(5_000, 3)]
    positions = [
        ADD_AT_ORIGIN,
        (3_999, 1, 500, 0),  # 1,001 ms old at the hit: too old
        (5_000, 2, 1_500, 0, None, 2),  # on another map from the add
        # player 3 has no sample at all
    ]
    for side in ({"within_yd": 100}, {"beyond_yd": 0}):
        a = annotated(rows, npc_range(**side), positions)
        assert failures(a) == []
        assert ranges(a) == [(0, "unplaced", None), (1, "unplaced", None), (2, "unplaced", None)]


def test_range_without_a_position_table_places_nothing():
    a = annotated([hit(5_000, 1)], npc_range(within_yd=10), None)
    assert failures(a) == []
    assert ranges(a) == [(0, "unplaced", None)]


def test_range_player_sample_age_limit_is_inclusive():
    a = annotated([hit(5_000, 1)], npc_range(within_yd=10), [ADD_AT_ORIGIN, (4_000, 1, 500, 0)])
    assert ranges(a) == [(0, "within", 5.0)]


def test_range_measures_from_the_hits_own_source_unit():
    # Two units of the add: instance 1 at the origin, instance 2 at 20 yd; player 1 stands at 5 yd from the first.
    positions = [(0, ADD, 0, 0, 1), (0, ADD, 2_000, 0, 2), (5_000, 1, 500, 0)]
    rows = [hit(5_000, 1, source=ADD, instance=2), hit(9_000, 1, source=ADD, instance=1), hit(13_000, 1)]
    positions += [(9_000, 1, 500, 0), (13_000, 1, 500, 0)]
    a = annotated(rows, npc_range(within_yd=10), positions)
    # From its own unit when the add hit; from the nearest unit when someone else did.
    assert ranges(a) == [(0, "beyond", 15.0), (1, "within", 5.0), (2, "within", 5.0)]


def test_range_skips_npc_units_on_another_map():
    positions = [(0, ADD, 0, 0, 1, 2), (0, ADD, 1_000, 0, 2), (5_000, 1, 500, 0)]
    a = annotated([hit(5_000, 1)], npc_range(within_yd=10), positions)
    assert ranges(a) == [(0, "within", 5.0)]  # instance 2, the one on the player's map


def test_range_npc_max_age():
    stale = [ADD_AT_ORIGIN, (6_000, 1, 500, 0)]  # the add's sample is 6 s old at the hit
    assert ranges(annotated([hit(6_000, 1)], npc_range(within_yd=10), stale)) == [(0, "within", 5.0)]
    limited = npc_range(within_yd=10)
    limited["range"]["npc_max_age_ms"] = 5_000
    assert ranges(annotated([hit(6_000, 1)], limited, stale)) == [(0, "unplaced", None)]


def test_range_filters_hits_before_the_rule_counts_them():
    # Player 1 is hit twice in one cluster: first outside, then inside. Only the inside hit counts.
    rows = [hit(5_000, 1), hit(5_500, 1)]
    positions = [ADD_AT_ORIGIN, (5_000, 1, 1_500, 0), (5_500, 1, 500, 0)]
    rule = {"rule": "hits_per_cluster_gt", "value": 0, "range": {"npc_game_id": 2, "within_yd": 10}}
    assert failures(annotated(rows, rule, positions)) == [(1, 1)]
    rule["value"] = 1  # one counted hit is not more than one
    assert failures(annotated(rows, rule, positions)) == []


def test_range_marks_only_the_ranged_mechanics_hits():
    a = annotated([hit(5_000, 1), hit(5_000, 2, ability=900_999)], npc_range(within_yd=10), NEAR_AND_FAR)
    assert ranges(a) == [(0, "within", 5.0)]


# ===========================================================================
# Hit range from aura carriers
# ===========================================================================


def carrier_range(within_yd=3):
    return {"rule": "hit_without_aura", "aura_ids": [AURA], "range": {"aura_ids": [AURA], "within_yd": within_yd}}


def test_carrier_range_measures_from_the_nearest_other_carrier():
    rows = [aura(0, "applydebuff", 3), aura(0, "applydebuff", 4), hit(5_000, 1), hit(5_000, 2), hit(5_000, 3)]
    positions = [(5_000, 3, 0, 0), (5_000, 4, 2_000, 0), (5_000, 1, 200, 0), (5_000, 2, 1_000, 0)]
    a = annotated(rows, carrier_range(), positions)
    # Player 3 (a carrier) is measured from carrier 4, the only other one.
    assert ranges(a) == [(2, "within", 2.0), (3, "beyond", 10.0), (4, "beyond", 20.0)]
    assert failures(a) == [(2, 1)]


def test_carrier_range_counts_a_carrier_shortly_after_the_remove():
    positions = [(5_000, 3, 0, 0), (5_000, 1, 200, 0)]
    for removed, state in ((3_500, "within"), (3_499, "unplaced")):  # CARRIER_GRACE_MS is 1,500
        rows = [aura(0, "applydebuff", 3), aura(removed, "removedebuff", 3), hit(5_000, 1)]
        assert [r[1] for r in ranges(annotated(rows, carrier_range(), positions))] == [state]


def test_carrier_range_without_carriers_is_unplaced():
    a = annotated([hit(5_000, 1)], carrier_range(), [(5_000, 1, 200, 0)])
    assert ranges(a) == [(0, "unplaced", None)]


# ===========================================================================
# Blame: nearest carrier
# ===========================================================================


def nearest(max_yd=5):
    return {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [AURA], "max_yd": max_yd}}


CARRIERS = [aura(0, "applydebuff", 3), aura(0, "applydebuff", 4)]


def test_nearest_carrier_blames_the_carrier_nearest_the_victim():
    rows = [*CARRIERS, hit(5_000, 1), hit(5_000, 2)]
    positions = [(5_000, 1, 0, 0), (4_800, 3, 400, 0), (4_900, 4, 0, 200)]
    assert contexts(annotated(rows, nearest(), positions)) == [(2, 4, "alive", 2.0, 100)]


def test_nearest_carrier_takes_the_first_victim_without_the_aura():
    # The occurrence first hits carrier 3, then player 1; player 1 is the reference, and carrier 4 stands nearer.
    rows = [*CARRIERS, hit(5_000, 3), hit(5_100, 1)]
    positions = [(5_000, 3, 0, 0), (5_100, 3, 0, 0), (5_100, 1, 400, 0), (5_100, 4, 500, 0)]
    assert contexts(annotated(rows, nearest(), positions)) == [(2, 4, "alive", 1.0, 0)]


def test_nearest_carrier_with_only_carriers_hit_charges_the_first_at_zero():
    rows = [*CARRIERS, hit(5_000, 3), hit(5_000, 4)]
    positions = [(5_000, 3, 0, 0), (5_000, 4, 100, 0)]
    assert contexts(annotated(rows, nearest(), positions)) == [(2, 3, "alive", 0.0, 0)]


def test_nearest_carrier_beyond_max_yd_charges_no_one():
    rows = [*CARRIERS, hit(5_000, 1)]
    positions = [(5_000, 1, 0, 0), (5_000, 3, 600, 0), (5_000, 4, 0, 900)]
    assert contexts(annotated(rows, nearest(5), positions)) == [(2, None, "no_holder", None, None)]


def test_nearest_carrier_without_carriers_charges_no_one():
    a = annotated([hit(5_000, 1)], nearest(), [(5_000, 1, 0, 0)])
    assert contexts(a) == [(0, None, "no_holder", None, None)]


def test_nearest_carrier_no_position():
    rows = [*CARRIERS, hit(5_000, 1)]
    # The victim can't be placed.
    assert contexts(annotated(rows, nearest(), [(5_000, 3, 0, 0)])) == [(2, None, "no_position", None, None)]
    # A carrier can't be placed (too old) and the other is out of range: nobody is charged, and that is unknown.
    positions = [(5_000, 1, 0, 0), (3_000, 3, 100, 0), (5_000, 4, 0, 900)]
    assert contexts(annotated(rows, nearest(), positions)) == [(2, None, "no_position", None, None)]
    # A carrier on another map can't be measured either.
    positions = [(5_000, 1, 0, 0), (5_000, 3, 100, 0, None, 2)]
    assert contexts(annotated(rows, nearest(), positions)) == [(2, None, "no_position", None, None)]


def test_nearest_carrier_skips_a_dead_carrier():
    death = {"t_ms": 4_500, "type": "death", "source_id": BOSS, "target_id": 4}
    rows = [*CARRIERS, death, hit(5_000, 1)]
    positions = [(5_000, 1, 0, 0), (4_400, 4, 100, 0), (5_000, 3, 300, 0)]
    assert contexts(annotated(rows, nearest(), positions)) == [(3, 3, "alive", 3.0, 0)]


def test_nearest_carrier_one_failure_per_occurrence():
    rows = [*CARRIERS, hit(5_000, 1), hit(5_200, 2), hit(20_000, 2)]
    positions = [(5_000, 1, 0, 0), (5_000, 3, 100, 0), (20_000, 2, 0, 0), (20_000, 4, 200, 0)]
    assert failures(annotated(rows, nearest(), positions)) == [(2, 3), (4, 4)]


# ===========================================================================
# Range with the other rule options
# ===========================================================================


def test_range_and_phases_both_apply():
    # Two phases: p2 starts at 10 s. Player 1 is in range in both; only the p2 hit is a failure.
    p2 = {"id": "p2", "name": "P2", "difficulties": ["heroic"], "start": {"trigger": "time", "t_ms": 10_000}}
    enc = enc_with(npc_range(within_yd=10) | {"phases": ["p2"]}, phases=(P1, p2))
    positions = [ADD_AT_ORIGIN, (5_000, 1, 500, 0), (15_000, 1, 500, 0), (15_000, 2, 1_500, 0)]
    rows = [hit(5_000, 1), hit(15_000, 1), hit(15_000, 2)]
    a = annotate(make_pull(), make_events(rows), enc, ACTORS, positions=make_positions(positions))
    assert failures(a) == [(1, 1)]
    assert ranges(a) == [(0, "within", 5.0), (1, "within", 5.0), (2, "beyond", 15.0)]


def test_carrier_range_uses_the_aura_rules_own_tolerances():
    # Carrier 3's aura ended 500 ms before the hit: inside the default 1,500 ms, outside an explicit grace_ms of 0.
    rows = [aura(0, "applydebuff", 3), aura(4_500, "removedebuff", 3), hit(5_000, 1)]
    positions = [(5_000, 3, 0, 0), (5_000, 1, 200, 0)]
    rule = carrier_range()
    assert ranges(annotated(rows, rule, positions)) == [(2, "within", 2.0)]
    assert ranges(annotated(rows, rule | {"grace_ms": 0}, positions)) == [(2, "unplaced", None)]
    assert ranges(annotated(rows, rule | {"grace_ms": 600}, positions)) == [(2, "within", 2.0)]
    # min_age_ms: an aura applied in the hit's own millisecond doesn't make its carrier a reference.
    fresh = [aura(5_000, "applydebuff", 3), hit(5_000, 1)]
    assert ranges(annotated(fresh, rule, positions)) == [(1, "within", 2.0)]
    assert ranges(annotated(fresh, rule | {"min_age_ms": 1}, positions)) == [(1, "unplaced", None)]


def test_nearest_carrier_outside_the_rules_phases_has_no_blame_context():
    p2 = {"id": "p2", "name": "P2", "difficulties": ["heroic"], "start": {"trigger": "time", "t_ms": 10_000}}
    enc = enc_with(nearest() | {"phases": ["p2"]}, phases=(P1, p2))
    rows = [*CARRIERS, hit(5_000, 1), hit(15_000, 1)]
    positions = [(5_000, 1, 0, 0), (5_000, 3, 100, 0), (15_000, 1, 0, 0), (15_000, 4, 200, 0)]
    a = annotate(make_pull(), make_events(rows), enc, ACTORS, positions=make_positions(positions))
    assert contexts(a) == [(3, 4, "alive", 2.0, 0)]
    assert a.frame["blame_state"].drop_nulls().len() == 1


# ===========================================================================
# The sample a placement was measured from
# ===========================================================================


def range_samples(a):
    """(seq, range_pos_age_ms, range_x, range_y, range_map_id) of every row that has a range_state."""
    cols = ("seq", "range_pos_age_ms", "range_x", "range_y", "range_map_id")
    return a.frame.filter(pl.col("range_state").is_not_null()).select(cols).rows()


def blame_samples(a):
    """(seq, blamed_id, blame_pos_age_ms, blame_x, blame_y, blame_map_id) of every failure row."""
    cols = ("seq", "blamed_id", "blame_pos_age_ms", "blame_x", "blame_y", "blame_map_id")
    return a.frame.filter(pl.col("is_failure")).select(cols).rows()


def test_range_keeps_the_hit_players_sample_it_measured():
    # Player 1's sample is 300 ms old at the hit, on map 7 with the add; player 3 can't be placed.
    positions = [(0, ADD, 0, 0, None, 7), (4_700, 1, 300, 400, None, 7), (5_000, 2, 1_500, 0, None, 7)]
    a = annotated([hit(5_000, 1), hit(5_000, 2), hit(5_000, 3)], npc_range(within_yd=10), positions)
    assert ranges(a) == [(0, "within", 5.0), (1, "beyond", 15.0), (2, "unplaced", None)]
    assert range_samples(a) == [(0, 300, 300, 400, 7), (1, 0, 1_500, 0, 7), (2, None, None, None, None)]


def test_nearest_carrier_keeps_the_charged_carriers_sample():
    rows = [*CARRIERS, hit(5_000, 1), hit(20_000, 2)]
    positions = [(5_000, 1, 0, 0), (4_800, 3, 400, 0), (4_900, 4, 0, 200), (20_000, 2, 0, 0)]
    a = annotated(rows, nearest(), positions)
    assert contexts(a) == [(2, 4, "alive", 2.0, 100), (3, None, "no_position", None, None)]  # no carrier sample at 20 s
    assert blame_samples(a) == [(2, 4, 100, 0, 200, 1), (3, None, None, None, None, None)]
