"""
tests/unit/encounter/analysis/test_mechanic_list.py

Which failures stand out. The example night proves that every failure is counted and that none which killed someone or
was the raid's is only counted, whatever the limits; made-up pulls show each reason just reached and just missed.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from helpers.encounter.example_night import NightPull, example_night, example_pull
from test_occurrences import COMPLETED, begin, encounter, hit, run
from test_occurrences import row as event
from test_pull_cause import death, pull

from khadbot.encounter.analysis.cause_limits import DEFAULT_MECHANIC_LIMITS as LIMITS
from khadbot.encounter.analysis.cause_limits import DeathLimits, MechanicLimits, StoryLimits
from khadbot.encounter.analysis.death_verdicts import Charge, Judgement, Share, judge
from khadbot.encounter.analysis.mechanic_list import ListedMechanic, mechanic_list
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.analysis.story_text import PullStory
from khadbot.encounter.config_files import load_cooldowns

NIGHT = [p.pull.fight_id for p in example_night()]
# So high that nothing charged to a player stands out on its own.
NEVER = MechanicLimits(often_failures=10_000, own_failures=10_000, job_failures=10_000)


def story_of(p: NightPull) -> PullStory:
    facts = p.facts()
    cause = PullCause() if p.pull.kill else pull_cause(facts)
    return pull_story(p.pull_records(), facts, cause, load_cooldowns("defensive"))


def listed(p: NightPull, limits: MechanicLimits = LIMITS) -> tuple[ListedMechanic, ...]:
    r, facts, story = p.pull_records(), p.facts(), story_of(p)
    return mechanic_list(
        r.enc,
        p.mechanic_occurrences,
        facts,
        [judge(d, f, facts) for d, f in zip(facts.deaths, p.death_facts, strict=True)],
        cause=[s.id for s in story.sources if s.kind == "mechanic" and s.id],
        changes={c.mechanic_id for c in story.changes if c.mechanic_id},
        stats=r.mechanics,
        limits=limits,
    )


# ---------------------------------------------------------------------------
# Nothing is lost
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_every_failure_is_counted_once(fight):
    p = example_pull(fight)
    got = {m.mechanic.id: m for m in listed(p)}
    for stat in p.records.mechanics:
        if m := got.get(stat.mechanic_id):
            assert m.stand_out + m.under + m.after == stat.failures
            assert sum(x.failures for x in m.players) <= m.failures
            assert sum(x.stand_out for x in m.players) <= m.stand_out
        else:
            assert not stat.failures


def test_how_many_stand_out_over_the_night():
    count = {f: listed(example_pull(f)) for f in NIGHT}
    figures = {f: (sum(m.stand_out for m in x), sum(m.failures for m in x)) for f, x in count.items()}
    assert figures[29] == (22, 43)
    assert figures[30] == (42, 104)
    assert tuple(map(sum, zip(*figures.values(), strict=True))) == (420, 829)


@pytest.mark.parametrize("limits", [LIMITS, NEVER], ids=["default", "raised"])
@pytest.mark.parametrize("fight", NIGHT)
def test_one_that_killed_or_was_the_raids_is_never_under_the_limits(fight, limits):
    """
    Without asking the verdicts: a failed hit on the player who died, from what killed them, as they died, and every
    failure charged to no one.
    """
    p = example_pull(fight)
    got = listed(p, limits)
    for m in got:
        assert not [c for c in m.charged if c.actor_id is None and c.failures and c.reason is None], m.mechanic.id
    under = {(m.mechanic.id, c.occurrence, c.actor_id) for m in got for c in m.charged if c.failures and not c.reason}
    for d in p.facts().deaths:
        for o in p.mechanic_occurrences:
            if o.mechanic_id == d.killer:
                for x in o.failure_rows:
                    struck = x.blamed_id == d.player_id and 0 <= d.t_ms - x.t_ms <= 100
                    assert not (struck and (o.mechanic_id, o.n, x.blamed_id) in under), (d.ref, o.mechanic_id)


@pytest.mark.parametrize("fight", NIGHT)
def test_what_the_story_names_has_a_row(fight):
    p = example_pull(fight)
    story = story_of(p)
    named = {s.id for s in story.sources if s.kind == "mechanic"} | {c.mechanic_id for c in story.changes}
    for m in listed(p, NEVER):
        assert m.group == "listed" or m.mechanic.id not in named or not m.failures


@pytest.mark.parametrize("fight", NIGHT)
def test_the_cause_comes_first(fight):
    p = example_pull(fight)
    mechanics = listed(p)
    failed = {m.mechanic.id for m in mechanics if m.failures}
    cause = [s.id for s in story_of(p).sources if s.kind == "mechanic" and s.id in failed]
    got = [m.mechanic.id for m in mechanics if m.group == "listed"]
    assert set(got[: len(cause)]) == set(cause)


def test_a_failures_only_mechanic_is_never_clean():
    for p in example_night():
        for m in listed(p):
            if m.mechanic.failure and m.mechanic.failure.rule in ("any_hit", "aura_applied", "enemy_aura_applied"):
                assert m.group in ("listed", "under", "none_logged")


# ---------------------------------------------------------------------------
# Made-up pulls
# ---------------------------------------------------------------------------

ANY_HIT = {"rule": "any_hit"}
TWICE = {"rule": "hits_per_cluster_gt", "value": 1}  # a second hit in one cluster is the failure
LATE = {"rule": "debuff_duration_gt", "ms": 5000}


def one(failure: dict, rows: list[dict], *, facts=None, judged=(), cutoff_ms=None, **kw) -> ListedMechanic:
    found = run(failure, rows, cutoff_ms=cutoff_ms)
    (m,) = mechanic_list(encounter(failure), found, facts or pull([]), judged, **kw)
    return m


def times(n: int, player: int = 3, every: int = 5000) -> list[dict]:
    """``n`` hits on one player, each its own cluster."""
    return [hit(1000 + i * every, player) for i in range(n)]


def test_what_a_kills_story_asks_to_clean_up_is_always_on_the_list():
    assert LIMITS.often_failures <= StoryLimits().own_failures


def test_failing_often_is_enough_whatever_the_share():
    limits = MechanicLimits(often_failures=3, own_failures=10_000)
    others = [hit(30_000 + i * 2000, 4 + i % 2) for i in range(4)]
    m = one(ANY_HIT, [*times(3), *others], limits=limits)
    assert (m.reasons, m.stand_out, m.under) == ({"repeat"}, 3, 4)
    assert one(ANY_HIT, [*times(2), *others], limits=limits).group == "under"


def test_one_player_failing_again_and_again():
    limits = MechanicLimits(often_failures=10_000, own_failures=3, own_share=0.5)
    assert one(ANY_HIT, times(2), limits=limits).group == "under"
    m = one(ANY_HIT, times(3), limits=limits)
    assert (m.group, m.reasons, m.stand_out) == ("listed", {"repeat"}, 3)
    # Three of the six times it hit anyone is half, and more than half is needed.
    others = [hit(20_000 + i * 5000, 4 + i % 2) for i in range(3)]
    assert one(ANY_HIT, [*times(3), *others], limits=limits).stand_out == 0


def test_a_player_is_judged_on_their_own_chances_where_the_log_has_them():
    limits = MechanicLimits(often_failures=10_000, own_failures=2, own_share=0.5)
    clean = [hit(40_000 + i * 5000, 4) for i in range(2)]  # 3 could have failed these too
    rows = [x for i in range(3) for x in (hit(1000 + i * 5000, 3), hit(1100 + i * 5000, 3))]
    m = one(TWICE, [*rows, *clean], limits=limits)
    (p,) = m.players
    assert (p.failures, p.occurrences, p.chances, m.group) == (3, 3, 5, "listed")
    assert one(TWICE, [*rows, *clean, hit(60_000, 4)], limits=limits).group == "under"  # 3 of 6


def aura(t: int, kind: str, player: int) -> dict:
    return event(t, kind, target=player)


def test_a_job_that_keeps_going_wrong_falls_on_a_different_player_each_time():
    late = [x for i, p in enumerate((2, 3, 4)) for x in (aura(1000 + i * 20_000, "applydebuff", p), aura(9000 + i * 20_000, "removedebuff", p))]  # fmt: skip
    quick = [aura(70_000, "applydebuff", 5), aura(71_000, "removedebuff", 5)]
    m = one(LATE, [*late, *quick], limits=MechanicLimits(job_failures=3, job_share=0.5))
    assert (m.reasons, m.stand_out, m.failed, m.judged) == ({"job"}, 3, 3, 4)
    assert one(LATE, [*late, *quick], limits=MechanicLimits(job_failures=4, job_share=0.5)).group == "under"
    assert one(LATE, [*late, *quick], limits=MechanicLimits(job_failures=3, job_share=0.75)).group == "under"


def test_many_players_at_once_are_the_raids():
    # The made-up pulls have five players, so "many" is three here.
    deaths = DeathLimits(mass_players=3, mass_share=0.5, mass_ms=1000)
    facts = replace(pull([]), players=(1, 2, 3, 4, 5))
    three = [hit(1000 + i * 100, 2 + i) for i in range(3)]
    m = one(ANY_HIT, three, facts=facts, limits=NEVER, deaths=deaths)
    assert (m.reasons, m.stand_out) == ({"raid"}, 3)
    assert one(ANY_HIT, three[:2], facts=facts, limits=NEVER, deaths=deaths).group == "under"
    crowd = replace(facts, players=tuple(range(1, 8)))  # three of seven is under half
    assert one(ANY_HIT, three, facts=crowd, limits=NEVER, deaths=deaths).group == "under"


def killed_by(row: dict, *, share: float, blow: float | None = None, t: int = 1500):
    """A death of the row's player with the failure at ``row`` behind ``share`` of it."""
    seq = run(ANY_HIT, [row])[0].seq
    c = Charge("m", row["t_ms"], f"ev:TEST:1:event:{seq}", "self", players=1, living=20)
    s = Share("m", share, c, blow_pct=blow, charges=(c,))
    return pull([death(1, t, row["target_id"], {"m": share * 100})]), [Judgement("avoidable", (s,), s)]


def test_doing_much_of_the_damage_is_enough_and_a_killing_blow_always_is():
    limits = DeathLimits(own_share=0.5, raid_share=0.5)
    rows = [hit(1000, 3), hit(1200, 3), hit(1300, 4)]
    facts, judged = killed_by(rows[0], share=0.5)
    m = one(ANY_HIT, rows, facts=facts, judged=judged, limits=NEVER, deaths=limits)
    # Both of the player's failures in the occurrence, and not the other player's.
    assert (m.stand_out, m.under, [(k.actor_id, k.blow) for k in m.kills]) == (2, 1, [(3, False)])
    facts, judged = killed_by(rows[0], share=0.49)
    assert one(ANY_HIT, rows, facts=facts, judged=judged, limits=NEVER, deaths=limits).group == "under"
    facts, judged = killed_by(rows[0], share=0.01, blow=3.0)
    m = one(ANY_HIT, rows, facts=facts, judged=judged, limits=NEVER, deaths=limits)
    assert (m.group, m.kills[0].blow) == ("listed", True)


def test_after_the_pull_was_decided_nothing_stands_out():
    rows = times(6)
    m = one(ANY_HIT, rows, cutoff_ms=1500, limits=MechanicLimits(own_failures=2, own_share=0))
    assert (m.failures, m.after, m.group) == (1, 5, "under")
    facts, judged = killed_by(rows[0], share=1.0)
    m = one(ANY_HIT, rows[:1], facts=facts, judged=judged, cutoff_ms=500)
    assert (m.failures, m.after, m.kills, m.group) == (0, 1, (), "none_logged")


def test_a_death_after_the_pull_was_decided_is_marked():
    rows = times(1)
    facts, judged = killed_by(rows[0], share=1.0, t=9000)
    m = one(ANY_HIT, rows, facts=facts, judged=judged, judged_to_ms=5000)
    assert (m.group, m.kills[0].after) == ("listed", True)


def test_what_the_story_names_is_listed_only_if_it_was_failed():
    m = one(ANY_HIT, times(1), changes={"m"}, limits=NEVER)
    assert (m.group, m.stand_out, m.under) == ("listed", 0, 1)
    assert one(ANY_HIT, [], changes={"m"}).group == "none_logged"


def test_the_groups_with_no_failure():
    assert one(TWICE, times(1)).group == "clean"
    assert one(TWICE, []).group == "absent"
    assert one(ANY_HIT, []).group == "none_logged"
    assert one(COMPLETED, [begin(40_000, 1)]).group == "unsettled"
