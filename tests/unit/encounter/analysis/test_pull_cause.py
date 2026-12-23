"""
tests/unit/encounter/analysis/test_pull_cause.py

What ended a wipe: the example night's sixteen wipes give the causes a person read from their logs, and made-up pulls
show each step of the rule firing and just missing.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from helpers.encounter.example_night import example_night, example_pull

from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS
from khadbot.encounter.analysis.health import RaidSecond
from khadbot.encounter.analysis.pull_cause import is_enrage, pull_cause
from khadbot.encounter.analysis.pull_facts import MELEE, BossGain, Death, Failure, PullFacts, Source, Window
from khadbot.encounter.config_files import FailureRule, Mechanic

# ---------------------------------------------------------------------------
# The example night
# ---------------------------------------------------------------------------

# Fight: kind (or why none), sources, when it began, stated rather than "Probably", players hurt of those who died.
NIGHT = {
    1: ("failed", ["malignance"], 112_290, False, 12, 13),
    2: ("failed", ["malignance"], 112_545, False, 5, 6),
    6: ("short", [], None, False, 0, 0),
    7: ("failed", ["malignance"], 196_536, True, 7, 7),
    9: ("failed", ["malignance"], 111_712, True, 11, 11),
    11: ("failed", ["malignance"], 111_907, False, 10, 11),
    16: ("heavy", ["caustic_explosion"], 137_000, False, 9, 9),
    18: ("heavy", ["window:imbibe"], 359_000, True, 5, 5),
    21: ("failed", ["malignance"], 280_003, True, 13, 14),
    22: ("failed", ["malignance"], 112_692, False, 8, 10),
    23: ("mixed", [], None, False, 0, 16),
    24: ("mistakes", ["plague_wave"], 60_212, True, 7, 12),
    26: ("mistakes", ["plague_froth"], 172_022, True, 6, 8),
    27: ("failed", ["catalytic_bile_unsoaked"], 81_169, True, 15, 16),
    28: ("failed", ["malignance"], 112_030, False, 9, 10),
    29: ("failed", ["malignance"], 111_930, True, 12, 13),
}


@pytest.mark.parametrize("fight", NIGHT)
def test_the_example_nights_wipes(fight):
    c = pull_cause(example_pull(fight).facts())
    assert (c.kind or c.reason, list(c.sources), c.t_ms, c.sure, len(c.hurt), len(c.deaths)) == NIGHT[fight]


def test_every_wipe_of_the_night_is_expected():
    assert set(NIGHT) == {p.pull.fight_id for p in example_night() if not p.pull.kill}


# ---------------------------------------------------------------------------
# Made-up pulls
# ---------------------------------------------------------------------------

PLAYERS = tuple(range(1, 21))
TANK = 1
KEY = "ev:TEST:1"

# Failing "slam" is nobody's fault, failing "puddle" a player's; "enrage_buff" is a boss's enrage.
ALL = ["normal", "heroic", "mythic"]
MECHANICS = {
    "slam": Mechanic(id="slam", name="Slam", ability_ids=[1], difficulties=ALL, kind="soak", description="Soak it.",
                     failure=FailureRule(rule="soak_count_lt", value=3)),
    "puddle": Mechanic(id="puddle", name="Puddle", ability_ids=[2], difficulties=ALL, kind="avoidable", description="Avoid it.",
                       failure=FailureRule(rule="any_hit")),
    "enrage_buff": Mechanic(id="enrage_buff", name="Fury", ability_ids=[3], difficulties=ALL, kind="unavoidable", severity="high",
                            description="It ends the fight.", failure=FailureRule(rule="enemy_aura_applied")),
    "chip": Mechanic(id="chip", name="Chip", ability_ids=[4], difficulties=ALL, kind="unavoidable", severity="low"),
}  # fmt: skip


def death(n: int, t: int, player: int, fatal: dict[str, float], killer: str | None = None, **kw) -> Death:
    top = max(fatal, key=lambda s: fatal[s]) if fatal else None
    last = kw.pop("last", fatal)
    return Death(f"{KEY}:death:{n}", t, player, f"P{player}", killer or top, fatal, last, **kw)


def deaths(count: int, start: int, step: int, fatal: dict[str, float], *, first: int = 2, **kw) -> list[Death]:
    return [death(i + 1, start + i * step, first + i, fatal, **kw) for i in range(count)]


def pull(dead: list[Death], *, duration_ms: int = 120_000, low: dict[range, float] | None = None, **kw) -> PullFacts:
    """A pull of twenty players at full health, but for the seconds ``low`` gives."""
    seconds = [100.0] * (duration_ms // 1000 + 1)
    for span, pct in (low or {}).items():
        for s in span:
            seconds[s] = pct
    keys = {k for d in dead for k in d.fatal} | set(MECHANICS)
    return PullFacts(
        duration_ms=duration_ms,
        players=PLAYERS,
        tanks=frozenset({TANK}),
        deaths=tuple(sorted(dead, key=lambda d: d.t_ms)),
        seconds=tuple(RaidSecond(v, 20, v) for v in seconds),
        stretches=kw.pop("stretches", tuple({} for _ in range(duration_ms // 10_000))),
        mechanics=MECHANICS,
        sources={k: Source(k, k.title()) for k in keys},
        **kw,
    )


def failure(source: str, t: int, blamed: tuple[int, ...] = (), **kw) -> Failure:
    return Failure(source, t, (f"{KEY}:event:{t}",), frozenset(blamed), raid=not blamed, **kw)


def window(source: str, t: int, *, covered: bool) -> Window:
    return Window(source, f"{KEY}:win:{source}:1", source, 1, t, active=int(covered), needs=1)


BEAM = "ability:beam"
WAVE = "ability:wave"
FIRE = "ability:fire"


class TestWasItALoss:
    def test_a_short_pull_the_raid_survived_is_a_reset(self):
        c = pull_cause(pull(deaths(9, 20_000, 100, {"slam": 100}), duration_ms=29_000))
        assert (c.kind, c.reason, len(c.deaths)) == (None, "short", 9)

    def test_a_short_pull_is_judged_once_half_the_raid_died(self):
        dead = deaths(10, 20_000, 100, {"slam": 100})
        c = pull_cause(pull(dead, duration_ms=29_000, failures=(failure("slam", 19_900),)))
        assert (c.kind, c.sources, c.t_ms) == ("failed", ("slam",), 19_900)

    def test_a_short_pull_lost_to_damage_nobody_failed_is_still_a_reset(self):
        dead = deaths(10, 20_000, 100, {BEAM: 100})
        assert pull_cause(pull(dead, duration_ms=29_000)).reason == "short"
        assert pull_cause(pull(dead, duration_ms=30_000)).kind == "heavy"

    def test_deaths_no_hit_explains_are_a_called_wipe(self):
        dead = deaths(12, 60_000, 200, {}, unexplained=True)
        c = pull_cause(pull(dead))
        assert (c.kind, c.reason, c.t_ms, len(c.hurt)) == (None, "called", 60_000, 12)

    def test_not_called_when_hits_explain_enough_deaths_to_lose_it(self):
        dead = deaths(5, 60_000, 100, {BEAM: 100}) + deaths(9, 61_000, 100, {}, first=8, unexplained=True)
        assert pull_cause(pull(dead)).reason != "called"
        assert pull_cause(pull(dead[1:])).reason == "called"

    def test_too_few_dead_is_a_pull_that_ended(self):
        dead = deaths(5, 60_000, 100, {BEAM: 100})
        assert pull_cause(pull(dead[:4])).reason == "stopped"
        assert pull_cause(pull(dead)).kind == "heavy"
        assert pull_cause(pull([])).reason == "stopped"

    def test_of_two_collapses_the_bigger_counts_and_of_equals_the_later(self):
        first, second = deaths(5, 40_000, 100, {BEAM: 100}), deaths(5, 80_000, 100, {WAVE: 100}, first=10)
        assert pull_cause(pull(first + second)).sources == (WAVE,)
        one_more = death(20, 40_600, 19, {BEAM: 100})
        assert pull_cause(pull([*first, one_more, *second])).sources == (BEAM,)

    def test_a_player_brought_back_can_die_twice(self):
        dead = deaths(6, 60_000, 100, {BEAM: 100})
        again = replace(dead[0], ref=f"{KEY}:death:9", t_ms=61_000)
        facts = pull([replace(dead[0], back_ms=60_800), *dead[1:], again])
        assert (facts.dead_at(60_900), facts.dead_at(61_000)) == (5, 6)
        assert len(pull_cause(facts).deaths) == 7


class TestTwiceDead:
    def test_half_the_raid_is_dead_only_when_half_is_dead_at_once(self):
        """Five players die, are brought back and die again; the wave that ends the pull comes a minute later."""
        first = [replace(d, back_ms=22_000) for d in deaths(5, 20_000, 100, {WAVE: 100})]
        again = [replace(d, ref=f"{d.ref}b", t_ms=d.t_ms + 10_000, back_ms=35_000) for d in first]
        end = deaths(12, 90_000, 100, {BEAM: 100})
        c = pull_cause(pull([*first, *again, *end]))
        assert (c.sources, c.lost_ms, len(c.deaths)) == ((BEAM,), 90_900, 12)

    def test_never_half_dead_at_once_is_not_lost(self):
        back = [replace(d, back_ms=d.t_ms + 1_000) for d in deaths(12, 5_000, 1_500, {"slam": 100})]
        c = pull_cause(pull(back, duration_ms=29_000, failures=(failure("slam", 4_900),)))
        assert c.reason == "short"


class TestPushedOff:
    def off(self, count: int, moved: float, **kw) -> list[Death]:
        return deaths(count, 60_000, 200, {}, unexplained=True, off=True, raid_moved=moved, **kw)

    def test_the_raid_was_pushed_when_it_moved_faster_than_players_run(self):
        c = pull_cause(pull(self.off(8, 10.0)))
        assert (c.kind, c.sure, c.t_ms, len(c.hurt), c.sources) == ("off", True, 60_000, 8, ())

    def test_without_the_push_players_may_have_jumped(self):
        assert pull_cause(pull(self.off(8, 9.9))).reason == "called"

    def test_most_of_the_deaths_must_be_off_the_platform(self):
        hit = deaths(6, 60_050, 200, {BEAM: 60, WAVE: 40}, first=11)
        assert pull_cause(pull(self.off(9, 11.0) + hit)).kind == "off"
        assert pull_cause(pull(self.off(8, 11.0) + hit)).kind != "off"

    def test_a_failed_mechanic_that_hit_the_raid_threw_them(self):
        thrown = failure("slam", 59_000, hit=frozenset(PLAYERS[:10]))
        c = pull_cause(pull(self.off(8, 11.0), failures=(thrown,)))
        assert (c.kind, c.sources, c.t_ms) == ("off", ("slam",), 59_000)
        few = replace(thrown, hit=frozenset(PLAYERS[:9]))
        assert pull_cause(pull(self.off(8, 11.0), failures=(few,))).sources == ()

    def test_a_short_pull_has_no_known_edge(self):
        assert pull_cause(pull(self.off(12, 11.0)[:10], duration_ms=100_000)).kind == "off"
        assert pull_cause(pull([replace(d, t_ms=d.t_ms - 40_000) for d in self.off(12, 11.0)], duration_ms=29_000)).kind is None  # fmt: skip


class TestEnrage:
    def gained(self, t: int) -> dict:
        return {"boss_gains": {"enrage_buff": (BossGain(t, f"{KEY}:event:7", "Boss"),)}}

    def test_a_gain_just_before_the_deaths_is_the_cause(self):
        c = pull_cause(pull(deaths(8, 60_000, 100, {BEAM: 100}), **self.gained(58_000)))
        assert (c.kind, c.sources, c.t_ms, c.sure) == ("enrage", ("enrage_buff",), 58_000, True)

    def test_a_gain_once_the_raid_was_dying_is_not(self):
        dead = deaths(8, 60_000, 100, {BEAM: 100})
        assert pull_cause(pull(dead, **self.gained(61_000))).kind == "enrage"
        assert pull_cause(pull(dead, **self.gained(61_001))).kind == "heavy"

    def test_what_counts_as_an_enrage(self):
        fury = MECHANICS["enrage_buff"]
        assert is_enrage(fury) and is_enrage(replace_id(fury, "uncoiled_rage"))
        assert not is_enrage(fury.model_copy(update={"kind": "avoidable"}))
        assert not is_enrage(fury.model_copy(update={"severity": "medium"}))
        unruled = fury.model_copy(update={"failure": None})
        assert is_enrage(unruled) and not is_enrage(replace_id(unruled, "grim_execution"))


def replace_id(m: Mechanic, id_: str) -> Mechanic:
    return m.model_copy(update={"id": id_})


class TestTanks:
    def dying(self, meleed: int, others: int, **kw) -> PullFacts:
        tank = death(1, 60_000, TANK, {"ability:cleave": 60, MELEE: 40})
        melee = deaths(meleed, 62_000, 100, {MELEE: 100})
        rest = deaths(others, 63_000, 100, {BEAM: 40, WAVE: 30, FIRE: 30}, first=12)
        return pull([tank, *melee, *rest], **kw)

    def test_a_dead_tank_and_melee_hits_after(self):
        c = pull_cause(self.dying(4, 4))
        assert (c.kind, c.sources, c.t_ms, len(c.hurt)) == ("tanks", ("ability:cleave",), 60_000, 4)
        assert c.tank is not None and c.tank.player_id == TANK

    def test_too_few_meleed(self):
        assert pull_cause(self.dying(2, 6)).kind != "tanks"

    def test_the_tank_died_too_long_before(self):
        facts = self.dying(4, 4)
        early = replace(facts.deaths[0], t_ms=42_000)
        assert pull_cause(replace(facts, deaths=(early, *facts.deaths[1:]))).kind == "tanks"
        early = replace(early, t_ms=41_999)
        assert pull_cause(replace(facts, deaths=(early, *facts.deaths[1:]))).kind != "tanks"

    def test_a_mechanic_the_raid_failed_outranks_it(self):
        tank = death(1, 60_000, TANK, {MELEE: 100})
        dead = [tank, *deaths(8, 61_000, 100, {"slam": 50, MELEE: 50})]
        assert pull_cause(pull(dead)).kind == "tanks"
        assert pull_cause(pull(dead, failures=(failure("slam", 60_500),))).kind == "failed"


class TestOneSource:
    def test_failed_by_the_raid_or_by_players(self):
        dead = deaths(8, 60_000, 100, {"slam": 60, BEAM: 40})
        assert pull_cause(pull(dead, failures=(failure("slam", 59_500),))).kind == "failed"
        c = pull_cause(pull(dead, failures=(failure("slam", 59_500, (3, 4)),)))
        assert (c.kind, c.t_ms, len(c.failures)) == ("mistakes", 59_500, 1)

    def test_a_failure_can_only_have_started_what_came_after_it(self):
        dead = deaths(8, 60_000, 1_000, {"slam": 60, BEAM: 40})
        half = 63_000 + DEFAULT_LIMITS.after_first_half_ms
        assert pull_cause(pull(dead, failures=(failure("slam", half),))).kind == "failed"
        assert pull_cause(pull(dead, failures=(failure("slam", half + 1),))).kind == "heavy"

    def test_a_failure_all_fight_long_is_steady_damage(self):
        dead = deaths(8, 60_000, 100, {"slam": 60, BEAM: 40})
        often = tuple(failure("slam", t) for t in range(10_000, 59_000, 6_000))
        assert len(often) == 9 and pull_cause(pull(dead, failures=often)).kind == "heavy"
        assert pull_cause(pull(dead, failures=often[1:])).kind == "failed"

    def test_usual_damage_is_left_out(self):
        dead = deaths(8, 60_000, 100, {BEAM: 60, WAVE: 40})
        steady = tuple({BEAM: 60.0} for _ in range(12))
        assert pull_cause(pull(dead)).sources == (BEAM,)
        assert pull_cause(pull(dead, stretches=steady)).sources == (WAVE,)

    def test_a_window_with_no_raid_cooldown_up(self):
        dead = deaths(8, 60_000, 100, {"window:beam": 100})
        c = pull_cause(pull(dead, windows=(window("window:beam", 58_000, covered=False),)))
        assert (c.kind, c.t_ms) == ("window", 58_000) and c.window is not None
        assert pull_cause(pull(dead, windows=(window("window:beam", 58_000, covered=True),))).kind == "heavy"

    def test_damage_nobody_failed_began_when_the_raid_was_last_fine(self):
        c = pull_cause(pull(deaths(8, 60_000, 100, {BEAM: 100}), low={range(55, 61): 50.0}))
        assert (c.kind, c.t_ms, c.sure) == ("heavy", 54_000, True)

    def test_stated_only_with_a_high_enough_score(self):
        assert pull_cause(pull(deaths(8, 60_000, 100, {BEAM: 60, WAVE: 40}))).sure  # .6 of the damage, every kill
        killed_by_others = deaths(8, 60_000, 100, {BEAM: 60, WAVE: 40}, killer=WAVE)
        c = pull_cause(pull(killed_by_others))
        assert c.sources == (WAVE,) and c.sure
        third = deaths(8, 60_000, 100, {BEAM: 60, WAVE: 20, FIRE: 20}, killer=MELEE)
        c = pull_cause(pull(third))
        assert (c.sources, c.sure, c.score) == ((BEAM,), False, pytest.approx(0.3))

    def test_deaths_that_never_came_together_are_spread(self):
        c = pull_cause(pull(deaths(6, 20_000, 16_000, {BEAM: 100})))
        assert (c.kind, c.t_ms) == ("spread", 20_000)
        assert pull_cause(pull(deaths(6, 20_000, 15_000, {BEAM: 100}))).kind == "heavy"

    def test_melee_and_minor_mechanics_are_never_the_cause(self):
        assert pull_cause(pull(deaths(8, 60_000, 100, {MELEE: 60, "chip": 40}))).kind is None


class TestTheRest:
    def test_two_sources_together(self):
        dead = deaths(8, 60_000, 100, {BEAM: 25, WAVE: 24, FIRE: 18, "ability:rot": 17, "ability:bolt": 16}, killer=MELEE)  # fmt: skip
        c = pull_cause(pull(dead))
        assert (c.kind, c.sources, len(c.hurt)) == ("pair", (BEAM, WAVE), 8)
        less = deaths(8, 60_000, 100, {BEAM: 25, WAVE: 19, FIRE: 19, "ability:rot": 19, "ability:bolt": 18}, killer=MELEE)  # fmt: skip
        assert pull_cause(pull(less)).reason == "mixed"

    def test_healing_fell_behind(self):
        dead = deaths(8, 60_000, 100, {BEAM: 25, WAVE: 19, FIRE: 19, "ability:rot": 19, "ability:bolt": 18}, killer=MELEE)  # fmt: skip
        c = pull_cause(pull(dead, low={range(46, 61): 70.0}))
        assert (c.kind, c.sources, c.t_ms) == ("healing", (BEAM, WAVE), 45_000)
        assert pull_cause(pull(dead, low={range(47, 61): 70.0})).reason == "mixed"

    def test_other_sources_are_listed_when_they_hurt_enough(self):
        dead = deaths(8, 60_000, 100, {BEAM: 60, WAVE: 40}) + deaths(2, 61_000, 100, {BEAM: 60, FIRE: 40}, first=12)
        assert [(s, len(d)) for s, d in pull_cause(pull(dead)).others] == [(WAVE, 8)]


def test_other_limits_can_be_asked_for():
    facts = pull(deaths(8, 60_000, 100, {BEAM: 60, WAVE: 40}))
    assert pull_cause(facts, replace(DEFAULT_LIMITS, sure_score=0.9)).sure is False
    assert pull_cause(facts, replace(DEFAULT_LIMITS, short_ms=130_000, lost_share=0.4)).kind is None
