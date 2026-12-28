"""
tests/unit/encounter/analysis/test_debuff_ends.py

How a debuff ended, on made-up rows: each outcome with its tolerance at the limit and 1 ms past it, the order when two
hold, what isn't said on part of a log, and which application each dispel took off.
"""

from __future__ import annotations

import pytest
from helpers.encounter.scene_rows import ALICE, BOB, BOSS, PET, PULL_MS, _row, debuff, scene_source

from khadbot.encounter.analysis.debuff_ends import (
    DebuffEnd,
    applied_ms,
    debuff_ends,
    dispel_rows,
    dispelled_spans,
    ends_recorded,
)
from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.config_files import ReplayViewDebuff

ROT, HEX = 900_801, 900_802  # Rot can be dispelled, Hex can't
CLEANSE, OTHER_CLEANSE = 900_901, 900_902
LASTS_MS = 6_000
ON = 10_000
FULL = ON + LASTS_MS


def _authored(dispellable: bool, lasts_ms: int | None = LASTS_MS) -> ReplayViewDebuff:
    return ReplayViewDebuff(
        mechanic_id="rot",
        name="Rot",
        dispellable=dispellable,
        lasts_ms=lasts_ms,
        no_fixed_length=lasts_ms is None,
        then=None,
        radius=None,
        stack_limit=None,
        tank_stacks=None,
    )


AUTHORED = {ROT: _authored(True), HEX: _authored(False)}


def on(t: int = ON, player: int = ALICE, aura: int = ROT) -> dict:
    return debuff(t, player, aura)


def off(t: int, player: int = ALICE, aura: int = ROT) -> dict:
    return debuff(t, player, aura, "removedebuff")


def stack(t: int, n: int, player: int = ALICE, aura: int = ROT) -> dict:
    return {**debuff(t, player, aura, "applydebuffstack"), "stack": n}


def refresh(t: int, player: int = ALICE, aura: int = ROT) -> dict:
    return debuff(t, player, aura, "refreshdebuff")


def dispel(t: int, player: int = ALICE, aura: int = ROT, by: int = BOB, spell: int = CLEANSE) -> dict:
    return _row(t, "Dispels", "dispel", by, player, spell, extra_ability_id=aura)


def died(t: int, player: int = ALICE) -> dict:
    return _row(t, "Deaths", "death", BOSS, player, None)


def ends(*rows: dict, authored=AUTHORED, recorded: bool = True) -> list[tuple[DebuffSpan, DebuffEnd]]:
    events = scene_source(*rows).events
    spans = debuff_spans(events, [ALICE, BOB], [ROT, HEX], PULL_MS)
    return list(zip(spans, debuff_ends(events, spans, authored, PULL_MS, recorded=recorded), strict=True))


def outcome(*rows: dict, **kwargs) -> str:
    """How the first debuff put on ended."""
    return ends(*rows, **kwargs)[0][1].outcome


# ---------------------------------------------------------------------------
# Each outcome and its limit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([on(), off(FULL)], "not_dispelled"),
        ([on(aura=HEX), off(FULL, aura=HEX)], "ran_out"),
        ([on(), off(FULL - 500)], "not_dispelled"),
        ([on(), off(FULL - 501)], "early"),
        ([on(aura=HEX), off(FULL - 501, aura=HEX)], "early"),
        ([on(), off(FULL + 9_000)], "not_dispelled"),  # its length grew: nobody took it off either way
        ([on(), off(12_000), dispel(12_100)], "dispelled"),
        ([on(), off(12_000), dispel(11_900)], "dispelled"),
        ([on(), off(12_000), dispel(12_101)], "early"),
        ([on(), off(12_000), dispel(12_000, aura=HEX)], "early"),
        ([on(), off(12_000), dispel(12_000, player=BOB)], "early"),
        ([on(), off(12_000), died(12_200)], "carrier_died"),
        ([on(), off(12_000), died(11_800)], "carrier_died"),
        ([on(), off(12_000), died(12_201)], "early"),
        ([on(), off(FULL), died(FULL, player=BOB)], "not_dispelled"),
        ([on()], "pull_ended"),
        ([on(PULL_MS - 3_000), off(PULL_MS - 50)], "pull_ended"),
        ([on(PULL_MS - 3_000), off(PULL_MS - 51)], "early"),
        ([on(), off(12_000), on(12_100)], "reapplied"),
        ([on(), off(12_000), on(12_101)], "early"),
        ([on(), off(12_000), on(12_000, player=BOB)], "early"),
        ([off(FULL)], "unknown"),  # up at the pull: nothing says since when
    ],
)
def test_the_outcome_and_its_limits(rows, expected):
    assert outcome(*rows) == expected


def test_nothing_is_said_without_a_length():
    rows = [on(), off(FULL)]
    assert outcome(*rows, authored={}) == "unknown"
    assert outcome(*rows, authored={ROT: _authored(True, None)}) == "unknown"
    assert outcome(*rows, dispel(FULL), authored={}) == "dispelled"  # what the log says stands without one


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([dispel(12_000), died(12_050)], "dispelled"),
        ([dispel(12_000), on(12_050)], "dispelled"),
        ([died(12_100), on(12_050)], "carrier_died"),
    ],
)
def test_the_first_that_holds_decides(rows, expected):
    assert outcome(on(), off(12_000), *rows) == expected


def test_a_death_near_the_pulls_end_is_a_death():
    assert outcome(on(PULL_MS - 9_000), off(PULL_MS - 20), died(PULL_MS - 10)) == "carrier_died"


def test_a_corpses_debuff_blames_nobody():
    cast = _row(15_000, "Casts", "cast", ALICE, BOSS, CLEANSE)
    # Dead since before it ran out, or since before it went on.
    assert outcome(on(), died(11_000), off(FULL)) == "carrier_died"
    assert outcome(died(9_000), on(), off(FULL)) == "carrier_died"
    assert outcome(on(), died(11_000)) == "carrier_died"
    # Up again and casting by the time it ran out.
    assert outcome(on(), died(11_000), cast, off(FULL)) == "not_dispelled"


def test_one_put_on_and_gone_at_once_is_its_deaths():
    [(span, end)] = ends(on(), off(ON), died(ON + 5))
    assert (span.start_ms, span.end_ms, end.outcome) == (ON, ON, "carrier_died")


# ---------------------------------------------------------------------------
# Reapplied while it was on
# ---------------------------------------------------------------------------


def test_the_length_counts_from_the_last_time_it_was_renewed():
    long = [on(), stack(12_000, 2), stack(15_000, 3)]
    assert outcome(*long, off(21_000)) == "not_dispelled"
    assert outcome(*long, off(20_500)) == "not_dispelled"
    assert outcome(*long, off(20_499)) == "unknown"  # past its length from the first stack, not from the last
    assert outcome(*long, off(15_100)) == "early"  # short of its length however it is counted


@pytest.mark.parametrize("renew", [lambda t: stack(t, 2), refresh])
def test_a_refresh_renews_it_as_a_stack_does(renew):
    [(_, end)] = ends(on(), renew(12_000), off(18_000))
    assert end == DebuffEnd("not_dispelled", 12_000)
    [(_, end)] = ends(on(), renew(12_000), off(17_000))
    assert end == DebuffEnd("unknown", 12_000)


def test_what_does_not_renew_it():
    lost = {**debuff(12_000, ALICE, ROT, "removedebuffstack"), "stack": 1}
    rows = [on(), stack(ON, 2), stack(ON + 50, 3), refresh(ON + 50), lost, off(FULL)]
    rows += [refresh(12_000, player=BOB), refresh(12_000, aura=HEX), refresh(FULL + 1)]
    [(_, end)] = ends(*rows)
    assert end == DebuffEnd("not_dispelled", None)
    [(_, end)] = ends(on(), stack(ON + 51, 2), stack(12_000, 3), off(FULL))
    assert end.reapplied_ms == ON + 51  # the first, from which no countdown holds


# ---------------------------------------------------------------------------
# On part of the log
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stream", ["Debuffs", "Dispels", "Deaths"])
def test_an_outcome_needs_all_three_streams(stream):
    every = ["Casts", "Deaths", "Debuffs", "Dispels"]
    assert ends_recorded([], every)
    assert ends_recorded([], [])  # no manifest: its fetch asked for all three
    assert ends_recorded(["Casts"], every)
    assert not ends_recorded([stream], every)
    assert not ends_recorded([stream], [])
    assert not ends_recorded([], [s for s in every if s != stream])


def test_with_rows_missing_only_what_the_log_shows_is_said():
    def said(*rows: dict) -> str:
        return outcome(*rows, recorded=False)

    assert said(on(), off(FULL)) == "unknown"
    assert said(on(), off(12_000)) == "unknown"
    assert said(on(aura=HEX), off(12_000, aura=HEX)) == "unknown"
    assert said(on()) == "unknown"  # its removal may be what is missing
    assert said(on(), off(12_000), dispel(12_000)) == "dispelled"
    assert said(on(), off(12_000), died(12_100)) == "carrier_died"
    assert said(on(PULL_MS - 3_000), off(PULL_MS - 50)) == "pull_ended"


# ---------------------------------------------------------------------------
# Dispels
# ---------------------------------------------------------------------------


def _pairs(*rows: dict) -> list[tuple[int, tuple[int, int] | None]]:
    """Each dispel's time, with the start and end of what it took off."""
    events = scene_source(*rows).events
    dispels = dispel_rows(events)
    took = dispelled_spans(dispels, debuff_spans(events, [ALICE, BOB], [ROT, HEX], PULL_MS))
    return [(d.t_ms, (s.start_ms, s.end_ms) if (s := took.get(d.seq)) else None) for d in dispels]


def test_a_dispel_takes_the_nearest_application_off_and_only_that_one():
    rows = [on(1_000), off(2_000), on(2_010), off(2_080)]
    assert _pairs(*rows, dispel(2_070)) == [(2_070, (2_010, 2_080))]
    assert [e.outcome for _, e in ends(*rows, dispel(2_070))] == ["reapplied", "dispelled"]
    assert _pairs(*rows, dispel(2_000), dispel(2_080, by=ALICE)) == [(2_000, (1_000, 2_000)), (2_080, (2_010, 2_080))]
    # Two dispels of one application: the nearer has it.
    assert _pairs(on(1_000), off(2_000), dispel(1_990), dispel(2_001, by=ALICE)) == [
        (1_990, None),
        (2_001, (1_000, 2_000)),
    ]


def test_two_copies_taken_off_by_one_dispel_count_once():
    twice = [on(), on(), off(12_000), off(12_000), dispel(12_000), dispel(12_000)]
    assert _pairs(*twice) == [(12_000, (ON, 12_000))]
    assert len(_pairs(dispel(1_000), dispel(1_200))) == 1
    assert len(_pairs(dispel(1_000), dispel(1_201))) == 2
    others = [
        dispel(1_000, aura=HEX),
        dispel(1_000, player=BOB),
        dispel(1_000, by=PET),
        dispel(1_000, spell=OTHER_CLEANSE),
    ]
    assert len(_pairs(dispel(1_000), *others)) == 5


def test_an_aura_with_only_its_removal_logged_has_no_time_on():
    events = scene_source(off(12_000), on(13_000), off(14_000)).events
    assert [applied_ms(s) for s in debuff_spans(events, [ALICE], [ROT], PULL_MS)] == [None, 13_000]
