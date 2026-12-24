"""
tests/unit/encounter/test_example_night.py

The example night's committed copy loads and holds what its README says, and ``scripts/data/build_example_night.py``
reduces a pull's records without losing the clusters, failures or health lows it copies.
"""

from __future__ import annotations

from collections import Counter

import pytest
from helpers.encounter.events import make_events, make_pull
from helpers.encounter.example_night import EXAMPLE_NIGHT_CODE, example_night, example_pull
from helpers.scripts import load_script

script = load_script("data", "build_example_night")

# ---------------------------------------------------------------------------
# The committed copy
# ---------------------------------------------------------------------------


def test_holds_the_whole_night():
    night = example_night()
    assert tuple(p.pull.fight_id for p in night) == script.FIGHTS
    assert len(night) == 17
    assert {(p.pull.report_code, p.pull.encounter_id, p.pull.difficulty) for p in night} == {
        (EXAMPLE_NIGHT_CODE, 3455, 5)
    }
    assert [p.pull.fight_id for p in night if p.pull.kill] == [30]


def test_every_pull_is_complete():
    for p in example_night():
        ids = set(p.pull.friendly_player_ids)
        assert {x.actor_id for x in p.players} == ids and len(ids) == 20
        roles = Counter(x.role for x in p.players)
        assert roles["tank"] == 2 and roles["healer"] in (4, 5)
        assert p.records.digest.pull_key == p.pull.pull_key
        assert [(x.actor_id, x.died_ms) for x in p.lives] == [(d.actor_id, d.t_ms) for d in p.records.deaths]
        assert {h.actor_id for h in p.health} == ids
        assert {len(h.low_pct) for h in p.health} == {p.pull.duration_ms // 1000 + 1}


def test_every_raid_cast_is_a_recorded_defensive_use():
    for p in example_night():
        uses = {c.ref: c for c in p.records.cooldowns if c.category == "defensive"}
        names = {x.actor_id: x.name for x in p.players}
        for ref, caster, end_ms in p.raid_casts:
            assert uses[ref].caster == names[caster]
            assert end_ms is None or uses[ref].t_ms <= end_ms <= p.pull.duration_ms


def test_damage_and_healing_cover_every_second_and_player():
    for p in example_night():
        assert len(p.damage_per_s) == len(p.healing_per_s) == -(-p.pull.duration_ms // 1000)
        assert set(p.full_health) == set(p.pull.friendly_player_ids) and min(p.full_health.values()) > 0


def test_occurrences_add_up_to_the_stored_mechanic_stats():
    for p in example_night():
        outside = Counter(f.mechanic_id for f in p.failures)
        for stat in p.records.mechanics:
            clustered = sum(c.failures for c in p.clusters(stat.mechanic_id))
            assert clustered + outside[stat.mechanic_id] == stat.failures, (p.pull.pull_key, stat.mechanic_id)


def test_mechanic_occurrences_hold_every_failure_row():
    for p in example_night():
        for stat in p.records.mechanics:
            found = [o for o in p.mechanic_occurrences if o.mechanic_id == stat.mechanic_id]
            assert sum(o.failures for o in found) == stat.failures, (p.pull.pull_key, stat.mechanic_id)
            for o in found:
                assert len(o.failure_rows) == o.failures


def test_malignance_finished_on_ten_wipes_and_not_on_the_kill():
    finished = [p.pull.fight_id for p in example_night() if any(f.mechanic_id == "malignance" for f in p.failures)]
    assert len(finished) == 10 and 30 not in finished


def test_the_kill_has_its_health_low():
    """The raid fell to about 22% six minutes into the kill: each player's last known low, averaged."""
    known: dict[int, float] = {}
    for h in example_pull(30).health:
        known[h.actor_id] = next(low for low in reversed(h.low_pct[:361]) if low is not None)
    assert sum(known.values()) / len(known) == pytest.approx(22, abs=1)


# ---------------------------------------------------------------------------
# The script
# ---------------------------------------------------------------------------


class _Records:
    """The parts of ``PullRecords`` the script's health and lives read."""

    def __init__(self, rows: list[dict], deaths: list[tuple[int, int]]) -> None:
        self.pull = make_pull(duration_ms=3500)
        self.annotated = type("A", (), {"frame": make_events(rows)})
        self.deaths = [type("D", (), {"actor_id": i, "t_ms": t}) for i, t in deaths]


def test_health_keeps_each_seconds_lowest_reading():
    rows = [
        {"t_ms": 100, "type": "damage", "target_id": 1, "hp_pct": 40.0},
        {"t_ms": 900, "type": "heal", "target_id": 1, "hp_pct": 80.0},
        {"t_ms": 2100, "type": "damage", "target_id": 1, "hp_pct": 12.34},
        {"t_ms": 2200, "type": "damage", "target_id": 10, "hp_pct": 1.0},
        {"t_ms": 2300, "type": "damage", "target_id": 2, "hp_pct": None},
    ]
    hit, *others = script.health(_Records(rows, []))
    assert (hit.actor_id, hit.low_pct) == (1, [40.0, None, 12.3, None])
    assert [(h.actor_id, h.low_pct) for h in others] == [(i, [None] * 4) for i in (2, 3, 4, 5)]


def test_lives_give_the_first_sign_of_life_after_each_death():
    rows = [
        {"t_ms": 500, "type": "cast", "source_id": 1},
        {"t_ms": 1000, "type": "death", "target_id": 1},
        {"t_ms": 1000, "type": "cast", "source_id": 1},
        {"t_ms": 2000, "type": "resurrect", "source_id": 3, "target_id": 1},
        {"t_ms": 2500, "type": "cast", "source_id": 1},
        {"t_ms": 3000, "type": "death", "target_id": 1},
    ]
    first, second = script.lives(_Records(rows, [(1, 1000), (1, 3000)]))
    assert (first.resurrected_ms, first.acted_ms) == (2000, 2500)
    assert (second.resurrected_ms, second.acted_ms) == (None, None)


def test_a_data_directory_without_the_night_writes_nothing(tmp_path):
    with pytest.raises(SystemExit, match="no stored events"):
        script.build(tmp_path)
    assert list(tmp_path.iterdir()) == []
