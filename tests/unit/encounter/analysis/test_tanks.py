"""
tests/unit/encounter/analysis/test_tanks.py

Who held the bosses and what the swap mechanics did (``analysis.tank_hits``, ``analysis.tank_text``): on the example
night, whose ``views/night.json`` holds the spans, and on a few made-up cases.
"""

from __future__ import annotations

import re

from helpers.encounter.example_night import example_night, example_pull, night_views

from khadbot.encounter.analysis.cause_limits import TankLimits
from khadbot.encounter.analysis.tank_hits import TankFacts, stacks_mechanics, tank_facts
from khadbot.encounter.analysis.tank_text import PullTanks, pull_tanks
from khadbot.encounter.models import Actor

_GRADES = re.compile(r"\b(late|early|missed|wasted|should)\b", re.IGNORECASE)


def _records(fight: int):
    r = example_pull(fight).pull_records()
    bosses = night_views()[fight].bosses
    r.actors.extend(
        Actor(actor_id=i, name=name, kind="boss", wcl_type="NPC", sub_type="Boss", owner_id=None, game_id=None)
        for i, name in bosses.items()
    )
    return r


def _facts(fight: int, limits: TankLimits | None = None) -> tuple:
    r = _records(fight)
    held = night_views()[fight]
    wanted = stacks_mechanics(r)
    occurrences = [o for o in example_pull(fight).mechanic_occurrences if o.mechanic_id in wanted]
    limits = limits or TankLimits()
    found = tank_facts(r, held.bands, held.taunts, occurrences, held.defensives, limits=limits)
    return r, found, limits


def _served(fight: int, limits: TankLimits | None = None) -> PullTanks:
    r, found, limits = _facts(fight, limits)
    return pull_tanks(r, found, limits=limits)


def test_the_bands_add_up_to_the_digest_on_every_pull_of_the_night():
    for p in example_night():
        got = _served(p.pull.fight_id)
        summary = {a.npc: a for a in p.records.digest.aggro}
        assert {b.npc: b.swings for b in got.bosses} == {name: a.swings for name, a in summary.items()}
        for boss in got.bosses:
            swung = {h.player: h.swings for h in boss.holders if h.swings}
            assert {t.name: t.swings for t in summary[boss.npc].targets}.items() <= swung.items()
            assert {h.player: h.taunts for h in boss.holders if h.taunts} == summary[boss.npc].taunts


def test_the_kill_has_one_dripping_fangs_on_a_player_who_still_had_it():
    got = _served(30)
    assert got.answer.text == "1 of 14 Dripping Fangs landed on a player who still had it."
    assert [(r.mechanic_id, r.limit, r.hits, r.past) for r in got.rules] == [("dripping_fangs", 1, 14, 1)]
    [past] = [h for h in got.hits if h.past]
    assert (past.player, past.stacks, past.t_ms) == ("Shinrael", 2, 346105)
    [moment] = got.moments
    assert [s.words.text for s in moment.steps] == [
        "Shinrael took Dripping Fangs and had 1 stack.",
        "Mekerakesh taunted Vashnik.",
        "Shinrael taunted Vashnik back.",
        "Dripping Fangs landed on Shinrael again, for 2 stacks.",
        "Mekerakesh taunted Vashnik 3.5 s after it.",
    ]
    assert moment.note is None


def test_a_stacks_rule_the_raid_deals_with_is_not_the_tanks():
    assert _served(30, TankLimits(holder_share=1.01)).rules == []
    got = _served(30, TankLimits(holder_share=1.01))
    assert got.hits == [] and got.moments == []
    assert got.answer.text == "Mekerakesh took 70 of Vashnik's 103 swings and Shinrael took 33."
    assert got.limits.holder_share == 1.01


def test_a_pull_with_one_swing():
    assert _served(6).detail[-1].text == "Mekerakesh took Vashnik's only swing."


def test_only_defensives_running_as_the_hit_landed_are_listed():
    _, found, _ = _facts(30)
    assert any(h.up for h in found.hits)
    for h in found.hits:
        assert all(d.on == h.player_id and d.t_ms <= h.t_ms <= d.end_ms for d in h.up)


def test_no_sentence_grades_anyone():
    for p in example_night():
        got = _served(p.pull.fight_id)
        told = [got.answer, *got.detail]
        for m in got.moments:
            told += [m.answer, *(s.words for s in m.steps), *([m.note] if m.note else [])]
        for s in told:
            assert not _GRADES.search(s.text), s.text


def test_without_threat_data_nobody_is_said_to_hold_a_boss():
    r = _records(30)
    got = pull_tanks(r, TankFacts((), (), (), (), ()))
    assert not got.threat_read and got.bosses == [] and got.detail == []
    assert got.answer.text == "The log shows no boss swinging at a player, so who held one isn't known."
