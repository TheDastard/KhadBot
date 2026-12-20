"""
tests/unit/encounter/analysis/test_mechanics.py

Failures outside clusters, on recorded pulls: every non-hit failure row listed once,
charged as the mechanic stats charge it (``blamed_id``), with the friendly actor it landed on.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.real_fixtures import REAL_PULLS

from khadbot.encounter.analysis.mechanics import mechanic_failures, unclustered_failures
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.store import ParquetEventStore


@pytest.fixture(scope="module")
def real_data(real_events):
    return EncounterData(ParquetEventStore(real_events / "events"))


@pytest.mark.parametrize("pull_key", REAL_PULLS)
def test_unclustered_failures_are_the_non_hit_failure_rows(real_data, pull_key):
    r = real_data.records(pull_key)
    names = {a.actor_id: a.name for a in r.actors}
    rows = r.annotated.frame.filter(pl.col("is_failure") & (pl.col("type").cast(pl.Utf8) != "damage")).sort("seq")
    expected = [
        (t, mech, names.get(blamed), names.get(target) if friendly else None, seq)
        for t, mech, blamed, target, friendly, seq in rows.select(
            "t_ms", "mechanic_id", "blamed_id", "target_id", "target_friendly", "seq"
        ).rows()
    ]
    assert [tuple(f) for f in unclustered_failures(r.annotated, r.actors)] == expected


def test_an_unblamed_failure_names_its_carrier(real_data):
    # Malignant Shell's failures on this pull are aura rows on players; ten charge no one, and each names its carrier.
    r = real_data.records("QkVa6GHRK8yfrTbw:14")
    got = [f for f in unclustered_failures(r.annotated, r.actors) if f.mechanic_id == "malignant_shell"]
    assert len(got) == 11 and sum(f.player is None for f in got) == 10
    players = {a.name for a in r.actors if a.kind == "player"}
    assert all(f.target in players for f in got)
    stat = next(m for m in r.mechanics if m.mechanic_id == "malignant_shell")
    assert sum(stat.failures_by_player.values()) == 1  # the stats charge the one blamed failure, as the list does


def test_mechanic_failures_number_one_mechanics_rows_with_their_event_refs(real_data):
    r = real_data.records("QkVa6GHRK8yfrTbw:14")
    rows = mechanic_failures(r.annotated, "malignant_shell", r.actors)
    loose = [f for f in unclustered_failures(r.annotated, r.actors) if f.mechanic_id == "malignant_shell"]
    assert [f.failure for f in rows] == list(range(1, len(loose) + 1))
    assert [(f.t_ms, f.player, f.target) for f in rows] == [(f.t_ms, f.player, f.target) for f in loose]
    assert [f.event_ref for f in rows] == [f"ev:QkVa6GHRK8yfrTbw:14:event:{f.seq}" for f in loose]
