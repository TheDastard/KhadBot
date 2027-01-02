"""
tests/unit/encounter/scene/test_merges.py

``encounter.scene.merges`` on a made-up boss whose debuff clears at a total of 5: the count each player started with and
how it is known, right and wrong meetings, and how a debuff ended.
"""

from __future__ import annotations

from collections.abc import Iterable

from helpers.encounter.made_up_scene import PULL_MS, aura, boss_file, death, hit, mechanic, source

from khadbot.encounter.scene.merges import SceneMergeSet, build_merges

MARK, TICK = 710_001, 710_002
UNIT = 1000


def boss(total: int = 5, starts: Iterable[int] = (1, 2, 3, 4), **more) -> dict:
    merge = {"total": total, "starts": list(starts), "tick_id": TICK}
    debuff = {"ability_id": MARK, "lasts_s": 20, "merge": merge}
    return boss_file(mechanic("marks", [MARK, TICK], kind="debuff", replay={"debuffs": [debuff]}, **more))


def held(player: int, count: float | None, *, start: int = 10_000, end: int | None = None) -> list[dict]:
    """A player given the debuff, ticking a second later for ``count`` units, and losing it at ``end``."""
    rows = [aura(start, player, MARK)]
    if count is not None:
        rows.append(hit(start + 1000, player, TICK, round(count * UNIT)))
    return rows if end is None else [*rows, aura(end, player, MARK, "removedebuff")]


def stack(t: int, total: int, *players: int) -> list[dict]:
    return [aura(t, p, MARK, "applydebuffstack", total) for p in players]


# Players 11 to 14, whose ticks of 1, 2, 3 and 4 units settle the pull's unit. They keep the debuff to the end.
YARDSTICK = [row for n in range(1, 5) for row in held(10 + n, n)]


def one_set(*rows: dict, file: dict | None = None, **more) -> SceneMergeSet:
    [found] = build_merges(source(file or boss(), *rows, **more))[0]
    return found


def counts(found: SceneMergeSet) -> dict[int, tuple[int | None, str | None]]:
    return {h.player_id: (h.count, h.known) for h in found.holds if h.player_id <= 10}


def met(found: SceneMergeSet) -> list[tuple[bool, int, list[int], list[int | None]]]:
    return [(m.right, m.total, m.players, m.counts) for m in found.merges]


# ---------------------------------------------------------------------------
# Right and wrong
# ---------------------------------------------------------------------------


def test_the_exact_total_clears_both():
    found = one_set(*YARDSTICK, *held(1, 2, end=15_000), *held(2, 3, end=15_001))
    assert met(found) == [(True, 5, [1, 2], [2, 3])]
    assert counts(found) == {1: (2, "tick"), 2: (3, "tick")}
    assert {h.player_id: h.ended for h in found.holds if h.player_id <= 10} == {1: "merged", 2: "merged"}
    assert (found.total, found.limit_ms, found.start_ms) == (5, 20_000, 10_000)


def test_a_wrong_total_comes_from_the_logged_stacks_only():
    # 4 and 3 would make 7, but only a stack row says that two players met.
    apart = one_set(*YARDSTICK, *held(1, 4), *held(2, 3))
    assert met(apart) == []
    found = one_set(*YARDSTICK, *held(1, 4), *held(2, 3), *stack(14_000, 7, 1, 2))
    assert met(found) == [(False, 7, [1, 2], [4, 3])]
    assert [[(x.t_ms, x.total) for x in h.totals] for h in found.holds if h.player_id <= 2] == [[(14_000, 7)]] * 2
    assert {h.ended for h in found.holds} == {"pull_ended"}
    assert {h.end_ms for h in found.holds} == {PULL_MS}


def test_two_wrong_totals_in_one_millisecond_follow_the_logs_order():
    rows = [*held(1, 1), *held(2, 1), *held(3, 4)]
    found = one_set(*YARDSTICK, *rows, *stack(14_000, 2, 1, 2), *stack(14_000, 6, 2, 3))
    assert met(found) == [(False, 2, [1, 2], [1, 1]), (False, 6, [2, 3], [2, 4])]


def test_a_stack_row_with_no_partner_is_a_wrong_total_of_one_player():
    found = one_set(*YARDSTICK, *held(1, 4), *stack(14_000, 7, 1))
    assert met(found) == [(False, 7, [1], [4])]


def test_a_living_player_can_meet_a_body():
    rows = [*held(1, 4), *held(2, 3), death(12_000, 1), *stack(14_000, 7, 1, 2)]
    found = one_set(*YARDSTICK, *rows)
    assert met(found) == [(False, 7, [1, 2], [4, 3])]
    [body] = [h for h in found.holds if h.player_id == 1]
    assert (body.ended, body.end_ms, [x.total for x in body.totals]) == ("died", 12_000, [7])


# ---------------------------------------------------------------------------
# How a debuff ended
# ---------------------------------------------------------------------------


def test_two_that_run_out_together_did_not_meet():
    found = one_set(*YARDSTICK, *held(1, 2, end=29_990), *held(2, 3, end=29_991))
    assert met(found) == []
    assert [h.ended for h in found.holds if h.player_id <= 10] == ["expired", "expired"]


def test_a_death_ends_it_whatever_removal_is_logged_later():
    rows = [*held(1, 2, end=20_000), death(15_000, 1), *held(2, 3, end=20_000), *held(3, 1, end=17_000)]
    found = one_set(*YARDSTICK, *rows)
    assert met(found) == []
    ends = {h.player_id: (h.ended, h.end_ms) for h in found.holds if h.player_id <= 10}
    assert ends == {1: ("died", 15_000), 2: ("cleared", 20_000), 3: ("cleared", 17_000)}


def test_each_wave_is_a_set():
    rows = [*held(1, 2, end=15_000), *held(2, 3, end=15_000), *held(1, 1, start=60_000), *held(2, 4, start=60_050)]
    sets = build_merges(source(boss(), *YARDSTICK, *rows))[0]
    assert [(s.start_ms, len(s.holds), len(s.merges)) for s in sets] == [(10_000, 6, 1), (60_000, 2, 0)]


# ---------------------------------------------------------------------------
# Several pairs in one moment
# ---------------------------------------------------------------------------


def test_pairs_of_one_moment_are_told_apart_by_their_counts():
    rows = [r for p, n in ((1, 1), (2, 2), (3, 4), (4, 3)) for r in held(p, n, end=15_000)]
    assert met(one_set(*YARDSTICK, *rows)) == [(True, 5, [1, 3], [1, 4]), (True, 5, [2, 4], [2, 3])]


def test_and_else_by_who_stood_together_or_not_at_all():
    rows = [r for p in (1, 2, 3, 4) for r in held(p, None, end=15_000)]
    at = [(15_000, 1, 10.0), (15_000, 2, 40.0), (15_000, 3, 11.0), (15_000, 4, 41.0)]
    assert [m.players for m in one_set(*YARDSTICK, *rows, at=at).merges] == [[1, 3], [2, 4]]
    assert met(one_set(*YARDSTICK, *rows)) == [(True, 5, [1, 2, 3, 4], [None] * 4)]


# ---------------------------------------------------------------------------
# The count a player started with
# ---------------------------------------------------------------------------


def test_a_reduced_tick_is_unknown_and_never_the_nearest_count():
    found = one_set(*YARDSTICK, *held(1, 3 * 0.79), *held(2, 3 * 0.95), *held(3, None))
    assert counts(found) == {1: (None, None), 2: (3, "tick"), 3: (None, None)}


def test_one_clean_tick_among_reduced_ones_is_enough():
    reduced = [hit(t, 1, TICK, round(3 * UNIT * 0.79)) for t in (12_000, 13_000)]
    assert counts(one_set(*YARDSTICK, *held(1, 3), *reduced)) == {1: (3, "tick")}


def test_ticks_that_fit_two_units_equally_give_no_count():
    assert counts(one_set(*held(1, 2), *held(2, 2))) == {1: (None, None), 2: (None, None)}


def test_a_logged_total_settles_an_unknown_count():
    found = one_set(*YARDSTICK, *held(1, 3 * 0.79), *held(2, 4), *stack(14_000, 7, 1, 2))
    assert counts(found) == {1: (3, "total"), 2: (4, "tick")}


def test_a_merge_the_game_accepted_settles_one_and_says_so():
    found = one_set(*YARDSTICK, *held(1, None, end=15_000), *held(2, 4, end=15_000))
    assert counts(found) == {1: (1, "merge"), 2: (4, "tick")}


def test_two_unknown_players_stay_unknown_unless_only_one_split_exists():
    rows = [*held(1, None, end=15_000), *held(2, None, end=15_000)]
    assert counts(one_set(*YARDSTICK, *rows)) == {1: (None, None), 2: (None, None)}
    only_equal = boss(total=4, starts=(2, 4))
    assert counts(one_set(*rows, file=only_equal)) == {1: (2, "merge"), 2: (2, "merge")}


def test_ticks_that_contradict_a_merge_are_dropped_for_both():
    found = one_set(*YARDSTICK, *held(1, 2, end=15_000), *held(2, 2, end=15_000))
    assert counts(found) == {1: (None, None), 2: (None, None)}
    assert met(found) == [(True, 5, [1, 2], [None, None])]


def test_with_one_possible_start_no_tick_is_needed():
    merge = {"total": 2, "starts": [1]}
    debuff = {"ability_id": MARK, "lasts_s": 20, "merge": merge}
    file = boss_file(mechanic("pairs", [MARK], kind="debuff", replay={"debuffs": [debuff]}))
    found = one_set(*held(1, None, end=15_000), *held(2, None, end=15_000), file=file)
    assert counts(found) == {1: (1, "only"), 2: (1, "only")}
    assert met(found) == [(True, 2, [1, 2], [1, 1])]


# ---------------------------------------------------------------------------
# What is missing
# ---------------------------------------------------------------------------


def test_rows_cut_short_leave_a_gap_only_when_the_section_reads_them():
    for key in ("Debuffs", "DamageTaken", "Deaths"):
        [gap] = build_merges(source(boss(), *YARDSTICK, truncated=(key,)))[1]
        assert (gap.section, gap.partial) == ("merges", True)
    assert build_merges(source(boss(), truncated=("Casts-Enemies",))) == ([], [])
    assert build_merges(source(None, *YARDSTICK, truncated=("Debuffs",))) == ([], [])
