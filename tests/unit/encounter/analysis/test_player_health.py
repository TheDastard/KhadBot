"""
tests/unit/encounter/analysis/test_player_health.py

Player health on made-up pulls (no readings, a battle resurrection, a death at the pull's start, a window's edges) and
on the example night's kill.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from helpers.encounter.events import PLAYERS, make_events, make_pull
from helpers.encounter.example_night import example_pull

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.analysis.health import health_at, health_readings, raid_seconds, second_lows, window_lows


def pull(rows: list[dict], *, players: list[int] = PLAYERS, duration_ms: int = 5_999) -> SimpleNamespace:
    """The parts of an ``Annotated`` the health reads use."""
    return SimpleNamespace(
        frame=make_events(rows), pull=make_pull(duration_ms=duration_ms, friendly_player_ids=players)
    )


def hit(t: int, player: int, pct: float | None) -> dict:
    return {"t_ms": t, "type": "damage", "target_id": player, "hp_pct": pct}


def seconds(a: SimpleNamespace):
    lows = second_lows(health_readings(a), a.pull.friendly_player_ids, a.pull.duration_ms)
    return raid_seconds(lows, Lives.of(a))


def lows(a: SimpleNamespace, t_from: int, t_to: int) -> dict:
    return {w.actor_id: w for w in window_lows(a, Lives.of(a), t_from, t_to)}


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------


def test_readings_are_rounded_to_one_decimal_from_single_precision():
    a = pull([hit(100, 1, 2.8)], players=[1])
    assert health_readings(a)["pct"].to_list() == [2.8]


# ---------------------------------------------------------------------------
# At a moment
# ---------------------------------------------------------------------------


def test_the_health_at_a_moment_is_the_players_last_reading_before_it():
    a = pull([hit(1_000, 1, 80), hit(2_000, 1, 40), hit(2_000, 1, 35), hit(2_500, 2, 60)], players=[1, 2])
    assert health_at(a, [(1, 3_000), (1, 2_001), (2, 2_501)], 2_000) == [35.0, 35.0, 60.0]


def test_a_reading_at_the_moment_itself_is_left_out():
    # A cast's own heal lands at the cast's millisecond and can read above full health.
    a = pull([hit(1_000, 1, 40), {"t_ms": 2_000, "type": "heal", "target_id": 1, "hp_pct": 125}], players=[1])
    assert health_at(a, [(1, 2_000)], 2_000) == [40.0]


def test_no_reading_near_enough_is_no_health():
    a = pull([hit(1_000, 1, 80)], players=[1, 2])
    # Exactly as old as allowed, a millisecond older, a player never read, and a cast by no one known.
    assert health_at(a, [(1, 3_000), (1, 3_001), (2, 1_000), (None, 1_000)], 2_000) == [80.0, None, None, None]


def test_a_moment_before_the_first_reading_has_no_health():
    a = pull([hit(1_000, 1, 80)], players=[1])
    assert health_at(a, [(1, 999), (1, 1_000)], 2_000) == [None, None]


def test_asking_nothing_or_of_an_empty_log_answers_in_kind():
    assert health_at(pull([hit(1_000, 1, 80)], players=[1]), [], 2_000) == []
    assert health_at(pull([], players=[1]), [(1, 500)], 2_000) == [None]


# ---------------------------------------------------------------------------
# The raid per second
# ---------------------------------------------------------------------------


def test_a_second_takes_each_players_lowest_and_silence_keeps_it():
    a = pull([hit(100, 1, 80), hit(200, 1, 40), hit(900, 1, 90), hit(300, 2, 60)], players=[1, 2], duration_ms=2_500)
    assert [(s.avg_pct, s.alive) for s in seconds(a)] == [(50.0, 2)] * 3


def test_a_player_with_no_reading_yet_is_left_out():
    a = pull([hit(1_500, 1, 30)], players=[1, 2], duration_ms=1_999)
    assert [(s.avg_pct, s.alive) for s in seconds(a)] == [(None, 2), (30.0, 2)]


def test_no_readings_at_all():
    a = pull([], duration_ms=1_999)
    assert [(s.avg_pct, s.alive) for s in seconds(a)] == [(None, 5), (None, 5)]
    assert all((w.pct, w.t_ms, w.seq, w.dead) == (None, None, None, False) for w in lows(a, 0, 1_999).values())


def test_a_battle_resurrection_brings_a_player_back_without_their_old_reading():
    rows = [
        hit(100, 1, 100),
        hit(100, 2, 50),
        {"t_ms": 1_200, "type": "death", "target_id": 2},
        {"t_ms": 3_100, "type": "resurrect", "source_id": 1, "target_id": 2},
        hit(4_100, 2, 20),
    ]
    a = pull(rows, players=[1, 2], duration_ms=4_999)
    assert [(s.avg_pct, s.alive) for s in seconds(a)] == [
        (75.0, 2),
        (50.0, 1),
        (50.0, 1),
        (100.0, 2),  # alive again, health unknown until their next reading
        (60.0, 2),
    ]


def test_a_cast_of_their_own_shows_a_player_alive_again():
    rows = [{"t_ms": 500, "type": "death", "target_id": 1}, {"t_ms": 2_000, "type": "cast", "source_id": 1}]
    assert [s.alive for s in seconds(pull(rows, players=[1], duration_ms=2_999))] == [0, 0, 1]


@pytest.mark.parametrize("ability_id", [203795, 204255, 209693, 228537])
def test_the_souls_a_dead_demon_hunter_leaves_show_nobody_alive(ability_id):
    souls = {"t_ms": 1_500, "type": "cast", "source_id": 1, "ability_id": ability_id}
    rows = [{"t_ms": 500, "type": "death", "target_id": 1}, souls]
    assert [s.alive for s in seconds(pull(rows, players=[1], duration_ms=2_999))] == [0, 0, 0]
    rows += [{"t_ms": 2_500, "type": "cast", "source_id": 1, "ability_id": 77}]
    assert Lives.of(pull(rows, players=[1])).back_at(1, 500) == 2_500


@pytest.mark.parametrize(("after_ms", "back"), [(1, None), (200, None), (201, 701)])
def test_a_cast_that_went_off_as_they_died_shows_nobody_alive(after_ms, back):
    rows = [
        {"t_ms": 500, "type": "death", "target_id": 1},
        {"t_ms": 500 + after_ms, "type": "cast", "source_id": 1, "ability_id": 77},
    ]
    assert Lives.of(pull(rows, players=[1])).back_at(1, 500) == back


def test_the_living_players_average_leaves_out_the_dead():
    rows = [hit(100, 1, 80), hit(100, 2, 50), {"t_ms": 1_200, "type": "death", "target_id": 2}]
    rows += [{"t_ms": 2_200, "type": "death", "target_id": 1}]
    a = pull(rows, players=[1, 2], duration_ms=2_999)
    assert [(s.avg_pct, s.living_pct) for s in seconds(a)] == [(65.0, 65.0), (40.0, 80.0), (0.0, None)]


def test_when_a_player_was_next_seen_alive():
    lives = Lives({1: [1_000, 5_000]}, {1: [900, 1_000, 3_000, 4_000]})
    assert [lives.back_at(1, t) for t in (1_000, 5_000)] == [3_000, None]
    assert lives.back_at(2, 1_000) is None


def test_a_death_at_the_pulls_start_counts_as_zero_from_the_first_second():
    a = pull([{"t_ms": 0, "type": "death", "target_id": 2}, hit(10, 1, 90)], players=[1, 2], duration_ms=1_999)
    assert [(s.avg_pct, s.alive) for s in seconds(a)] == [(45.0, 1)] * 2
    w = lows(a, 0, 1_000)[2]
    assert (w.pct, w.t_ms, w.dead) == (0.0, 0, True)


# ---------------------------------------------------------------------------
# A window
# ---------------------------------------------------------------------------


def test_the_windows_edges_are_inclusive():
    a = pull([hit(999, 1, 5), hit(1_000, 1, 40), hit(2_000, 1, 30), hit(2_001, 1, 1)], players=[1])
    w = lows(a, 1_000, 2_000)[1]
    assert (w.pct, w.t_ms, w.seq) == (30.0, 2_000, 2)


def test_a_silent_player_keeps_their_last_reading_unless_they_died_since():
    rows = [
        hit(100, 1, 70),
        hit(100, 2, 80),
        {"t_ms": 500, "type": "death", "target_id": 2},
        {"t_ms": 800, "type": "cast", "source_id": 2},
    ]
    found = lows(pull(rows, players=[1, 2]), 3_000, 4_000)
    assert (found[1].pct, found[1].t_ms, found[1].dead) == (70.0, 100, False)
    assert (found[2].pct, found[2].t_ms, found[2].dead) == (None, None, False)


def test_dead_players_come_first_and_unknown_ones_last():
    rows = [
        {"t_ms": 100, "type": "death", "target_id": 3},
        hit(1_500, 1, 60),
        {"t_ms": 1_600, "type": "death", "target_id": 2},
    ]
    found = window_lows(pull(rows, players=[1, 2, 3, 4]), Lives.of(pull(rows)), 1_000, 2_000)
    assert [(w.actor_id, w.pct, w.t_ms, w.dead) for w in found] == [
        (3, 0.0, None, True),
        (2, 0.0, 1_600, True),
        (1, 60.0, 1_500, False),
        (4, None, None, False),
    ]


# ---------------------------------------------------------------------------
# The example night
# ---------------------------------------------------------------------------


def test_the_example_kill_falls_to_about_22_percent_six_minutes_in():
    p = example_pull(30)
    deaths: dict[int, list[int]] = {}
    alive_again: dict[int, list[int]] = {}
    for life in p.lives:
        deaths.setdefault(life.actor_id, []).append(life.died_ms)
        again = [t for t in (life.resurrected_ms, life.acted_ms) if t is not None]
        alive_again.setdefault(life.actor_id, []).extend(sorted(again))
    raid = raid_seconds({h.actor_id: h.low_pct for h in p.health}, Lives(deaths, alive_again))
    low, at = min((raid[s].avg_pct, s) for s in range(350, 371))
    assert low == pytest.approx(22, abs=1)
    assert at == 360
