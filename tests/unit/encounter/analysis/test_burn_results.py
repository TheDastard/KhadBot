"""
tests/unit/encounter/analysis/test_burn_results.py

A pull's burn windows (``analysis.burn_results``, ``analysis.burn_text``) on the example night: how long each set of
venoms lived, which have no length, and what is said of a cooldown kept back.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest
from helpers.encounter.example_night import example_night, example_pull, night_views

from khadbot.encounter.analysis.burn_results import burn_results, raid_offensives
from khadbot.encounter.analysis.burn_text import PullBurnWindows, pull_burns
from khadbot.encounter.config_files import encfile_hash
from khadbot.encounter.evidence import EncounterData

_GRADES = re.compile(r"\b(late|early|missed|wasted|should)\b", re.IGNORECASE)


def _offensives():
    return EncounterData(None).cooldown_registries(3455)[1]


def _served(r, stored: bool = True) -> PullBurnWindows:
    openings = night_views()[r.pull.fight_id].set_openings
    found = burn_results(r, raid_offensives(_offensives()), openings=openings)
    return pull_burns(r, found, enemy_damage_stored=stored)


def _words(got: PullBurnWindows) -> list[str]:
    out = [got.answer, *got.detail]
    for w in got.windows:
        out += [w.answer, *w.detail, *(c.words for c in (*w.held, *w.cast_before) if c.words)]
    return [s.text for s in out]


def test_a_set_still_up_at_the_kill_has_no_length():
    got = _served(example_pull(30).pull_records())
    assert [(w.occurrence, w.length_ms and round(w.length_ms / 1000), w.unfinished) for w in got.windows] == [
        (1, 30, None),
        (2, 39, None),
        (3, 39, None),
        (4, 48, None),
        (5, None, "kill"),
    ]
    assert got.answer.text == "Living venoms #1 lived 30 seconds and #4 lived 48."
    assert got.detail[0].text == "Living venoms #5 was still up at the kill, so how long it lived isn't a result."
    last = got.windows[-1]
    assert last.answer.text == got.detail[0].text
    assert not re.search(r"lived \d", " ".join([last.answer.text, *(s.text for s in last.detail)]))


@pytest.mark.parametrize("fight", [1, 7, 16])
def test_a_set_split_by_a_quiet_venom_has_no_length_on_either_side(fight):
    got = _served(example_pull(fight).pull_records())
    # The second occurrence is the first set's venoms hitting again: no Imbibe opens it.
    assert [(w.occurrence, w.length_ms, w.unfinished) for w in got.windows[:2]] == [
        (1, None, "split"),
        (2, None, "split"),
    ]
    said = "Living venoms #1 and #2 have no length: a set's adds went quiet and hit again, which splits it in two."
    assert said in [s.text for s in got.detail]
    assert not re.search(r"#[12] lived", got.answer.text)


def test_no_other_set_of_the_night_is_split():
    split = {
        (p.pull.fight_id, w.occurrence)
        for p in example_night()
        for w in _served(p.pull_records()).windows
        if w.unfinished == "split"
    }
    assert split == {(fight, n) for fight in (1, 7, 16) for n in (1, 2)}


def test_through_an_optimal_window_a_cooldown_kept_back_is_a_question():
    held = [c for p in example_night() for w in _served(p.pull_records()).windows for c in w.held]
    assert held
    for c in held:
        assert c.question
        assert c.words is not None and c.words.text.startswith("Was there a reason to keep ")


def test_a_critical_window_states_what_the_log_shows():
    p = example_pull(18)
    r = p.pull_records()
    enc = r.enc.model_copy(
        update={"burn_windows": [w.model_copy(update={"stakes": "critical"}) for w in r.enc.burn_windows]}
    )
    r = replace(r, enc=enc, burns=[b.model_copy(update={"stakes": "critical"}) for b in r.burns])
    held = [c for w in _served(r).windows for c in w.held]
    assert held and not any(c.question for c in held)
    assert held[0].words is not None and held[0].words.text.endswith("and did not cast it.")


def test_no_sentence_grades_a_cooldown():
    for p in example_night():
        for text in _words(_served(p.pull_records())):
            assert not _GRADES.search(text), text


def test_raid_wide_offensives_are_not_listed_as_cast_before():
    raid = raid_offensives(_offensives())
    assert raid
    listed = {c.spell_id for p in example_night() for w in _served(p.pull_records()).windows for c in w.cast_before}
    assert listed and not listed & raid


def test_enemy_damage_is_only_reported_as_stored_or_not():
    r = example_pull(30).pull_records()
    assert _served(r, stored=False).damage_by_target == "not_stored"
    assert _served(r, stored=True).damage_by_target == "not_shown"


def test_saying_a_window_ends_with_its_adds_changes_no_hash():
    enc = example_pull(30).pull_records().enc
    assert any(w.ends_with_adds for w in enc.burn_windows)
    plain = enc.model_copy(
        update={"burn_windows": [w.model_copy(update={"ends_with_adds": False}) for w in enc.burn_windows]}
    )
    assert encfile_hash(plain) == encfile_hash(enc)


def test_a_window_that_does_not_end_with_its_adds_has_no_length():
    r = example_pull(30).pull_records()
    enc = r.enc.model_copy(
        update={"burn_windows": [w.model_copy(update={"ends_with_adds": False}) for w in r.enc.burn_windows]}
    )
    got = _served(replace(r, enc=enc))
    assert [(w.length_ms, w.unfinished) for w in got.windows] == [(None, None)] * 5
    assert got.answer.text == "Living venoms opened 5 times in this pull."
