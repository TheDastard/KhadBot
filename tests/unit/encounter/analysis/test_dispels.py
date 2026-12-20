"""
tests/unit/encounter/analysis/test_dispels.py

Dispels paired with the aura's application: on small hand-written frames (the latest apply, no apply found, a pet
dispeller, dispels on enemies left out, each dispel's event ref) and on a recorded pull, checked against its own Debuffs rows,
whose dispels resolve through their event refs to their own Dispels rows.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.events import BOSS, make_actors, make_events, make_pull

from khadbot.encounter.analysis.dispels import dispels
from khadbot.encounter.annotate import annotate
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.models import Actor, make_ref
from khadbot.encounter.store import ParquetEventStore

AURA, DISPEL, TOTEM_DISPEL = 900_601, 900_701, 900_702
TOTEM = 20
ABILITIES = {AURA: "Curse", DISPEL: "Cleanse"}
ACTORS = [
    *make_actors(),
    Actor(actor_id=TOTEM, name="Cleansing Totem", kind="pet", wcl_type="Pet", sub_type="Pet", owner_id=2, game_id=9),
]


def _dispel(t, source, target, spell=DISPEL, aura=AURA) -> dict:
    return {
        "t_ms": t,
        "type": "dispel",
        "data_type": "Dispels",
        "source_id": source,
        "target_id": target,
        "ability_id": spell,
        "extra_ability_id": aura,
    }


def _aura(t, typ, target, aura=AURA) -> dict:
    return {"t_ms": t, "type": typ, "data_type": "Debuffs", "source_id": BOSS, "target_id": target, "ability_id": aura}


def _dispels(rows):
    return dispels(
        annotate(make_pull(), make_events(rows, friendly=[1, 2, 3, 4, 5, TOTEM]), None, ACTORS), ACTORS, ABILITIES
    )


def test_a_dispel_pairs_with_the_latest_apply_before_it():
    rows = [
        _aura(1_000, "applydebuff", 1),
        _aura(2_000, "removedebuff", 1),
        _aura(5_000, "applydebuff", 1),
        _aura(6_000, "applydebuffstack", 1),  # a stack leaves the application where it was
        _aura(7_000, "applydebuff", 3),  # another player's
        _aura(8_000, "removedebuff", 1),
        _dispel(8_000, 2, 1),
    ]
    [d] = _dispels(rows)
    assert d.t_ms == 8_000 and d.applied_ms == 5_000
    assert (d.aura_id, d.aura, d.spell_id, d.spell) == (AURA, "Curse", DISPEL, "Cleanse")
    assert (d.player, d.dispeller) == ("Tank", "Healer")


def test_a_dispels_event_ref_names_its_own_row():
    rows = [_aura(1_000, "applydebuff", 1), _dispel(2_000, 2, 1), _aura(3_000, "applydebuff", 3), _dispel(4_000, 2, 3)]
    a = annotate(make_pull(), make_events(rows, friendly=[1, 2, 3, 4, 5, TOTEM]), None, ACTORS)
    seqs = a.frame.filter(pl.col("type").cast(pl.Utf8) == "dispel").sort("seq")["seq"].to_list()
    got = dispels(a, ACTORS, ABILITIES)
    assert [d.event_ref for d in got] == [make_ref(a.pull.pull_key, "event", s) for s in seqs]


def test_a_dispel_with_no_application_keeps_a_null_time():
    [d] = _dispels([_aura(1_000, "applydebuff", 3), _aura(2_000, "applydebuffstack", 1), _dispel(3_000, 2, 1)])
    assert d.applied_ms is None and d.player == "Tank"


def test_an_apply_after_the_dispel_is_not_its_application():
    [d] = _dispels([_dispel(3_000, 2, 1), _aura(4_000, "applydebuff", 1)])
    assert d.applied_ms is None


def test_a_pets_dispel_names_its_owner_and_names_fall_back():
    [d] = _dispels([_aura(1_000, "applydebuff", 4), _dispel(2_000, TOTEM, 4, spell=TOTEM_DISPEL)])
    assert (d.dispeller, d.spell_id, d.spell) == ("Healer", TOTEM_DISPEL, None)


def test_dispels_on_enemies_are_left_out():
    assert _dispels([_dispel(2_000, 2, BOSS)]) == []


# ---------------------------------------------------------------------------
# Recorded pull
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def recorded(real_events):
    data = EncounterData(ParquetEventStore(real_events / "events"))
    return data, data.records("H7z1fqDXjRTFnbtg:15")


def test_recorded_dispels_pair_with_their_debuff_rows(recorded):
    _, recorded = recorded
    frame = recorded.annotated.frame
    rows = frame.filter(pl.col("type").cast(pl.Utf8) == "dispel").sort("seq")
    got = dispels(recorded.annotated, recorded.actors, recorded.abilities)
    assert len(got) == rows.height == 15
    for d, (seq, target) in zip(got, rows.select("seq", "target_id").rows(), strict=True):
        applies = frame.filter(
            (pl.col("type").cast(pl.Utf8) == "applydebuff")
            & (pl.col("target_id") == target)
            & (pl.col("ability_id") == d.aura_id)
            & (pl.col("seq") < seq)
        )
        assert d.applied_ms == applies["t_ms"].max()
        assert d.applied_ms is not None and d.applied_ms <= d.t_ms
    # Poison Cleansing Totem's dispels are its Shaman's.
    assert {d.dispeller for d in got if d.spell == "Poison Cleansing"} == {"Verrydis"}


def test_recorded_dispels_resolve_to_their_dispels_rows(recorded):
    data, r = recorded
    for d in dispels(r.annotated, r.actors, r.abilities):
        row = data.resolve(d.event_ref)
        assert row["ref"] == d.event_ref
        assert (row["type"], row["t_ms"], row["ability_id"], row["extra_ability_id"]) == (
            "dispel",
            d.t_ms,
            d.spell_id,
            d.aura_id,
        )
