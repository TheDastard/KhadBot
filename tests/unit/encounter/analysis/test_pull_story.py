"""
tests/unit/encounter/analysis/test_pull_story.py

A pull's story over the example night: every sentence rests on records that resolve, its names, times and counts are
theirs, and it never claims more than the rule found. Made-up causes cover the wordings the night doesn't show.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace

import pytest
from helpers.encounter.example_night import NightPull, example_night, example_pull

from khadbot.encounter.analysis.cause_limits import DEFAULT_STORY_LIMITS
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import BossGain, PullFacts
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.analysis.story_text import PullStory, Sentence, StoryChange, StoryPart, clock, clock_tenths, say
from khadbot.encounter.config_files import load_cooldowns

NIGHT = [p.pull.fight_id for p in example_night()]
WIPES = [f for f in NIGHT if f != 30]


def tell(p: NightPull, *, facts: PullFacts | None = None, cause: PullCause | None = None, **kw) -> PullStory:
    facts = facts or p.facts()
    return pull_story(p.pull_records(), facts, cause or pull_cause(facts), load_cooldowns("defensive"), **kw)


def sentences(s: PullStory) -> Iterator[Sentence]:
    yield s.verdict
    yield from s.detail
    for step in s.steps:
        yield from step.sentences
    yield from s.after
    for change in s.changes:
        yield change.why
        if change.check is not None:
            yield change.check


class Records:
    """What each ref of a pull's story resolves to: when it was, and the players it is about."""

    def __init__(self, p: NightPull) -> None:
        key, facts = p.pull.pull_key, p.facts()
        self.end = p.pull.duration_ms
        self.at: dict[str, set[int]] = {f"ev:{key}:pull": {self.end}}
        self.players: dict[str, set[int]] = {}
        self.dead = {d.ref for d in p.records.deaths}
        for d in p.records.deaths:
            self.at[d.ref], self.players[d.ref] = {d.t_ms}, {d.actor_id}
        for w in p.records.windows:
            self.at[w.ref] = {w.t_ms}
        for c in p.records.cooldowns:
            self.at[c.ref] = {c.t_ms}
        for m in p.records.mechanics:
            self.at[f"ev:{key}:mech:{m.mechanic_id}"] = set()
        for f in facts.failures:
            for ref in f.refs:
                self.at.setdefault(ref, set()).add(f.t_ms)
                self.players.setdefault(ref, set()).update(f.blamed)


# ---------------------------------------------------------------------------
# Grounding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_every_sentence_rests_on_records_that_resolve(fight):
    p = example_pull(fight)
    records = Records(p)
    for s in sentences(tell(p)):
        assert set(s.refs) <= set(records.at), s.text
        assert s.refs or any(x.kind == "health" for x in s.parts), s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_names_and_times_are_those_of_the_refs(fight):
    p = example_pull(fight)
    records = Records(p)
    for s in sentences(tell(p)):
        times = {t for ref in s.refs for t in records.at[ref]}
        players = {a for ref in s.refs for a in records.players.get(ref, ())}
        for x in s.parts:
            if x.kind == "player":
                assert int(x.id or 0) in players, s.text
            elif x.kind == "time":
                # A time known to the second is a health reading's; every other is a record's own.
                to_the_second = x.text == clock(x.t_ms or 0) and (x.t_ms or 0) % 1_000 == 0
                assert x.t_ms in times or to_the_second, s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_counts_of_players_are_those_of_the_deaths_cited(fight):
    p = example_pull(fight)
    records = Records(p)
    story = tell(p)
    for s in [story.verdict, *(q for step in story.steps if step.group == "end" for q in step.sentences)]:
        who = {a for ref in s.refs if ref in records.dead for a in records.players[ref]}
        said = [x.value for x in s.parts if x.kind == "count" and x.text.endswith(("player", "players"))]
        assert said[:1] in ([], [len(who)]), s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_the_verdict_names_what_the_short_cause_names(fight):
    """A list shows ``short`` and the pull's page the verdict: the same names, and unsure in both or in neither."""
    story = tell(example_pull(fight))
    verdict = "".join(x.text for x in story.verdict.parts)
    if story.basis == "cause":
        named = [x.text for source in story.sources for x in story.verdict.parts if x.id == source.id]
        assert story.short == " and ".join(dict.fromkeys(named))
        assert verdict.startswith("Probably") or story.sure or "added up" in verdict
        assert not (story.sure and verdict.startswith("Probably"))
    else:
        assert verdict.startswith({"facts": "No clear cause", "short": "Over in", "kill": "Killed in"}[story.basis])


@pytest.mark.parametrize("fight", NIGHT)
def test_health_and_the_living_are_read_when_they_say(fight):
    p = example_pull(fight)
    facts = p.facts()
    for s in sentences(tell(p, facts=facts)):
        for x in s.parts:
            if x.kind == "health":
                second = facts.seconds[(x.t_ms or 0) // 1_000]
                assert x.value in (second.avg_pct, second.living_pct), s.text
                assert x.text == f"{x.value:.0f}%" and clock(x.t_ms or 0) in s.text, s.text
            elif x.kind == "alive":
                assert x.value == facts.alive_at(x.t_ms or 0), s.text


def test_no_number_stands_outside_a_part():
    """A digit in plain text would be a number no page can link and no test can check."""
    for fight in NIGHT:
        for s in sentences(tell(example_pull(fight))):
            for x in s.parts:
                if x.kind == "text":
                    assert not re.search(r"\d", x.text) or "times" in x.text, s.text


# ---------------------------------------------------------------------------
# What a story claims
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", WIPES)
def test_a_story_claims_what_the_rule_found(fight):
    p = example_pull(fight)
    cause = pull_cause(p.facts())
    s = tell(p)
    assert (s.outcome, s.cause, s.sure) == ("wipe", cause.kind, cause.sure)
    assert s.basis == ("cause" if cause.kind else "short" if cause.reason == "short" else "facts")
    assert ("Probably" in s.verdict.text) == (cause.kind in ("failed", "mistakes", "heavy") and not cause.sure)
    assert len(s.steps) <= DEFAULT_STORY_LIMITS.steps and len(s.changes) <= DEFAULT_STORY_LIMITS.changes


def test_malignance():
    s = tell(example_pull(1))
    assert s.verdict.text == (
        "Probably lost to Malignance at 1:52.2: it killed or badly hurt 12 of the 13 players who died between 2:06.3 and 2:45.4."
    )
    assert s.short == "Malignance" and s.sources[0].id == "malignance"
    assert [x.group for x in s.steps] == ["before", "cause", "followed", "end"]
    assert s.steps[1].sentences[0].text == "Malignance finished casting at 1:52.2. The log charges no one."
    assert s.changes[0].mechanic_id == "malignance" and s.changes[0].authored


def test_damage_nobody_failed_is_timed_from_when_the_raid_was_last_fine():
    s = tell(example_pull(16))
    assert s.verdict.text.startswith("Probably lost to Caustic Explosion from 2:17: ")
    assert s.detail[0].text == "Living players averaged 84% health at 2:17 and 37% at 2:19."


def test_with_no_clear_cause_it_says_what_happened():
    s = tell(example_pull(23))
    assert s.verdict.text == "No clear cause: 16 players died between 1:54.0 and 1:59.2, to several things at once."
    assert (s.cause, s.sure, s.sources, s.short) == (None, False, [], "No clear cause")
    assert "cause" not in {x.group for x in s.steps}


def test_a_reset_is_one_sentence():
    s = tell(example_pull(6))
    assert s.verdict.text == "Over in 0:19.4." and s.short == "Reset"
    assert (s.steps, s.after, s.changes) == ([], [], [])


def test_a_kill_gives_its_closest_call():
    s = tell(example_pull(30))
    assert (s.outcome, s.basis, s.cause, s.short) == ("kill", "kill", None, "Killed")
    assert s.verdict.text == "Killed in 6:31.0. The closest call was Imbibe #5 at 6:00."
    assert "fell from 87% (5:59) to 22% (6:00)" in " ".join(q.text for q in s.steps[0].sentences)
    assert s.changes[0].text == "Press Rallying Cry before Imbibe #5." and s.changes[0].window_id == "imbibe"


def test_a_cooldown_that_may_have_been_back_is_asked_about():
    change = next(c for c in tell(example_pull(29)).changes if c.window_id)
    assert change.text == "Have a raid cooldown up for Imbibe #2."
    assert change.check is not None and change.check.text.startswith("Was ") and change.check.text.endswith("back?")


def test_no_change_names_a_player():
    names = {x.name for p in example_night() for x in p.players}
    for p in example_night():
        for change in tell(p).changes:
            assert not any(n in change.text for n in names)


def test_with_no_encounter_file_it_names_abilities_and_claims_no_failure():
    p = example_pull(16)
    found = p.facts()
    names = {k: replace(s, mechanic_id=None, window_id=None, ability_ids=(1,)) for k, s in found.sources.items()}
    facts = replace(found, failures=(), windows=(), mechanics={}, sources=names)
    records = replace(p.pull_records(), enc=None, windows=[], mechanics=[])
    s = pull_story(records, facts, pull_cause(facts), load_cooldowns("defensive"))
    assert s.verdict.text.startswith("Probably lost to Caustic Explosion") or s.basis == "facts"
    assert s.changes == [] and {x.kind for x in s.sources} <= {"ability"}
    assert not any("caught" in q.text or "charges" in q.text for q in sentences(s))


# ---------------------------------------------------------------------------
# Wordings the night doesn't show
# ---------------------------------------------------------------------------


@pytest.fixture
def dying() -> tuple[NightPull, PullFacts, PullCause]:
    """A pull of the night whose cause is swapped for another over the same deaths."""
    p = example_pull(9)
    facts = p.facts()
    return p, facts, replace(pull_cause(facts), failures=(), others=())


def test_an_enrage_says_which_boss_gained_it_and_when(dying):
    p, facts, c = dying
    gain = BossGain(100_000, f"ev:{p.pull.pull_key}:event:1", "Boss")
    facts = replace(facts, boss_gains={"malignance": (gain,)})
    s = tell(p, facts=facts, cause=replace(c, kind="enrage", t_ms=100_000, sure=True))
    assert s.verdict.text == "Lost to Malignance, which Boss gained at 1:40.0." and s.verdict.refs == [gain.ref]
    assert s.detail and s.detail[0].text in (facts.mechanics["malignance"].description or "")
    assert s.changes[0].mechanic_id == "malignance"
    unseen = tell(p, facts=replace(facts, boss_gains={}), cause=replace(c, kind="enrage", t_ms=100_000, sure=True))
    assert unseen.verdict.text == "Lost to Malignance, which was killing players from 1:40.0."


def test_pushed_off_says_how_many_and_what_shows_it(dying):
    p, facts, c = dying
    off = tuple(replace(d, off=True, raid_moved=11.2) for d in c.deaths)
    s = tell(p, facts=facts, cause=PullCause(kind="off", sure=True, t_ms=off[0].t_ms, deaths=off, hurt=off[:8]))
    assert s.verdict.text == "Lost when 8 players went off the platform from 1:59.7."
    assert "11 yards a second, faster than players run" in s.detail[0].text
    assert (s.short, s.changes) == ("Pushed off", [])


def test_a_called_wipe_claims_nothing(dying):
    p, facts, c = dying
    jumped = tuple(replace(d, unexplained=True, off=True) for d in c.deaths)
    s = tell(p, facts=facts, cause=PullCause(reason="called", t_ms=jumped[0].t_ms, deaths=jumped, hurt=jumped))
    assert s.verdict.text == (
        "The wipe looks called: 11 players died with no hit to explain it from 1:59.7, all off the platform."
    )
    assert (s.basis, s.cause, s.short) == ("facts", None, "Called")
    some = tell(p, facts=facts, cause=PullCause(reason="called", t_ms=jumped[0].t_ms, deaths=c.deaths, hurt=c.deaths))
    assert some.verdict.text.endswith("from 1:59.7.")


def test_what_threw_the_raid_off_is_named_with_how_many_it_threw(dying):
    p, facts, c = dying
    thrown = next(f for f in facts.failures if f.source == "malignance")
    cause = PullCause(
        kind="off", sources=("malignance",), sure=True, t_ms=thrown.t_ms, deaths=c.deaths, hurt=c.deaths[:8],
        failures=(thrown,),
    )  # fmt: skip
    s = tell(p, facts=facts, cause=cause)
    assert s.verdict.text == (
        "Lost to Malignance at 1:51.7: it threw 8 players off the platform, of the 11 who died between 1:59.7 and 2:38.0."
    )


# ---------------------------------------------------------------------------
# Raid cooldowns at a damage window
# ---------------------------------------------------------------------------

SPIRIT_LINK, AURA_MASTERY = 98008, 31821  # both in the defensive registry; Imbibe #2 of fight 29 had none up


def with_active(active: list[int], needs: int) -> NightPull:
    """Fight 29 as if Imbibe #2 had hit with these raid cooldowns up and needed this many."""
    p = example_pull(29)
    windows = [
        w.model_copy(update={"defensive_cooldowns_active": active, "expected_defensive_cooldowns": needs,
                             "covered": len(active) >= needs, "defensive_cooldowns_late": []})
        if (w.window_id, w.occurrence) == ("imbibe", 2) else w
        for w in p.records.windows
    ]  # fmt: skip
    return p.model_copy(update={"records": p.records.model_copy(update={"windows": windows})})


def imbibe(s: PullStory) -> tuple[str, StoryChange]:
    step = next(x for x in s.steps if x.subject.kind == "window")
    return step.sentences[0].text, next(c for c in s.changes if c.window_id == "imbibe")


def test_a_window_with_no_raid_cooldown_up_says_so():
    said, change = imbibe(tell(with_active([], 2)))
    assert said == "Imbibe #2 hit at 1:48.0 with no raid cooldown up; it needs 2."
    assert change.text == "Have 2 raid cooldowns up for Imbibe #2."
    said, change = imbibe(tell(with_active([], 1)))
    assert said == "Imbibe #2 hit at 1:48.0 with no raid cooldown up."
    assert change.text == "Have a raid cooldown up for Imbibe #2."


def test_a_window_with_too_few_up_names_them_and_how_many_it_needs():
    """Neither spell was cast in the pull, so their names can't come from a cast row."""
    said, change = imbibe(tell(with_active([SPIRIT_LINK], 2)))
    assert said == "Imbibe #2 hit at 1:48.0 with only Spirit Link Totem up; it needs 2."
    assert change.text == "Have 2 raid cooldowns up for Imbibe #2."
    said, _ = imbibe(tell(with_active([SPIRIT_LINK, AURA_MASTERY], 3)))
    assert said == "Imbibe #2 hit at 1:48.0 with only Spirit Link Totem and Aura Mastery up; it needs 3."


def test_no_reason_says_none_was_up_when_one_was():
    p = with_active([SPIRIT_LINK], 2)
    bare = [w.model_copy(update={"ready_unused": [], "spent_before": []}) for w in p.records.windows]
    p = p.model_copy(update={"records": p.records.model_copy(update={"windows": bare})})
    _, change = imbibe(tell(p))
    assert change.why.text == "Only Spirit Link Totem was up when it hit at 1:48.0."


def test_the_window_cause_tells_how_far_it_fell_short():
    p = with_active([SPIRIT_LINK], 2)
    facts = p.facts()
    w = next(w for w in facts.windows if (w.window_id, w.occurrence) == ("imbibe", 2))
    cause = replace(pull_cause(facts), kind="window", sources=(w.source,), t_ms=w.t_ms, failures=(), window=w)
    step = next(x for x in tell(p, facts=facts, cause=cause).steps if x.group == "cause")
    assert step.sentences[0].text == "Imbibe #2 hit at 1:48.0 with only Spirit Link Totem up; it needs 2."


def test_a_window_that_deaths_added_up_to_stands_at_its_hit(dying):
    p, facts, c = dying
    first, last = c.deaths[0].t_ms, c.deaths[-1].t_ms
    w = replace(facts.windows[0], t_ms=(first + last) // 2, active=0)
    other = ("plague_froth", c.deaths[:3])
    s = tell(
        p, facts=facts, cause=replace(c, kind="spread", sources=(w.source,), t_ms=first, window=w, others=(other,))
    )
    step = next(x for x in s.steps if x.group == "cause")
    said = [part.t_ms for part in step.sentences[0].parts if part.kind == "time"]
    assert step.t_ms == w.t_ms != first and said == [w.t_ms]
    assert [x.t_ms for x in s.steps] == sorted(x.t_ms for x in s.steps)
    # What came before the hit doesn't read as following it.
    followed = next(x for x in s.steps if x.group == "followed")
    assert followed.t_ms == first < step.t_ms and " also " not in followed.sentences[0].text


def test_a_closest_call_names_a_raid_cooldown_with_no_cast_in_the_log():
    p = example_pull(30)
    windows = [
        w.model_copy(update={"defensive_cooldowns_active": [SPIRIT_LINK]}) if w.occurrence == 5 else w
        for w in p.records.windows
    ]
    unlogged = [c for c in p.records.cooldowns if c.spell_id != SPIRIT_LINK]
    p = p.model_copy(update={"records": p.records.model_copy(update={"windows": windows, "cooldowns": unlogged})})
    assert tell(p).steps[0].sentences[0].text == "Imbibe #5 hit with Spirit Link Totem up."


def test_a_tanks_death_and_the_melee_after_it(dying):
    p, facts, c = dying
    tank = c.deaths[0]
    s = tell(p, facts=facts, cause=replace(c, kind="tanks", sure=False, t_ms=tank.t_ms, tank=tank, hurt=c.deaths[1:5]))
    assert s.verdict.text == (
        f"Probably lost when {tank.name} died to Malignance at 1:59.7: "
        "melee hits then killed or badly hurt 4 more players."
    )
    assert s.short == "Tank died"


def test_a_window_uncovered_after_the_cause_began_followed_it(dying):
    p, facts, c = dying
    w = replace(facts.windows[0], t_ms=c.deaths[0].t_ms - 1_000, active=0)
    facts = replace(facts, windows=(w,))

    def group(began: int) -> str:
        story = tell(p, facts=facts, cause=replace(c, t_ms=began))
        return next(s.group for s in story.steps if s.subject.kind == "window")

    assert (group(w.t_ms), group(w.t_ms - 1)) == ("before", "followed")


@pytest.mark.parametrize(
    ("kind", "sources", "text"),
    [
        ("pair", ("malignance", "plague_froth"), "Probably lost to Malignance and Plague Froth together: they killed"),
        ("healing", ("malignance", "plague_froth"), "Healing fell behind from 1:50, mostly against Malignance and"),
        ("spread", ("malignance",), "Deaths added up from 1:50, most of all to Malignance: it killed"),
    ],
)  # fmt: skip
def test_the_weaker_answers(dying, kind, sources, text):
    p, facts, c = dying
    s = tell(p, facts=facts, cause=replace(c, kind=kind, sources=sources, sure=False, t_ms=c.healthy_ms))
    assert s.verdict.text.startswith(text)


# ---------------------------------------------------------------------------
# Sentences
# ---------------------------------------------------------------------------


def test_a_sentence_with_no_record_is_refused():
    with pytest.raises(ValueError, match="rests on no record"):
        say([], "The raid was tired.")
    assert say([], StoryPart(text="40%", kind="health", t_ms=0, value=40)).text == "40%"


def test_clocks_read_as_the_pages_do():
    assert [clock_tenths(t) for t in (0, 49, 50, 59_949, 59_950, 112_290)] == [
        "0:00.0", "0:00.0", "0:00.0", "0:59.9", "0:59.9", "1:52.2",
    ]  # fmt: skip
    assert [clock(t) for t in (0, 59_999, 60_000)] == ["0:00", "0:59", "1:00"]
    assert all(clock_tenths(t).startswith(clock(t)) for t in range(59_000, 61_100, 7))


def test_the_limits_shape_the_story_not_the_cause():
    p = example_pull(29)
    s = tell(p, limits=replace(DEFAULT_STORY_LIMITS, changes=1, steps=2))
    assert len(s.changes) == 1 and len(s.steps) == 2
    assert s.verdict == tell(p).verdict
