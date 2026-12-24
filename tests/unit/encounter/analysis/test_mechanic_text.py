"""
tests/unit/encounter/analysis/test_mechanic_text.py

A pull's mechanic list as served, over the example night: what it says rests on records, its numbers are served beside
it, and it never hides how many failures it leaves out, calls a mechanic clean the log can't clear, or names a player
where the rule charges no one.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from types import SimpleNamespace

import pytest
from helpers.encounter.example_night import NightPull, example_night, example_pull
from test_mechanic_list import LIMITS, NEVER, listed, one, story_of, times
from test_occurrences import begin, dies_, done, on
from test_occurrences import row as event

from khadbot.encounter.analysis.cause_limits import MechanicLimits
from khadbot.encounter.analysis.mechanic_text import (
    NightFigures,
    PullMechanic,
    PullMechanics,
    _Words,
    limits_text,
    night_summary,
    pull_mechanics,
)
from khadbot.encounter.analysis.occurrences import basis
from khadbot.encounter.analysis.story_text import Sentence
from khadbot.encounter.config_files import FailureRule

NIGHT = [p.pull.fight_id for p in example_night()]


def told(p: NightPull, limits: MechanicLimits = LIMITS) -> PullMechanics:
    return pull_mechanics(p.pull_records(), listed(p, limits), story_of(p), limits)


def sentences(m: PullMechanics) -> Iterator[Sentence]:
    yield m.headline
    yield m.summary
    if m.largest_under:
        yield m.largest_under
    for x in m.mechanics:
        yield from x.text


def of(m: PullMechanics, mechanic_id: str) -> PullMechanic:
    return next(x for x in m.mechanics if x.mechanic_id == mechanic_id)


def said(x: PullMechanic) -> str:
    return " ".join(s.text for s in x.text)


# ---------------------------------------------------------------------------
# Every pull of the night
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_the_summary_always_says_how_many_are_left_out(fight):
    got = told(example_pull(fight))
    c = got.counts
    said = [p.value for p in got.summary.parts if p.kind == "count"]
    assert c.failures in said and c.under in said and (not c.stand_out or c.stand_out in said)
    assert "under the limits" in got.summary.text
    assert (got.largest_under is None) == (c.under == 0)
    biggest = max(got.mechanics, key=lambda m: m.under)
    assert got.largest_under and biggest.name in got.largest_under.text
    # The headline never counts failures or mechanics: a count there would read as all that went wrong.
    assert not re.search(r"failure|mechanics", got.headline.text)


@pytest.mark.parametrize("limits", [LIMITS, NEVER], ids=["default", "raised"])
@pytest.mark.parametrize("fight", NIGHT)
def test_every_number_said_is_served(fight, limits):
    got = told(example_pull(fight), limits)
    for m in got.mechanics:
        deaths = {len([d for d in m.deaths if d.after_wipe])}
        open_ = len([o for o in m.occurrences if o.outcome == "unresolved" and not o.after_wipe])
        served = {m.failures, m.failed, m.judged, open_, len([p for p in m.players if p.failures]), *deaths}
        for s in m.text:
            named = sum(p.kind == "player" for p in s.parts)
            for part in s.parts:
                if part.kind == "count" and part.text.endswith(" more"):  # names it leaves out
                    kills = [d for d in m.deaths if not d.after_wipe and d.blow == s.text.startswith("Killed")]
                    assert part.value == len({d.actor_id for d in kills}) - named, s.text
                elif part.kind == "count":
                    assert part.value in served, s.text
                elif part.kind == "text":
                    assert not re.search(r"\d", part.text), s.text
    assert PullMechanics.model_validate_json(got.model_dump_json()) == got


@pytest.mark.parametrize("fight", NIGHT)
def test_refs_are_the_pulls_its_mechanics_or_its_deaths(fight):
    p = example_pull(fight)
    key = p.pull.pull_key
    known = {f"ev:{key}:pull"} | {f"ev:{key}:mech:{m.mechanic_id}" for m in p.records.mechanics}
    known |= {d.ref for d in p.records.deaths}
    for s in sentences(told(p)):
        assert set(s.refs) <= known, s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_killed_is_only_said_of_the_killing_blow(fight):
    p = example_pull(fight)
    names = {x.name: x.actor_id for x in p.players}
    killer = {(d.player_id, d.killer) for d in p.facts().deaths}
    for m in told(p).mechanics:
        for s in m.text:
            for part in s.parts:
                if part.kind == "player":
                    blow = (names[part.text], m.mechanic_id) in killer
                    assert s.text.startswith("Killed " if blow else "Helped kill "), s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_nobody_is_charged_where_the_rule_charges_no_one(fight):
    for m in told(example_pull(fight)).mechanics:
        if m.rule is not None and not m.charges:
            assert m.why_no_one and not m.players
            assert not any(x.actor_id is not None and x.failures for o in m.occurrences for x in o.players)


@pytest.mark.parametrize("fight", NIGHT)
def test_a_failures_only_mechanic_has_no_rate_and_is_never_clean(fight):
    for m in told(example_pull(fight)).mechanics:
        if m.basis == "failures_only":
            assert m.group != "clean" and " of the " not in said(m)
            assert all(p.chances is None for p in m.players)
        assert "clean" not in said(m).lower()


@pytest.mark.parametrize("fight", NIGHT)
def test_occurrences_add_up_to_the_counts(fight):
    got = told(example_pull(fight))
    for m in got.mechanics:
        rows = [x for o in m.occurrences for x in o.players]
        assert sum(x.failures for x in rows) == m.failures
        assert sum(x.failures for x in rows if x.reason) == m.stand_out == m.failures - m.under
        assert sum(x.failures_after_wipe for x in rows) == m.after_wipe


def cells(m: PullMechanic) -> list[int]:
    """What each box before the wipe shows: the failures of one time it came up."""
    return [sum(x.failures for x in o.players) for o in m.occurrences if not o.after_wipe]


@pytest.mark.parametrize("fight", NIGHT)
def test_a_sentence_counts_the_failures_its_cells_show(fight):
    for m in told(example_pull(fight), NEVER).mechanics + told(example_pull(fight)).mechanics:
        if m.group == "listed":
            assert counted(m) == sum(cells(m)), said(m)


def counted(m: PullMechanic) -> int:
    """The failures ``how_often`` says, its first count; where it has none it says "once" or "the one time"."""
    how = next(s for s in m.text if re.search(r"failures? by|finished|uninterrupted|It ", s.text))
    return next((p.value for p in how.parts if p.kind == "count"), 1)


# ---------------------------------------------------------------------------
# Pulls a person can check
# ---------------------------------------------------------------------------


def test_the_last_wipe():
    got = told(example_pull(29))
    assert got.headline.text == "Malignance ended the pull."
    assert got.summary.text == (
        "43 failures before the wipe was decided: 22 stand out, and 21 more are under the limits."
    )
    assert got.largest_under.text == "Of the 21 under the limits, the most are Deadly Venom, 6 by 6 players."
    assert [m.mechanic_id for m in got.mechanics if m.group == "listed"] == [
        "malignance",
        "deadly_venom",
        "plague_froth",
        "plague_wave",
    ]
    assert said(of(got, "malignance")).endswith(
        "2 casts finished, in one set. 1 other set hadn't settled when the pull ended."
    )
    assert said(of(got, "deadly_venom")) == "Helped kill Kouw and Wilmer. 8 failures by 8 players, all at one time."


def test_the_kill():
    got = told(example_pull(30))
    assert got.headline.text == ("Dripping Fangs, Plague Froth and Plague Wave stand out; none of them killed anyone.")
    assert got.summary.text == "104 failures: 42 stand out, and 62 more are under the limits."


def test_a_reset_says_nothing_stands_out_and_still_counts():
    got = told(example_pull(6))
    assert got.headline.text == "No failed mechanic stands out."
    assert got.summary.text == ("5 failures before the wipe was decided: none stands out, and 5 are under the limits.")


def test_a_cause_the_story_is_unsure_of_stays_unsure():
    p = example_pull(1)
    assert not story_of(p).sure
    assert told(p).headline.text == "Malignance probably ended the pull."


def test_a_row_only_the_story_asks_for_says_so():
    froth = of(told(example_pull(1), NEVER), "plague_froth")
    assert (froth.group, froth.stand_out) == ("listed", 0)
    assert froth.text[0].text == "Each of its failures is under the limits, but Summary names it."


def test_the_limits_are_told_in_the_numbers_used():
    text = " ".join(
        limits_text(MechanicLimits(often_failures=9, own_failures=7, own_share=0.3, job_failures=5, job_share=0.8))
    )
    assert all(x in text for x in ("9 times", "7 times", "30%", "5 times", "80%"))


# ---------------------------------------------------------------------------
# Made-up pulls
# ---------------------------------------------------------------------------


def words_for(m) -> _Words:
    pull = SimpleNamespace(pull=SimpleNamespace(pull_key="A:1"), actors=[])
    return _Words(pull, [m], SimpleNamespace(sources=[], cause="none"), LIMITS)  # type: ignore[arg-type]


def test_when_one_mechanic_has_every_failure_under_the_limits_it_still_says_which():
    m = one({"rule": "any_hit"}, times(2), limits=NEVER)
    assert m.under == 2
    got = words_for(m).largest_under()
    assert got and got.text == f"All of those under the limits are {m.mechanic.name}, 2 by 1 player."


def how(rule: str, rows: list[dict], *, cutoff_ms: int | None = None, **failure) -> str:
    m = one({"rule": rule, **failure}, rows, cutoff_ms=cutoff_ms)
    words = words_for(m)
    return " ".join(s.text for s in words.mechanic(replace(m, group="listed")))


def stacks(t: int, player: int, n: int) -> dict:
    return event(t, "applydebuffstack", target=player, stack=n)


def cast_set(t: int, casts: int, finished: int) -> list[dict]:
    """``casts`` units that begin together, the first ``finished`` of them finishing and the rest killed."""
    units = range(1, casts + 1)
    ends = [done(t + 4000 + u, u) if u <= finished else dies_(t + 3000, u) for u in units]
    return [begin(t + u, u) for u in units] + ends


@pytest.mark.parametrize(
    ("sets", "completed", "interrupted"),
    [
        ([(3, 2)], "2 casts finished, in the only set.", "2 casts went uninterrupted, in the only set."),
        ([(3, 1), (2, 0)], "1 cast finished, in 1 of the 2 sets.", "1 cast went uninterrupted, in 1 of the 2 sets."),
        ([(3, 1), (2, 2)], "3 casts finished, in both sets.", "3 casts went uninterrupted, in both sets."),
        ([(2, 1)] * 3, "3 casts finished, in all 3 sets.", "3 casts went uninterrupted, in all 3 sets."),
        ([(1, 1), (1, 0)], "It finished casting 1 of the 2 times it came up.", "It was not interrupted 1 of the 2 times it came up."),
    ],
)  # fmt: skip
def test_casts_begun_together_are_counted_as_casts(sets, completed, interrupted):
    rows = [x for i, (casts, finished) in enumerate(sets) for x in cast_set(1000 + i * 10_000, casts, finished)]
    assert how("cast_completed", rows) == completed
    assert how("not_interrupted", rows) == interrupted


def test_casts_that_finish_after_the_wipe_are_not_said():
    assert how("cast_completed", cast_set(1000, 3, 2), cutoff_ms=5001) == "1 cast finished, in the only set."


def test_one_time_that_failed_twice_is_not_said_once():
    # Two bursts past the limit, joined into one time by the application between them.
    rows = [on(1000, 3), stacks(1100, 3, 2), on(2000, 4), stacks(2900, 4, 2), on(20_000, 3)]
    assert how("debuff_stacks_gt", rows, value=1) == "It stacked too high twice, in 1 of the 2 times it came up."
    assert how("debuff_stacks_gt", rows[:4], value=1) == "It stacked too high twice, at one time."


# ---------------------------------------------------------------------------
# A night
# ---------------------------------------------------------------------------

CAST = {"rule": "cast_completed"}
HIT = {"rule": "any_hit"}


def night(rule: dict, *, failed: int = 0, kill: int = 0, wipes: int = 16, kills: int = 1, **kw) -> str:
    n = NightFigures(wipes, kills, failed, kw.pop("after", 0), kill, kw.pop("judged", 20), **kw)
    return " ".join(s.text for s in night_summary(FailureRule.model_validate(rule), ["ev:TEST:1:pull"], n))


@pytest.mark.parametrize(
    ("got", "text"),
    [
        (night(HIT, failed=10), "Failed in 10 of 16 wipes, never on the kill."),
        (night(HIT, failed=10, kill=1), "Failed in 10 of 16 wipes and on the kill."),
        (night(HIT, failed=10, kill=1, kills=2), "Failed in 10 of 16 wipes and on 1 of 2 kills."),
        (night(HIT, failed=10, kills=2), "Failed in 10 of 16 wipes, never on a kill."),
        (night(HIT, failed=1, kills=0, wipes=1), "Failed in 1 of 1 wipe."),
        (night(HIT, kill=1, wipes=0), "Failed on the kill."),
        (night(HIT, wipes=0, kills=0), ""),
        (night(HIT), "No failure logged. The log shows this mechanic only when it is failed."),
        (night(CAST), "Never failed in the 20 times it came up."),
        (night(CAST, judged=1), "Not failed the one time it came up."),
        (night(CAST, judged=0), "It never came up before a pull was decided."),
        (
            night(CAST, after=1),
            "Never failed in the 20 times it came up. "
            "1 wipe failed it only after the pull was decided, which isn't counted.",
        ),
    ],
)
def test_how_a_mechanic_went_over_a_night(got, text):
    assert got == text


def test_malignance_over_the_night():
    """Only the figures from before each pull was decided: two more sets failed once their wipe was already lost."""
    pulls = [p for p in example_night() if not p.pull.kill]
    sets = [
        o
        for p in pulls
        for o in p.mechanic_occurrences
        if o.mechanic_id == "malignance" and o.outcome == "failed" and not o.after_wipe
    ]
    finished = tuple(int(o.measured or 0) for o in sets)
    text = night(CAST, failed=10, finished=finished, several=True)
    assert text == "Failed in 10 of 16 wipes, never on the kill. 7 of the 10 failed sets had just one cast finish."
    assert basis(FailureRule.model_validate(CAST)) == "all"
