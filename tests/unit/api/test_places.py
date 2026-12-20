"""
tests/unit/api/test_places.py

Where the pull timeline places its markers (``views.Places``), on hand-built pulls: a row by its own sample, a death
by the player's latest sample, and a failure judged by position by annotation's own distance and the charged
player's sample, never measured again.
"""

from __future__ import annotations

from types import SimpleNamespace

import polars as pl
from helpers.encounter.events import BOSS, make_actors, make_events, make_positions, make_pull

from khadbot.api.views import Places
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import parse_encounter
from khadbot.encounter.models import DeathRecord

ACTORS = make_actors()  # players 1-5; the boss (actor 10, game ID 1); the add (actor 11, game ID 2)
ADD = 11
AURA = 900_777
NAMES = {a.actor_id: a.name for a in ACTORS}


def enc_with(failure):
    mech = {
        "id": "m",
        "name": "m",
        "description": "Test mechanic.",
        "ability_ids": [900_100],
        "kind": "avoidable",
        "cluster_window_ms": 1_000,
        "failure": failure,
        "difficulties": ["heroic"],
    }
    phase = {"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}}
    return parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": [phase],
            "mechanics": [mech],
        }
    )


def hit(t, target, **kw):
    return {"t_ms": t, "type": "damage", "source_id": BOSS, "target_id": target, "ability_id": 900_100} | kw


def aura(t, typ, target):
    return {"t_ms": t, "type": typ, "source_id": BOSS, "target_id": target, "ability_id": AURA, "data_type": "Debuffs"}


def places(rows, failure, positions, deaths=()):
    """The annotation and its ``Places``, over a stand-in for the pull's records."""
    table = make_positions(positions)
    enc = enc_with(failure)
    a = annotate(make_pull(), make_events(rows), enc, ACTORS, positions=table)
    r = SimpleNamespace(annotated=a, actors=ACTORS, pull=a.pull, enc=enc, deaths=list(deaths))
    return a, Places(r, table)  # type: ignore[arg-type]  # the fields Places reads


def place(x, y, map_id=1, age=0):
    """The expected place of a sample at WCL ``x``, ``y``: world X is y / 100, world Y is -x / 100."""
    return {"x": y / 100, "y": -x / 100, "uimap_id": map_id, "sample_age_ms": age}


def dump(p):
    return None if p is None else p.model_dump()


def death(actor_id, t_ms):
    return DeathRecord(
        ref=f"ev:TEST:1:death:{t_ms}",
        actor_id=actor_id,
        name=NAMES[actor_id],
        t_ms=t_ms,
        phase_id=None,
        killing_ability_id=None,
        killing_ability_name=None,
        overkill=None,
        time_to_die_ms=None,
        window_damage=0,
        window_healing=None,
        top_hits=[],
        mechanic_ids=[],
        active_defensives=[],
        after_cutoff=False,
    )


# ===========================================================================
# Rows and deaths
# ===========================================================================


def test_a_hit_is_placed_only_by_a_sample_in_its_own_millisecond():
    rows = [hit(5_000, 1), hit(5_000, 2), hit(5_000, 3)]
    # Player 1 sampled on the hit; player 2 only 1 ms before it; player 3 on a sample with no map.
    positions = [(5_000, 1, 1_234, -567, None, 2610), (4_999, 2, 0, 0), (5_000, 3, 10, 10, None, None)]
    _, p = places(rows, {"rule": "any_hit"}, positions)
    assert [dump(p.row(seq)) for seq in range(3)] == [place(1_234, -567, 2610), None, None]
    assert dump(p.first_hit("m", 1)) == place(1_234, -567, 2610)


def test_a_cast_row_is_placed_by_its_caster_unit_and_an_aura_row_never():
    cast = {"t_ms": 3_000, "type": "cast", "source_id": ADD, "source_instance": 2, "ability_id": 900_100}
    rows = [cast, aura(3_000, "applydebuff", 1)]
    positions = [(3_000, ADD, 100, 0, 1), (3_000, ADD, 900, 0, 2), (3_000, 1, 50, 50)]
    _, p = places(rows, {"rule": "cast_completed"}, positions)
    assert dump(p.row(0)) == place(900, 0)  # instance 2's sample, not instance 1's
    assert p.row(1) is None  # Debuffs rows carry no position, though player 1 was sampled then


def test_a_death_takes_the_players_latest_sample_up_to_a_second_old():
    _, p = places([hit(1_000, 1)], {"rule": "any_hit"}, [(9_000, 1, 300, 400), (19_000, 2, 0, 0)])
    assert dump(p.player(1, 10_000)) == place(300, 400, age=1_000)
    assert p.player(1, 10_001) is None  # 1,001 ms old
    assert p.player(2, 18_999) is None  # nothing at or before the death
    assert p.player(3, 10_000) is None  # never sampled


# ===========================================================================
# Failures judged by position
# ===========================================================================


def test_range_failures_carry_annotations_distance_and_sample():
    # The add at the origin; player 1 sampled 300 ms before its hit at 5 yd, player 2 on its hit at 15 yd.
    positions = [(0, ADD, 0, 0), (4_700, 1, 300, 400), (5_000, 2, 1_500, 0)]
    rule = {"rule": "any_hit", "range": {"npc_game_id": 2, "beyond_yd": 3}}
    a, p = places([hit(5_000, 1), hit(5_000, 2)], rule, positions)
    got = [h.model_dump() for h in p.failed_hits("m", 1)]
    annotated = a.frame.filter(pl.col("is_failure")).sort("seq")["range_dist_yd"].to_list()
    assert [h["distance_yd"] for h in got] == [round(d, 1) for d in annotated] == [5.0, 15.0]
    assert [h["player"] for h in got] == [NAMES[1], NAMES[2]]
    # Player 1's hit row has no sample of its own; the rule placed them by the 300 ms old one.
    assert [h["place"] for h in got] == [None, place(1_500, 0)]
    assert [h["blamed_place"] for h in got] == [place(300, 400, age=300), place(1_500, 0)]


def test_nearest_carrier_failures_carry_annotations_distance_and_carrier_sample():
    rows = [aura(0, "applydebuff", 3), aura(0, "applydebuff", 4), hit(5_000, 1), hit(5_000, 2)]
    positions = [(5_000, 1, 0, 0), (4_800, 3, 400, 0), (4_900, 4, 0, 200)]
    rule = {"rule": "per_cluster", "blame": {"by": "nearest_carrier", "aura_ids": [AURA], "max_yd": 5}}
    a, p = places(rows, rule, positions)
    [got] = [h.model_dump() for h in p.failed_hits("m", 1)]
    [annotated] = a.frame.filter(pl.col("is_failure"))["blame_dist_yd"].to_list()
    assert got["distance_yd"] == round(annotated, 1) == 2.0
    assert (got["target"], got["player"]) == (NAMES[1], NAMES[4])
    assert got["place"] == place(0, 0)
    assert got["blamed_place"] == place(0, 200, age=100)


def test_other_rules_carry_no_distance():
    # aggro_holder blame measures from the NPC: its distance stays on blame_state's record, not on the failed hit.
    swing = {"t_ms": 0, "type": "cast", "source_id": ADD, "target_id": 1, "ability_id": 1, "data_type": "Threat"}
    rule = {"rule": "per_cluster", "blame": {"by": "aggro_holder", "npc_game_id": 2, "ms": 30_000}}
    _, p = places([swing, hit(5_000, 2)], rule, [(0, ADD, 0, 0), (5_000, 1, 300, 0), (5_000, 2, 0, 0)])
    [got] = [h.model_dump() for h in p.failed_hits("m", 1)]
    assert (got["player"], got["distance_yd"], got["blamed_place"]) == (NAMES[1], None, None)
    assert got["place"] == place(0, 0)


def test_unplaced_range_hits_are_no_failures_and_carry_nothing():
    rule = {"rule": "any_hit", "range": {"npc_game_id": 2, "within_yd": 100}}
    _, p = places([hit(5_000, 1)], rule, [(0, ADD, 0, 0)])  # player 1 never sampled
    assert p.failed_hits("m", 1) == []
