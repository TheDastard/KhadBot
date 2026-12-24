"""
tests/unit/encounter/analysis/test_death_text.py

A pull's death verdicts as served, over the example night: each sentence rests on records that resolve, its numbers are
served beside it, and none names who else had a defensive ready or claims a cooldown would have saved anyone. Made-up
deaths cover the wordings the night doesn't show.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace

import pytest
from helpers.encounter.example_night import NightPull, example_night, example_pull

from khadbot.encounter.analysis.cause_limits import DEFAULT_DEATH_LIMITS as LIMITS
from khadbot.encounter.analysis.death_text import DeathVerdict, PullDeaths, pull_deaths
from khadbot.encounter.analysis.death_verdicts import BarHit, Charge, DeathFacts, Groups, Personal, grouped
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import Source, Window
from khadbot.encounter.analysis.story_text import Sentence

NIGHT = [p.pull.fight_id for p in example_night()]


def verdicts(p: NightPull, *, encounter: bool = True, limits=LIMITS) -> PullDeaths:
    """The pull's verdicts; without ``encounter``, as if the boss had no encounter file."""
    r, facts, found = p.pull_records(), p.facts(), p.death_facts
    if not encounter:
        r = replace(r, enc=None)
        facts = replace(facts, mechanics={}, failures=(), windows=())
        found = [replace(f, charges=()) for f in found]
    cause = PullCause() if p.pull.kill else pull_cause(facts)
    built = {x.actor_id for x in p.players if x.role_source == "build"}
    groups = grouped(facts, cause, kill=bool(p.pull.kill))
    return pull_deaths(r, facts, found, groups, with_builds=built, limits=limits)


def sentences(d: DeathVerdict) -> Iterator[Sentence]:
    yield d.reason
    yield from d.time.sentences
    yield from d.ready.sentences
    yield from d.hit.sentences


# ---------------------------------------------------------------------------
# Grounding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_every_sentence_rests_on_the_death_and_records_of_the_pull(fight):
    p = example_pull(fight)
    failed = {ref for f in p.facts().failures for ref in f.refs}
    failed |= {c.ref for f in p.death_facts for c in f.charges} | {w.ref for w in p.records.windows}
    for d in verdicts(p).deaths:
        for s in sentences(d):
            assert s.refs[0] == d.ref and set(s.refs[1:]) <= failed, s.text


def served(d: DeathVerdict) -> set[float]:
    """Every number of a verdict a sentence may use, as it would show it."""
    out: set[float] = {LIMITS.low_pct, d.ready.build_known}
    out |= {x for x in (d.time.below_ms, d.time.before_pct, d.time.blows, d.time.blows_amount) if x is not None}
    for s in d.hit.shares:
        out |= {s.share * 100, s.failures, d.t_ms - s.t_ms, s.players, s.living}
        out |= {x for x in (s.blow_pct, s.active, s.needs) if x is not None}
    if d.hit.window is not None:
        out |= {d.t_ms - d.hit.window.t_ms, d.hit.window.active, d.hit.window.needs}
    return out


@pytest.mark.parametrize("fight", NIGHT)
def test_every_number_said_is_served(fight):
    for d in verdicts(example_pull(fight)).deaths:
        for s in sentences(d):
            for part in s.parts:
                if part.kind == "count":
                    assert part.value in served(d), s.text
                elif part.kind == "text":
                    assert not re.search(r"\d", part.text), s.text


@pytest.mark.parametrize("fight", NIGHT)
def test_nobody_is_named_and_nothing_would_have_saved_them(fight):
    """Not the player either: the row has their name."""
    p = example_pull(fight)
    names = {x.name for x in p.players}
    for d in verdicts(p).deaths:
        for s in sentences(d):
            assert not any(x.kind == "player" for x in s.parts)
            assert not names & set(re.findall(r"\w+", s.text)), s.text
            assert not re.search(r"would have (saved|lived|survived)|should have|fault", s.text), s.text


# ---------------------------------------------------------------------------
# What is served
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_counts_and_groups(fight):
    p = example_pull(fight)
    got = verdicts(p)
    c = got.counts
    assert [d.ref for d in got.deaths] == [d.ref for d in p.records.deaths]
    assert c.before + c.collapse + c.after == len(got.deaths)
    assert c.avoidable + c.raid + c.survivable + c.check + c.none + c.not_judged == len(got.deaths)
    assert Counter(d.verdict for d in got.deaths)[None] == c.not_judged
    for d in got.deaths:
        assert (d.verdict is None) == (got.judged_to_ms is not None and d.t_ms > got.judged_to_ms)
        assert d.verdict is not None or d.group == "after"
    assert PullDeaths.model_validate_json(got.model_dump_json()) == got


def test_a_death_after_the_pull_was_decided_keeps_its_checks():
    dastard = next(d for d in verdicts(example_pull(29)).deaths if d.group == "after")
    assert (dastard.verdict, dastard.reason.text) == (None, "The pull was already decided.")
    assert dastard.time.sentences and dastard.ready.sentences and dastard.hit.sentences


@pytest.mark.parametrize("fight", NIGHT)
def test_with_no_encounter_file_no_failure_is_known(fight):
    """And so nobody can be at fault, whatever the pull."""
    got = verdicts(example_pull(fight), encounter=False)
    assert not got.has_encounter_file
    assert {d.verdict for d in got.deaths} <= {"survivable", "check", "none", None}
    for d in got.deaths:
        assert d.hit.answer == "unknown" and not d.hit.shares and d.hit.window is None
        assert "failure did" not in d.reason.text


@pytest.mark.parametrize("fight", NIGHT)
def test_possibly_ready_is_only_ever_to_check(fight):
    for d in verdicts(example_pull(fight), encounter=False).deaths:
        long = {p.state for p in d.ready.personals if not p.short}
        assert d.verdict != "survivable" or "ready" in long
        assert d.verdict != "check" or ("maybe" in long and "ready" not in long)


def test_the_limits_are_served_and_the_callers():
    strict = replace(LIMITS, own_share=0.9, raid_share=0.9)
    got = verdicts(example_pull(29), limits=strict)
    assert got.limits == strict
    assert got.counts.raid < verdicts(example_pull(29)).counts.raid
    for d in got.deaths:
        assert all(s.passed == (s.share >= 0.9 or (s.blow_pct or 0) >= 90) for s in d.hit.shares)


# ---------------------------------------------------------------------------
# Wording
# ---------------------------------------------------------------------------


def test_the_kills_one_death():
    (d,) = verdicts(example_pull(30)).deaths
    assert [s.text for s in sentences(d)] == [
        "Cloak of Shadows was ready and unused for Imbibe #5, a hit they could plan for. The log can't say whether it "
        "would have been enough.",
        "They were at 86% health when 2 hits of Imbibe landed for 747,353.",
        "Ready and unused: Cloak of Shadows.",
        "Short ones ready: Crimson Vial and Feint.",
        "Ready in the raid to use on someone: Guardian Spirit.",
        "Imbibe #5, a known damage window, hit with 1 raid cooldown up.",
    ]


def test_the_raids_blow_outweighs_a_larger_share_of_their_own():
    kouw = next(d for d in verdicts(example_pull(29)).deaths if d.player.name == "Kouw")
    assert kouw.reason.text == (
        "Malignance, a failure charged to no one player, struck the killing blow, worth 51% of their full health with "
        "its overkill. "
        "Deadly Venom, a failure charged to them 7.1 s earlier, did 46% of the damage that killed them."
    )
    assert [(s.name, s.charged, s.passed) for s in kouw.hit.shares][:2] == [
        ("Malignance", "nobody", True),
        ("Deadly Venom", "self", True),
    ]


def tell(facts: dict, *, killer: str | None = "deadly_venom", windows=(), built=True, **death) -> DeathVerdict:
    """The kill's one death with other facts, as ``DeathFacts`` fields."""
    p = example_pull(30)
    pf = p.facts()
    (d,), (f,) = pf.deaths, p.death_facts
    d = replace(d, killer=killer, **death)
    named = {"deadly_venom": Source("deadly_venom", "Deadly Venom"), "malignance": Source("malignance", "Malignance")}
    f = DeathFacts(d.ref, 1, **{"bar": (BarHit(d.t_ms, killer, 100.0),), "below_ms": 5_000, **facts})
    pf = replace(pf, deaths=(d,), windows=tuple(windows), sources={**pf.sources, **named})
    known = {d.player_id} if built else set()
    return pull_deaths(p.pull_records(), pf, [f], Groups({d.ref: "before"}), with_builds=known).deaths[0]


def charge(source: str, ago: int, charged: str, players: int = 1) -> Charge:
    return Charge(source, 360_192 - ago, f"ev:PXtykQ9xrwgJ81h3:30:event:{ago}", charged, players, 20)


@pytest.mark.parametrize(
    ("made", "text"),
    [
        (charge("deadly_venom", 50, "self"),
         "Deadly Venom, a failure charged to them, did 100% of the damage that killed them."),
        (charge("deadly_venom", 3_000, "other"),
         "Deadly Venom, a failure charged to another player, did 100% of the damage that killed them."),
        (charge("deadly_venom", 0, "self", 12),
         "Deadly Venom, charged to 12 of the 20 players alive at once, did 100% of the damage that killed them."),
    ],
)  # fmt: skip
def test_whose_failure(made, text):
    assert tell({"charges": (made,)}).reason.text == text


@pytest.mark.parametrize(
    ("charged", "source", "text"),
    [
        (("self", "self"), "deadly_venom", "Deadly Venom, 2 failures charged to them, did 70%"),
        (("nobody", "nobody"), "malignance", "Malignance, 2 failures charged to no one player, did 70%"),
        (("other", "nobody"), "malignance", "Malignance, 2 failures, none theirs, did 70%"),
    ],
)
def test_several_failures_of_one_mechanic(charged, source, text):
    """They add up, and one more that did nothing isn't counted."""
    at = 360_192
    bar = (BarHit(at - 9_000, source, 30.0), BarHit(at - 4_000, source, 40.0), BarHit(at, "ability:melee", 30.0))
    made = [charge(source, ago, who) for ago, who in zip((9_000, 4_000), charged, strict=True)]
    d = tell({"bar": bar, "charges": (*made, charge(source, 1_000, charged[0]))}, killer="ability:melee")
    assert d.reason.text == f"{text} of the damage that killed them."
    (s,) = d.hit.shares
    assert (s.failures, s.t_ms, s.refs) == (2, at - 9_000, [c.ref for c in made])


def test_a_blow_that_alone_would_have_killed():
    bar = (BarHit(355_000, "ability:melee", 90.0), BarHit(360_192, "deadly_venom", 10.0))
    d = tell({"bar": bar, "blow_pct": 152.3, "charges": (charge("deadly_venom", 0, "self"),)})
    assert d.verdict == "avoidable"
    assert d.reason.text == (
        "Deadly Venom, a failure charged to them, struck the killing blow, worth 152% of their full health with its "
        "overkill."
    )


@pytest.mark.parametrize(
    ("active", "text"),
    [(0, "Imbibe #1, hit 2.0 s earlier with no raid cooldown up, did 100% of the damage that killed them."),
     (1, "Imbibe #1, hit 2.0 s earlier with only 1 raid cooldown up; it needs 2, did 100% of the damage that killed them.")],
)  # fmt: skip
def test_a_damage_window_short_of_cooldowns(active, text):
    w = Window("window:imbibe", "ev:PXtykQ9xrwgJ81h3:30:win:imbibe:1", "imbibe", 1, 358_192, active=active, needs=2)
    d = tell({}, killer="window:imbibe", windows=[w])
    assert (d.verdict, d.reason.text) == ("raid", text)


WALL, CLOAK = Personal(1, "Wall", "ready", "cast", False), Personal(2, "Cloak", "ready", "cast", False)


@pytest.mark.parametrize(
    ("facts", "word", "text"),
    [
        ({"personals": (WALL, CLOAK)}, "survivable",
         "Wall and Cloak were ready and unused, and they were below 90% health for 5.0 s. The log can't say whether "
         "either would have been enough."),
        ({"personals": (replace(WALL, state="maybe"),)}, "check",
         "Wall may have been ready, and they were below 90% health for 5.0 s. The log can't say whether it was back."),
        ({"personals": (WALL,), "below_ms": 200}, "none",
         "No one failure did enough of the damage. Wall was ready, but there was no time to react."),
        ({"personals": (WALL,), "below_ms": None}, "none",
         "No one failure did enough of the damage. Wall was ready, but the log can't say if there was time."),
        ({}, "none", "No one failure did enough of the damage, and the log shows no long defensive ready."),
        ({"bar": ()}, "none", "No hit in the log explains this death."),
    ],
)  # fmt: skip
def test_the_other_reasons(facts, word, text):
    d = tell(facts)
    assert (d.verdict, d.reason.text) == (word, text)


@pytest.mark.parametrize(("state", "answer", "was"), [("ready", "yes", "was"), ("maybe", "maybe", "may have been")])
def test_one_they_had_just_used_and_had_again(state, answer, was):
    """Neither unused, nor nothing ready."""
    d = tell({"personals": (replace(WALL, state=state, used=True),)})
    said = f"They had just used Wall, and it {was} ready again."
    assert (d.verdict, d.ready.answer, [s.text for s in d.ready.sentences]) == ("none", answer, [said])
    assert d.reason.text == (
        f"No one failure did enough of the damage. {said}"
        if state == "ready"
        else "No one failure did enough of the damage, and the log shows no long defensive ready."
    )
    unused = tell({"personals": (replace(WALL, used=True), CLOAK)})
    assert [p.used for p in unused.ready.personals] == [True, False]
    assert unused.verdict == "survivable" and unused.reason.text.startswith("Cloak was ready and unused")


def test_a_life_too_short_to_ask_about():
    d = tell({"asked": False})
    assert (d.verdict, d.ready.answer, d.ready.life_too_short) == ("none", "unknown", True)
    assert d.reason.text == (
        "No one failure did enough of the damage. The log shows too little of this life to say what was ready."
    )
    assert [s.text for s in d.ready.sentences] == ["The log shows too little of this life to say what was ready."]


def test_a_fall():
    d = tell({"bar": ()}, killer=None, unexplained=True, off=True)
    assert (d.verdict, d.killer, d.hit.answer) == ("none", None, "unknown")
    assert d.reason.text == "No hit in the log explains this death. They were off the platform."


def test_nothing_ready_is_only_said_when_the_log_can_know():
    assert (tell({}).ready.answer, tell({}, built=False).ready.answer) == ("no", "unknown")
    assert "Their talents aren't stored" in tell({}, built=False).ready.sentences[0].text


def test_a_proc_decides_nothing_but_the_log_cannot_say_no():
    d = tell({"personals": (replace(WALL, state="proc"),)})
    assert (d.verdict, d.ready.answer, [p.state for p in d.ready.personals]) == ("none", "unknown", ["proc"])
    assert "brought one back early" in d.ready.sentences[0].text
    assert not any("Wall" in s.text for s in sentences(d))
