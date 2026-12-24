"""
tests/unit/encounter/analysis/test_death_verdicts.py

Whether a death could have been avoided: made-up deaths show each word of the rule and each limit just reached and just
missed, the example night the words a person can check against its log, and the synthetic pull the facts read from
events.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
from typing import get_args

import pytest
from helpers.encounter.events import make_events, make_pull
from helpers.encounter.example_night import example_night, example_pull
from test_availability import (
    ACTORS,
    ALPHA,
    BETA,
    BUILDS,
    DEFENSIVE,
    DODGE,
    GAMMA,
    GUARD,
    HEALER,
    OFFENSIVE,
    PLAYER_BUILDS,
    SHIELD,
    TANK,
    build,
    cast,
)
from test_pull_cause import ALL, KEY, MECHANICS, death, deaths, failure, pull, window
from test_pull_facts import ABILITIES, BEAM, BOSS, CALIBRATE, ENC, FRIENDLY, NOVA, SLAM, dies, hit

from khadbot.encounter.analysis.availability import Availability
from khadbot.encounter.analysis.cause_limits import DEFAULT_DEATH_LIMITS as LIMITS
from khadbot.encounter.analysis.death_verdicts import (
    CAUSED,
    BarHit,
    Charge,
    DeathFacts,
    External,
    Judgement,
    Personal,
    death_facts,
    grouped,
    judge,
)
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_facts import PullFacts, gather, pull_facts
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import CooldownBuilds, EncounterFile, FailureRule, Mechanic, RuleName

DIED = 60_000
SLAM_ID = "synth_slam"
CLAW = "ability:claw"
MECHS = MECHANICS | {
    "beam": Mechanic(id="beam", name="Beam", ability_ids=[5], difficulties=ALL, kind="avoidable", description="Aim it.",
                     failure=FailureRule(rule="per_cluster", blame={"by": "cast_target", "ability_id": 5})),
}  # fmt: skip


def bar(*hits: tuple[int, str, float]) -> tuple[BarHit, ...]:
    """Hits by how long before the death they landed; under a rule that judges each hit, all of them failed."""
    return tuple(BarHit(DIED - ago, source, pct, failed=True) for ago, source, pct in hits)


def charge(source: str, ago: int, charged: str = "self", players: int = 1, living: int = 20) -> Charge:
    return Charge(source, DIED - ago, f"{KEY}:event:{ago}", charged, players, living)


def personal(state: str = "ready", *, short: bool = False, name: str = "Barkskin") -> Personal:
    return Personal(1, name, state, "cast", short)


def verdict(
    hits: tuple[BarHit, ...],
    *charges: Charge,
    killer: str | None = None,
    windows=(),
    limits=LIMITS,
    unexplained: bool = False,
    **kw,
) -> Judgement:
    killer = killer or (hits[-1].source if hits else None)
    d = death(1, DIED, 2, {killer: 100.0} if killer else {}, killer, unexplained=unexplained)
    facts = replace(pull([d]), mechanics=MECHS, windows=tuple(windows))
    return judge(d, DeathFacts(d.ref, 1, hits, charges=charges, **{"below_ms": 5_000, **kw}), facts, limits)


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------


class TestAvoidable:
    @pytest.mark.parametrize(("share", "word"), [(40, "avoidable"), (39.9, "none")])
    def test_the_players_own_failure_needs_its_share(self, share, word):
        assert verdict(bar((900, "puddle", share), (0, CLAW, 100 - share)), charge("puddle", 900)).verdict == word

    def test_only_what_the_mechanic_did_from_the_failure_on_counts(self):
        j = verdict(bar((5_000, "puddle", 50), (100, "puddle", 30), (0, CLAW, 20)), charge("puddle", 100))
        assert (j.verdict, round(j.shares[0].share, 2)) == ("none", 0.3)

    def test_a_blow_that_alone_kills_counts_by_its_size(self):
        """The bar cuts the last hit to what was left; its size with overkill says it would have killed anyway."""
        hits, own = bar((900, CLAW, 80), (0, "puddle", 20)), charge("puddle", 0)
        assert verdict(hits, own, blow_pct=40).verdict == "avoidable"
        assert verdict(hits, own, blow_pct=39.9).verdict == "none"
        assert verdict(hits, own, blow_pct=90, killer=CLAW).verdict == "none"

    def test_a_ready_defensive_does_not_soften_it(self):
        j = verdict(bar((0, "puddle", 100)), charge("puddle", 0), personals=(personal(),))
        assert (j.verdict, j.deciding) == ("avoidable", ())

    @pytest.mark.parametrize("charged", ["other", "nobody"])
    def test_never_for_a_failure_charged_to_anyone_else(self, charged):
        j = verdict(bar((0, "beam", 100)), charge("beam", 0, charged))
        assert j.verdict == "raid"
        assert j.main is not None and not j.main.own

    def test_the_mechanic_the_player_and_another_both_failed_is_theirs(self):
        """Both charges are for the same damage, so the raid's can't outweigh the player's."""
        j = verdict(bar((0, "beam", 100)), charge("beam", 900, "other"), charge("beam", 0))
        assert (j.verdict, j.main and j.main.charge and j.main.charge.charged) == ("avoidable", "self")


class TestRaidProblem:
    @pytest.mark.parametrize(("share", "word"), [(40, "raid"), (39.9, "none")])
    def test_a_failure_of_the_raids_needs_its_share(self, share, word):
        assert verdict(bar((900, "slam", share), (0, CLAW, 100 - share)), charge("slam", 900, "nobody")).verdict == word

    def test_comes_before_survivable(self):
        j = verdict(bar((0, "slam", 100)), charge("slam", 0, "nobody"), personals=(personal(),))
        assert (j.verdict, j.deciding) == ("raid", ())

    @pytest.mark.parametrize(("own", "word"), [(51, "avoidable"), (50, "raid"), (49, "raid")])
    def test_the_larger_share_wins_and_a_tie_is_the_raids(self, own, word):
        hits = bar((900, "puddle", own), (0, "slam", 100 - own))
        assert verdict(hits, charge("puddle", 900), charge("slam", 0, "nobody")).verdict == word

    @pytest.mark.parametrize(
        ("players", "living", "word"), [(5, 10, "raid"), (4, 8, "avoidable"), (5, 11, "avoidable"), (10, 20, "raid")]
    )
    def test_a_failure_charged_to_half_the_living_is_the_raids(self, players, living, word):
        j = verdict(bar((0, "puddle", 100)), charge("puddle", 0, "self", players, living))
        assert (j.verdict, j.shares[0].mass) == (word, word == "raid")

    def test_a_damage_window_short_of_raid_cooldowns(self):
        hits = bar((500, "wave", 60), (0, CLAW, 40))
        assert verdict(hits, windows=[window("wave", DIED - 500, covered=False)]).verdict == "raid"
        assert verdict(hits, windows=[window("wave", DIED - 500, covered=True)]).verdict == "none"
        assert verdict(hits, windows=[window("wave", DIED - 20_001, covered=False)]).verdict == "none"

    def test_an_enrage(self):
        j = verdict(bar((0, "enrage_buff", 5)), personals=(personal(),))
        assert (j.verdict, j.enrage, j.main) == ("raid", True, None)


HIT = bar((0, CLAW, 100))


class TestSurvivableAndToCheck:
    @pytest.mark.parametrize(("ms", "word"), [(1_500, "survivable"), (1_499, "none"), (None, "none")])
    def test_needs_time(self, ms, word):
        assert verdict(HIT, personals=(personal(),), below_ms=ms).verdict == word

    @pytest.mark.parametrize("covered", [True, False])
    def test_or_a_known_damage_window(self, covered):
        """Under 40% of the bar here, so the window short of cooldowns isn't the raid's either."""
        hits = bar((900, CLAW, 70), (0, "wave", 30))
        w = window("wave", DIED - 100, covered=covered)
        j = verdict(hits, windows=[w], personals=(personal(),), below_ms=100)
        assert (j.verdict, j.planned, j.had_time) == ("survivable", w, False)

    def test_possibly_ready_is_never_survivable(self):
        j = verdict(HIT, personals=(personal("maybe"),))
        assert (j.verdict, [p.name for p in j.deciding]) == ("check", ["Barkskin"])

    def test_ready_for_certain_decides_over_possibly_ready(self):
        j = verdict(HIT, personals=(personal("maybe", name="Barkskin"), personal(name="Ice Block")))
        assert (j.verdict, [p.name for p in j.deciding]) == ("survivable", ["Ice Block"])

    @pytest.mark.parametrize(
        "kw",
        [
            {"personals": (personal(short=True),)},
            {"personals": (personal("maybe", short=True),)},
            {"personals": (personal("proc"),)},
            {"externals": (External(2, "Ironbark", 3),)},
        ],
    )
    def test_short_personals_procs_and_externals_decide_nothing(self, kw):
        assert verdict(HIT, **kw).verdict == "none"


class TestNoClearAnswer:
    def test_no_hit_explains_it(self):
        assert verdict((), personals=(personal(),)).verdict == "none"
        assert verdict(HIT, personals=(personal(),), unexplained=True).verdict == "none"

    def test_nothing_ready(self):
        assert verdict(HIT).verdict == "none"


@pytest.mark.parametrize(
    ("limit", "word"),
    [({"own_share": 0.6}, "survivable"), ({"own_share": 0.6, "time_ms": 6_000}, "none"), ({"mass_players": 1, "mass_share": 0.05}, "raid")],
)  # fmt: skip
def test_every_limit_is_the_callers(limit, word):
    hits, own = bar((900, "puddle", 50), (0, CLAW, 50)), charge("puddle", 900)
    assert verdict(hits, own, personals=(personal(),)).verdict == "avoidable"
    assert verdict(hits, own, personals=(personal(),), limits=replace(LIMITS, **limit)).verdict == word


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------


def split(facts: PullFacts, *, kill: bool = False) -> tuple[Counter, int | None]:
    g = grouped(facts, pull_cause(facts), kill=kill)
    assert set(g.group) == {d.ref for d in facts.deaths}
    return Counter(g.group.values()), g.judged_to_ms


class TestGroups:
    def test_no_deaths(self):
        assert split(pull([])) == (Counter(), None)

    def test_a_kill_has_no_collapse(self):
        assert split(pull(deaths(12, 60_000, 100, {"slam": 100})), kill=True) == (Counter(before=12), None)

    def test_a_reset_has_no_collapse(self):
        assert split(pull(deaths(9, 20_000, 100, {"slam": 100}), duration_ms=29_000)) == (Counter(before=9), None)

    def test_a_called_wipe_splits_at_the_call(self):
        early = death(1, 30_000, 20, {CLAW: 100})
        called = [death(i + 2, 60_000 + i * 200, 2 + i, {}, unexplained=True) for i in range(12)]
        assert split(pull([early, *called])) == (Counter(before=1, after=12), 59_999)

    def test_a_death_long_before_and_one_after_half_the_raid_died(self):
        early, late = death(1, 20_000, 20, {CLAW: 100}), death(14, 80_000, 19, {CLAW: 100})
        burst = [death(i + 2, 60_000 + i * 100, 2 + i, {"slam": 100}) for i in range(12)]
        groups, judged_to = split(pull([early, *burst, late], failures=(failure("slam", 59_900),)))
        assert groups == Counter(before=1, collapse=12, after=1)
        assert judged_to is not None and 61_100 <= judged_to < 80_000

    def test_all_tanks_dead_counts_the_tank_in_the_collapse(self):
        dead = deaths(12, 60_000, 100, {CLAW: 100})
        tank = death(13, 55_000, 1, {CLAW: 100})
        facts = pull([tank, *dead])
        cause = PullCause(kind="tank", tank=tank, deaths=tuple(dead), t_ms=55_000, lost_ms=61_000)
        assert grouped(facts, cause, kill=False).group[tank.ref] == "collapse"


# ---------------------------------------------------------------------------
# The example night
# ---------------------------------------------------------------------------


# Counted over the night's 283 deaths; "-" came after the pull was decided.
NIGHT = {"raid": 70, "none": 67, "avoidable": 36, "check": 21, "survivable": 10, "-": 79}

# Malignance's cast wasn't stopped: everyone it did most to is the raid's problem, the two it didn't are not.
FIGHT_29 = [
    *((name, "collapse", "raid") for name in ("Mortamur", "Aluriel", "Kouw", "Dripington", "Wilmer", "Mumblonely", "Mainmoon")),
    ("Cocodiablo", "collapse", "survivable"),
    *((name, "collapse", "raid") for name in ("Widowmaker", "Hugedonut")),
    ("Mekerakesh", "collapse", "none"),
    *((name, "collapse", "raid") for name in ("Verrydis", "Dean")),
    *((name, "after", "-") for name in ("Dastard", "Teppic", "Elepanda", "Shinrael")),
]  # fmt: skip


def judged(fight: int) -> list[tuple[str, str, str]]:
    p = example_pull(fight)
    facts = p.facts()
    g = grouped(facts, PullCause() if p.pull.kill else pull_cause(facts), kill=bool(p.pull.kill))
    out = []
    for d, f in zip(facts.deaths, p.death_facts, strict=True):
        after = g.judged_to_ms is not None and d.t_ms > g.judged_to_ms
        out.append((d.name, g.group[d.ref], "-" if after else judge(d, f, facts).verdict))
    return out


def test_the_nights_verdicts():
    words = Counter(v for p in example_night() for _, _, v in judged(p.pull.fight_id))
    assert words == NIGHT


def test_the_wipe_to_malignance():
    assert judged(29) == FIGHT_29


def test_the_kills_one_death():
    assert judged(30) == [("Teppic", "before", "survivable")]


@pytest.mark.parametrize("fight", [p.pull.fight_id for p in example_night()])
def test_avoidable_always_rests_on_the_players_own_failure(fight):
    p = example_pull(fight)
    facts = p.facts()
    for d, f in zip(facts.deaths, p.death_facts, strict=True):
        j = judge(d, f, facts)
        if j.verdict == "avoidable":
            assert j.main is not None and j.main.charge is not None and j.main.charge.charged == "self"
            assert any(x.source == j.main.source and d.player_id in x.blamed for x in facts.failures)


@pytest.mark.parametrize("fight", [p.pull.fight_id for p in example_night()])
def test_the_collapse_is_the_one_the_story_tells(fight):
    facts = example_pull(fight).facts()
    cause = pull_cause(facts)
    g = grouped(facts, cause, kill=fight == 30)
    told = {d.ref for d in cause.deaths} if fight not in (6, 30) else set()
    assert told <= {ref for ref, group in g.group.items() if group == "collapse"}


# ---------------------------------------------------------------------------
# From events: Alpha has Shield (60 s) and Dodge (short), Healer has Guard for others; everyone has 1,000 health
# ---------------------------------------------------------------------------


def gathered(
    rows: list[dict], builds=PLAYER_BUILDS, limits=LIMITS, *, enc=ENC, cooldowns=BUILDS, windows=()
) -> tuple[PullFacts, tuple[DeathFacts, ...]]:
    """The pull's facts and each death's, from its events; ``windows`` are the damage windows it had."""
    rows = sorted([*CALIBRATE, *rows], key=lambda r: r["t_ms"])
    dead = [r for r in rows if r["type"] == "death"]
    records = [
        SimpleNamespace(
            ref=f"ev:TEST:1:death:{n}", t_ms=r["t_ms"], actor_id=r["target_id"], name=f"P{r['target_id']}",
            killing_ability_id=r["ability_id"], overkill=r.get("overkill"),
        )
        for n, r in enumerate(dead, 1)
    ]  # fmt: skip
    a = annotate(make_pull(duration_ms=120_000, end_ms=120_000), make_events(rows), enc, ACTORS)
    r = SimpleNamespace(
        pull=a.pull, annotated=a, enc=enc, actors=ACTORS, abilities=ABILITIES, deaths=records, windows=[]
    )
    g = gather(r, FRIENDLY)
    facts = replace(pull_facts(r, FRIENDLY, gathered=g), windows=tuple(windows))
    return facts, death_facts(r, facts, g, Availability(a, ACTORS, builds, cooldowns, DEFENSIVE, OFFENSIVE), limits)


def read(rows: list[dict], builds=PLAYER_BUILDS, limits=LIMITS, **kw) -> tuple[DeathFacts, ...]:
    return gathered(rows, builds, limits, **kw)[1]


def test_no_deaths_no_facts():
    assert read([]) == ()


def test_the_last_health_bar():
    rows = [hit(40_000, ALPHA, BEAM, 70, 500), hit(50_000, ALPHA, BEAM, 80, 300), hit(57_000, ALPHA, SLAM, 50, 300)]
    rows += [
        hit(60_000, ALPHA, SLAM, 25, 250),
        hit(60_050, ALPHA, SLAM, 0, 250),
        dies(60_050, ALPHA, SLAM, overkill=50),
    ]
    (f,) = read(rows)
    # The first hit is cut to the 200 health the later ones leave, and the one 20 s before is not looked at.
    beam = "ability:synth_beam"
    assert f.bar == (
        BarHit(50_000, beam, 20),
        BarHit(57_000, SLAM_ID, 30, cluster=1, failed=True),
        BarHit(60_000, SLAM_ID, 25, cluster=2, failed=True),
        BarHit(60_050, SLAM_ID, 25, cluster=2, failed=True),
    )
    assert (f.blow_pct, f.blows, f.blows_amount, f.before_pct) == (30, 2, 500, 50)
    assert f.below_ms == 20_050  # never at 90% in this life, so since its first reading


def test_how_long_they_were_low():
    """From the first reading below the limit after the last one at it, not from that last one."""
    rows = [hit(50_000, ALPHA, BEAM, 95, 50), hit(57_000, ALPHA, BEAM, 50, 450), dies(60_000, ALPHA, BEAM)]
    assert read(rows)[0].below_ms == 3_000
    assert read(rows, limits=replace(LIMITS, low_pct=96))[0].below_ms == 10_000
    assert read(rows, limits=replace(LIMITS, low_pct=50))[0].below_ms == 0  # never below it


def test_a_quiet_stretch_before_a_one_shot_was_not_spent_low():
    rows = [hit(20_000, ALPHA, BEAM, 95, 50), hit(60_000, ALPHA, BEAM, 0, 950), dies(60_000, ALPHA, BEAM)]
    facts, (f,) = gathered(rows, [DODGES])
    assert f.below_ms == 0
    assert (judge(facts.deaths[0], f, facts).verdict, [p.name for p in f.personals]) == ("none", ["Shield", "Dodge"])


def test_no_reading_says_nothing():
    assert read([dies(60_000, ALPHA, BEAM)])[0].below_ms is None


def test_a_second_life_starts_afresh():
    rows = [hit(50_000, ALPHA, SLAM, 0, 1_000), dies(50_000, ALPHA, SLAM)]
    rows += [{"t_ms": 52_000, "type": "resurrect", "source_id": HEALER, "target_id": ALPHA}]
    rows += [hit(55_000, ALPHA, BEAM, 60, 400), dies(55_000, ALPHA, BEAM)]
    first, second = read(rows)
    assert (first.life, [c.t_ms for c in first.charges]) == (1, [50_000])
    assert (second.life, second.charges, second.below_ms) == (2, (), 0)
    assert second.bar == (BarHit(55_000, "ability:synth_beam", 40),)


def test_failures_are_the_players_own_near_the_death():
    rows = [hit(t, ALPHA, SLAM, 50, 100) for t in (39_000, 45_000, 50_000)]
    rows += [hit(55_000, GAMMA, SLAM, 50, 100), dies(60_000, ALPHA, SLAM)]
    found = read(rows)[0].charges  # not the one over 20 s before, nor another player's own mistake
    assert [(c.source, c.t_ms, c.charged, c.players, c.living) for c in found] == [
        (SLAM_ID, t, "self", 1, 5) for t in (45_000, 50_000)
    ]


def test_an_occurrence_counts_who_was_charged_and_who_lived_as_it_began():
    """The first of them dying to it doesn't make the rest a larger part of the living."""
    rows = [hit(60_000, TANK, SLAM, 0, 1_000), dies(60_000, TANK, SLAM)]
    rows += [hit(60_400, BETA, SLAM, 50, 500), hit(60_800, ALPHA, SLAM, 0, 1_000), dies(60_800, ALPHA, SLAM)]
    (c,) = read(rows)[1].charges
    assert (c.players, c.living) == (3, 5)


HURT = [hit(50_000, ALPHA, BEAM, 50, 500), hit(60_000, ALPHA, BEAM, 0, 500), dies(60_000, ALPHA, BEAM)]
DODGES = build(ALPHA, 250, talents=[1000, 1003])


def ready(rows: list[dict], *builds) -> dict[str, tuple[str, bool]]:
    return {p.name: (p.state, p.short) for p in read([*rows, *HURT], [*builds, PLAYER_BUILDS[1]])[0].personals}


def test_what_was_ready():
    assert ready([], DODGES) == {"Shield": ("ready", False), "Dodge": ("ready", True)}
    assert ready([cast(5_000, ALPHA, SHIELD)], DODGES) == {"Dodge": ("ready", True)}  # on cooldown for certain


def test_a_proc_is_told_apart():
    assert ready([cast(5_000, ALPHA, SHIELD)], build(ALPHA, 250, talents=[1000, 1002])) == {"Shield": ("proc", False)}


def test_possibly_ready_when_the_log_cannot_date_its_last_use():
    """Up as the pull began, so used at some moment before it: 58.5 s in, its 60 s may be over."""
    assert ready([], build(ALPHA, 250, talents=[1000], auras=[(SHIELD, ALPHA)])) == {"Shield": ("maybe", False)}


def test_a_defensive_that_was_up_is_no_longer_unused():
    assert "Dodge" not in ready([cast(52_000, ALPHA, DODGE)], DODGES)


def test_without_a_build_only_what_was_cast_is_known():
    assert ready([]) == {}
    assert ready([cast(200, ALPHA, DODGE)]) == {"Dodge": ("ready", True)}


def test_someone_alive_too_briefly_had_nothing_to_press():
    rows = [dies(59_000, ALPHA, BEAM), {"t_ms": 59_500, "type": "resurrect", "source_id": TANK, "target_id": ALPHA}]
    assert [len(f.personals) for f in read([*rows, *HURT[1:]], [DODGES])] == [2, 0]


def test_externals_count_their_holders():
    (f,) = read(HURT)
    assert f.externals == (External(GUARD, "Guard", 1),)
    assert read([cast(20_000, HEALER, GUARD, ALPHA), *HURT])[0].externals == ()


# ---------------------------------------------------------------------------
# What a failure did, rule by rule
# ---------------------------------------------------------------------------

VENOM, SURGE, HOLD, SPIT, TOTEM = 900_110, 900_111, 900_112, 900_113, 900_114


def ruled(mechanic: str, ability: int, rule: str, *, aura: int | None = None, window: int = 1_000, **kw) -> dict:
    ids = [ability] if aura is None else [ability, aura]
    return {"id": mechanic, "name": mechanic.title(), "ability_ids": ids, "difficulties": ["mythic"], "kind": "avoidable",
            "description": "Synthetic.", "cluster_window_ms": window, "failure": {"rule": rule, **kw}}  # fmt: skip


def boss(*mechanics: dict) -> EncounterFile:
    return EncounterFile.model_validate(
        {**ENC.model_dump(exclude_none=True), "mechanics": list(mechanics), "damage_windows": []}
    )


def aura(t: int, player: int, ability: int, kind: str = "applydebuff", **kw) -> dict:
    return {"t_ms": t, "type": kind, "source_id": BOSS, "target_id": player, "ability_id": ability, **kw}


def shares(rows: list[dict], *mechanics: dict, player: int = ALPHA, **kw) -> dict[tuple[str, str, bool], int]:
    """Each failure's share of the first death of ``player``, percent: (mechanic, whose, shared by the raid)."""
    enc = boss(*mechanics)
    facts, found = gathered(rows, enc=enc, **kw)
    d, f = next((d, f) for d, f in zip(facts.deaths, found, strict=True) if d.player_id == player)
    return {
        (s.source, s.charge.charged, s.mass): round(s.share * 100)
        for s in judge(d, f, facts).shares
        if s.charge is not None and s.share
    }


class TestWhatAFailureDid:
    def test_every_rule_says_what_it_did(self):
        assert set(CAUSED) == set(get_args(RuleName))

    def test_a_later_occurrence_that_failed_nothing_is_not_the_failures(self):
        """Two hits in one cluster fail; the single hit 10 s later, which kills them, was allowed."""
        rule = ruled("surge", SURGE, "hits_per_cluster_gt", value=1)
        rows = [hit(50_000, ALPHA, SURGE, 90, 100), hit(50_100, ALPHA, SURGE, 80, 100)]
        rows += [hit(60_000, ALPHA, SURGE, 0, 800), dies(60_000, ALPHA, SURGE, overkill=900)]
        assert shares(rows, rule) == {("surge", "self", False): 10}
        facts, (f,) = gathered(rows, enc=boss(rule))
        assert judge(facts.deaths[0], f, facts).verdict == "survivable"  # nor is the blow the failure's

    def test_hits_a_rule_allows_first_are_not_the_failures(self):
        rows = [
            hit(59_800, ALPHA, SURGE, 70, 300),
            hit(59_900, ALPHA, SURGE, 40, 300),
            hit(60_000, ALPHA, SURGE, 0, 400),
        ]
        rows += [dies(60_000, ALPHA, SURGE)]
        assert shares(rows, ruled("surge", SURGE, "hits_per_cluster_gt", value=2)) == {("surge", "self", False): 40}

    def test_only_the_hits_over_the_amount(self):
        rows = [hit(59_800, ALPHA, SURGE, 40, 600), hit(60_000, ALPHA, SURGE, 0, 400), dies(60_000, ALPHA, SURGE)]
        assert shares(rows, ruled("surge", SURGE, "hit_amount_gt", value=500)) == {("surge", "self", False): 60}

    def test_failing_the_same_mechanic_again_adds_up(self):
        rows = [hit(t, ALPHA, SLAM, 50, 300) for t in (50_000, 55_000)] + [
            hit(60_000, ALPHA, BEAM, 0, 400),
            dies(60_000, ALPHA, BEAM),
        ]
        assert shares(rows, ruled("slam", SLAM, "any_hit")) == {("slam", "self", False): 60}

    def test_a_soak_with_too_few_counts_the_hits_of_that_soak(self):
        rule = ruled("soak", SURGE, "soak_count_lt", value=2)
        rows = [hit(50_000, ALPHA, SURGE, 90, 100)]  # alone: failed
        rows += [hit(60_000, p, SURGE, 0, 900) for p in (ALPHA, BETA, GAMMA)] + [dies(60_001, ALPHA, SURGE)]
        assert shares(rows, rule) == {("soak", "nobody", False): 10}

    def test_an_aura_keeps_doing_damage(self):
        rows = [aura(50_000, ALPHA, VENOM), *(hit(t, ALPHA, VENOM, 50, 250) for t in (52_000, 55_000, 58_000, 60_000))]
        assert shares([*rows, dies(60_000, ALPHA, VENOM)], ruled("venom", VENOM, "aura_applied")) == {
            ("venom", "self", False): 100
        }

    def test_a_debuff_kept_too_long_counts_from_when_it_was(self):
        """Ticks before the limit were nobody's failure, and a death before it is not one at all."""
        rule = ruled("hold", HOLD, "debuff_duration_gt", ms=5_000)
        rows = [aura(50_000, ALPHA, HOLD), *(hit(t, ALPHA, HOLD, 50, 250) for t in (51_000, 54_000, 57_000, 60_000))]
        assert shares([*rows, dies(60_000, ALPHA, HOLD)], rule) == {("hold", "self", False): 50}
        assert shares([*rows[:3], dies(54_000, ALPHA, HOLD)], rule) == {}

    def test_casts_nobody_stopped_do_all_their_later_damage(self):
        rows = [{"t_ms": 45_000, "type": "cast", "source_id": BOSS, "target_id": None, "ability_id": SPIT}]
        rows += [hit(t, ALPHA, SPIT, 50, 500) for t in (46_000, 60_000)] + [dies(60_000, ALPHA, SPIT)]
        for rule in ("not_interrupted", "cast_completed"):
            assert shares(rows, ruled("spit", SPIT, rule)) == {("spit", "nobody", False): 100}


class TestEachOccurrenceOnItsOwn:
    def test_the_raids_occurrence_killed_after_one_of_their_own(self):
        """Alone at 50 s, then with everyone at 60 s: the hit that killed them is the raid's."""
        everyone = (TANK, HEALER, BETA, GAMMA)
        rows = [hit(50_000, ALPHA, SLAM, 90, 100), *(hit(60_000, p, SLAM, 50, 100) for p in everyone)]
        rows += [hit(60_001, ALPHA, SLAM, 0, 900), dies(60_001, ALPHA, SLAM)]
        assert shares(rows, ruled("slam", SLAM, "any_hit")) == {("slam", "self", True): 90, ("slam", "self", False): 10}

    def test_their_own_occurrence_killed_after_one_of_the_raids(self):
        everyone = (TANK, HEALER, BETA, GAMMA)
        rows = [*(hit(50_000, p, SLAM, 50, 100) for p in everyone), hit(50_001, ALPHA, SLAM, 90, 100)]
        rows += [hit(60_000, ALPHA, SLAM, 0, 900), dies(60_000, ALPHA, SLAM)]
        assert shares(rows, ruled("slam", SLAM, "any_hit")) == {("slam", "self", True): 10, ("slam", "self", False): 90}


class TestRowsAboutOnePlayer:
    STACKS = ruled("stacks", VENOM, "debuff_stacks_gt", value=2)

    def stacked(self, *who: int) -> list[dict]:
        rows = [aura(50_000 + i, p, VENOM, "applydebuffstack", stack=3) for i, p in enumerate(who)]
        return [*rows, hit(60_000, ALPHA, VENOM, 0, 1_000), dies(60_000, ALPHA, VENOM)]

    def test_another_players_stacks_say_nothing_about_this_one(self):
        assert shares(self.stacked(BETA), self.STACKS) == {}
        assert shares(self.stacked(ALPHA), self.STACKS) == {("stacks", "nobody", False): 100}

    def test_the_row_of_an_occurrence_stands_for_everyone_in_it(self):
        """Annotation marks only the first player over the limit; the second is just as far over it."""
        assert shares(self.stacked(BETA, ALPHA), self.STACKS) == {("stacks", "nobody", False): 100}

    @pytest.mark.parametrize("gone", [-150, 0, 80])
    def test_what_their_own_death_ended_did_not_kill_them(self, gone):
        """The log strips a player's auras as they die, so the rule sees a shell lost and a debuff cut short."""
        shell = ruled("shell", VENOM, "aura_removed_by", ability_ids=[SPIT], on_death=True)
        short = ruled("shell", VENOM, "debuff_duration_lt", ms=20_000)
        rows = [aura(50_000, ALPHA, VENOM), hit(60_000, ALPHA, VENOM, 0, 1_000), dies(60_000, ALPHA, VENOM)]
        rows += [aura(60_000 + gone, ALPHA, VENOM, "removedebuff")]
        for rule in (shell, short):
            facts, (f,) = gathered(rows, enc=boss(rule))
            assert facts.failures, "the rule did fire"
            assert (f.charges, judge(facts.deaths[0], f, facts).verdict) == ((), "none")

    def test_nor_did_what_another_players_death_ended(self):
        shell = ruled("shell", VENOM, "aura_removed_by", ability_ids=[SPIT], on_death=True)
        rows = [aura(50_000, BETA, VENOM), dies(59_990, BETA, BEAM), aura(59_990, BETA, VENOM, "removedebuff")]
        assert shares([*rows, hit(60_000, ALPHA, VENOM, 0, 1_000), dies(60_000, ALPHA, VENOM)], shell) == {}


class TestThisLifeOnly:
    def test_a_window_from_before_they_were_back(self):
        rows = [hit(50_000, ALPHA, BEAM, 0, 1_000), dies(50_000, ALPHA, BEAM)]
        rows += [{"t_ms": 54_000, "type": "resurrect", "source_id": HEALER, "target_id": ALPHA}]
        rows += [hit(60_000, ALPHA, NOVA, 0, 1_000), dies(60_000, ALPHA, NOVA)]
        for t, counts in ((52_000, False), (54_000, True)):  # dead at the first, alive at the second
            w = window("window:nova", t, covered=False)
            facts, (_, f) = gathered(rows, windows=[w])
            j = judge(facts.deaths[1], f, facts)
            assert (f.born_ms, j.planned == w, j.verdict) == (54_000, counts, "raid" if counts else "none")

    def test_a_window_does_only_its_own_occurrences_damage(self):
        hits = bar((10_000, "wave", 30), (0, "wave", 70))
        short, covered = window("wave", DIED - 10_000, covered=False), window("wave", DIED, covered=True)
        j = verdict(hits, windows=[short, covered])
        assert (j.verdict, [round(s.share, 2) for s in j.shares]) == ("none", [0.3])


class TestWhatTheLogCanSayWasReady:
    @pytest.mark.parametrize(("died", "want"), [(40_000, {}), (56_000, {}), (57_000, {"Shield": ("maybe", False)})])
    def test_one_up_at_the_pull_is_possible_only_once_it_could_be_back(self, died, want):
        """Shield lasts 5 s and takes 60 s, so one still up at the pull is back at 55 s at the earliest."""
        rows = [hit(died - 20, ALPHA, BEAM, 50, 500), hit(died, ALPHA, BEAM, 0, 500), dies(died, ALPHA, BEAM)]
        up = build(ALPHA, 250, talents=[1000], auras=[(SHIELD, ALPHA)])
        assert {p.name: (p.state, p.short) for p in read(rows, [up])[0].personals} == want

    def test_a_life_too_short_to_press_anything_is_not_asked(self):
        rows = [dies(59_000, ALPHA, BEAM), {"t_ms": 59_500, "type": "resurrect", "source_id": TANK, "target_id": ALPHA}]
        first, second = read([*rows, *HURT[1:]], [DODGES])
        assert (first.asked, len(first.personals), second.asked, second.personals) == (True, 2, False, ())

    def test_one_used_with_a_charge_left_is_kept(self):
        """A second charge: Barrier's two, on a spell of their own."""
        raw = BUILDS.model_dump(by_alias=True)
        for spell in raw["spells"]:
            if spell["spell_id"] == SHIELD:
                spell |= {"charges": 2, "charge_cooldown_ms": 60_000}
        two = CooldownBuilds.model_validate(raw)
        for t in (52_000, 59_500):
            (p,) = read([cast(t, ALPHA, SHIELD), *HURT], [build(ALPHA, 250, talents=[1000])], cooldowns=two)[
                0
            ].personals
            assert (p.name, p.state, p.used) == ("Shield", "ready", True)
        # Both charges gone, it is on cooldown.
        rows = [cast(50_500, ALPHA, SHIELD), cast(52_000, ALPHA, SHIELD), *HURT]
        assert read(rows, [build(ALPHA, 250, talents=[1000])], cooldowns=two)[0].personals == ()

    def test_one_used_already_decides_nothing(self):
        assert verdict(HIT, personals=(replace(personal(), used=True),)).verdict == "none"
