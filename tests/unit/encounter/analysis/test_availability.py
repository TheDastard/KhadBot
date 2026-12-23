"""
tests/unit/encounter/analysis/test_availability.py

Cooldown availability (docs/encounter/analysis-rules.md, "Cooldown availability"): the recovery bounds a build
gives, the charge replay, who knows a spell, ready and on-cooldown answers, and the window, death and burn-window
records, on small hand-written frames.
"""

from __future__ import annotations

import pytest
from helpers.encounter.events import BOSS, make_events, make_pull

from khadbot.encounter.analysis.availability import (
    Availability,
    burn_availability,
    charges_left,
    death_availability,
    modifier_applies,
    recovery,
    window_availability,
)
from khadbot.encounter.analysis.deaths import death_records
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import CooldownBuild, CooldownBuilds, CooldownModifier, CooldownRegistry
from khadbot.encounter.models import Actor, AuraAtStart, BurnWindowSpan, PlayerBuild, WindowCoverage

# ---------------------------------------------------------------------------
# Fixtures: five players, fake spells
# ---------------------------------------------------------------------------

WALL, SHIELD, BARRIER, GUARD, DODGE, RAGE, LUST, SURGE = 910, 911, 912, 913, 914, 920, 921, 922
TANK, HEALER, ALPHA, BETA, GAMMA = 1, 2, 3, 4, 5
CLASSES = {TANK: "Warrior", HEALER: "Priest", ALPHA: "DeathKnight", BETA: "Warrior", GAMMA: "Mage"}
NAMES = {TANK: "Tank", HEALER: "Healer", ALPHA: "Alpha", BETA: "Beta", GAMMA: "Gamma"}
ACTORS = [
    Actor(actor_id=i, name=NAMES[i], kind="player", wcl_type="Player", sub_type=c, owner_id=None, game_id=None)
    for i, c in CLASSES.items()
] + [Actor(actor_id=BOSS, name="Boss", kind="boss", wcl_type="NPC", sub_type="Boss", owner_id=None, game_id=1)]

DEFENSIVE = CooldownRegistry.model_validate(
    {
        "category": "defensive",
        "cooldowns": [
            {"spell_id": WALL, "name": "Wall", "class": "Warrior", "target": "raid", "duration_s": 10},
            {"spell_id": SHIELD, "name": "Shield", "class": "Death Knight", "target": "personal", "duration_s": 5},
            {"spell_id": BARRIER, "name": "Barrier", "class": "Priest", "target": "raid", "duration_s": 10},
            {"spell_id": GUARD, "name": "Guard", "class": "Priest", "target": "external", "duration_s": 8},
            {
                "spell_id": DODGE,
                "name": "Dodge",
                "class": "Death Knight",
                "target": "personal",
                "cooldown_s": 15,
                "duration_s": 6,
            },
        ],
    }
)
OFFENSIVE = CooldownRegistry.model_validate(
    {
        "category": "offensive",
        "cooldowns": [
            {"spell_id": RAGE, "name": "Rage", "class": "Warrior", "target": "personal", "duration_s": 20},
            {"spell_id": LUST, "name": "Lust", "class": "Mage", "target": "raid", "duration_s": 40},
            {"spell_id": SURGE, "name": "Surge", "class": "Mage", "target": "personal", "duration_s": 15},
        ],
    }
)


def _spell(spell_id, name, category, cls, cooldown_ms, **kw) -> dict:
    base = {
        "spell_id": spell_id,
        "name": name,
        "category": category,
        "class": cls,
        "cooldown_ms": cooldown_ms,
        "charge_cooldown_ms": 0,
        "charges": 1,
        "hasted": False,
    }
    return {**base, **kw}


def _mod(source="talent", kind="cooldown_flat_ms", value=-30_000.0, proc=False, **kw) -> dict:
    if source == "talent":
        kw.setdefault("node_entry", 5000)
    return {
        "spell_id": 99,
        "name": "Mod",
        "source": source,
        "via": "family",
        "kind": kind,
        "value": value,
        "proc": proc,
        **kw,
    }


BUILDS = CooldownBuilds.model_validate(
    {
        "simc_commit": "test",
        "wow_build": "test",
        "spells": [
            # Wall: baseline for every Warrior spec; 3000 takes 60 s off it; spec 72's passive adds 30 s.
            _spell(
                WALL,
                "Wall",
                "defensive",
                "Warrior",
                180_000,
                baseline_spec_ids=[],
                modifiers=[_mod(node_entry=3000, value=-60_000), _mod("baseline", value=30_000, spec_ids=[72])],
            ),
            # Shield: taught by 1000, replaced by 1001; a proc from 1002 can bring it back sooner.
            _spell(
                SHIELD,
                "Shield",
                "defensive",
                "Death Knight",
                60_000,
                talents=[1000],
                replaced_by=[1001],
                modifiers=[_mod(node_entry=1002, kind="other", value=None, proc=True)],
            ),
            # Barrier: baseline for spec 256 only, two charges of 90 s.
            _spell(
                BARRIER,
                "Barrier",
                "defensive",
                "Priest",
                0,
                charge_cooldown_ms=90_000,
                charges=2,
                baseline_spec_ids=[256],
            ),
            _spell(GUARD, "Guard", "defensive", "Priest", 120_000, talents=[2000]),
            _spell(DODGE, "Dodge", "defensive", "Death Knight", 15_000, talents=[1003]),
            _spell(RAGE, "Rage", "offensive", "Warrior", 90_000, talents=[4000], hasted=None),
            _spell(LUST, "Lust", "offensive", "Mage", 300_000, baseline_spec_ids=[]),
            _spell(SURGE, "Surge", "offensive", "Mage", 120_000, talents=[6000]),
        ],
    }
)


def build(actor, spec=None, talents=(), sets=None, auras=()) -> PlayerBuild:
    return PlayerBuild(
        actor_id=actor,
        spec_id=spec,
        talents=dict.fromkeys(talents, 1),
        sets=sets or {},
        auras_at_start=[AuraAtStart(spell_id=s, source_id=src) for s, src in auras],
    )


PLAYER_BUILDS = [
    build(TANK, 73, talents=[3000, 4000]),
    build(HEALER, 256, talents=[2000]),
    build(ALPHA, 250, talents=[1000]),
    build(BETA, 72),
    build(GAMMA, 63, talents=[6000]),
]


def cast(t, source, spell, target=-1) -> dict:
    return {"t_ms": t, "type": "cast", "source_id": source, "target_id": target, "ability_id": spell}


def death(t, target) -> dict:
    return {"t_ms": t, "type": "death", "target_id": target, "source_id": BOSS, "ability_id": 1}


def availability(rows, builds=PLAYER_BUILDS, duration_ms=600_000) -> Availability:
    a = annotate(make_pull(duration_ms=duration_ms, end_ms=duration_ms), make_events(rows), None, ACTORS)
    return Availability(a, ACTORS, builds, BUILDS, DEFENSIVE, OFFENSIVE)


def burn_span(n, start, end, stakes) -> BurnWindowSpan:
    return BurnWindowSpan(
        ref=f"ev:TEST:1:burn:b:{n}", burn_id="b", occurrence=n, start_ms=start, end_ms=end, stakes=stakes
    )


# ===========================================================================
# Recovery bounds and the charge replay
# ===========================================================================


class TestRecovery:
    def test_modifier_applies_is_yes_no_or_maybe(self):
        talent = CooldownModifier.model_validate(_mod(node_entry=3000, spec_ids=[72]))
        assert modifier_applies(talent, None) == "maybe"
        assert modifier_applies(talent, build(1, 72, talents=[3000])) == "yes"
        assert modifier_applies(talent, build(1, 71, talents=[3000])) == "no"
        assert modifier_applies(talent, build(1, None, talents=[3000])) == "maybe"
        assert modifier_applies(talent, build(1, 72)) == "no"
        bonus = CooldownModifier.model_validate(_mod("set", kind="other", value=None, proc=True, set_id=9, pieces=4))
        assert modifier_applies(bonus, build(1, 72, sets={9: 4})) == "yes"
        assert modifier_applies(bonus, build(1, 72, sets={9: 2})) == "no"

    def test_longest_adds_a_lengthening_baseline_modifier_for_the_spec(self):
        wall = BUILDS.get(WALL)
        assert recovery(wall, build(1, 72)).longest_ms == 210_000  # the spec's passive applies
        assert recovery(wall, build(1, 71)).longest_ms == 180_000  # another spec: base
        assert recovery(wall, build(1, None)).longest_ms == 210_000  # spec unknown: every lengthening one
        assert recovery(wall, None).longest_ms == 210_000  # no build at all

    def test_shortest_applies_the_static_modifiers_the_build_has(self):
        wall = BUILDS.get(WALL)
        assert recovery(wall, build(1, 71, talents=[3000])).shortest_ms == 120_000
        assert recovery(wall, build(1, 71)).shortest_ms == 180_000  # without the talent: base
        assert recovery(wall, None).shortest_ms == 120_000  # unknown build: every shortening one may apply
        # The lengthening passive never shortens: spec 72 with the talent still gets 120 s, not 150 s.
        assert recovery(wall, build(1, 72, talents=[3000])).shortest_ms == 120_000

    def test_charge_and_percent_modifiers(self):
        spell = CooldownBuild.model_validate(
            _spell(
                1,
                "X",
                "defensive",
                "Warrior",
                100_000,
                charge_cooldown_ms=100_000,
                modifiers=[
                    _mod(node_entry=1, kind="charges", value=1),
                    _mod(node_entry=2, kind="charge_cooldown_pct", value=-20),
                    _mod(node_entry=3, kind="cooldown_flat_ms", value=-10_000),
                ],
            )
        )
        r = recovery(spell, build(1, 71, talents=[1, 2, 3]))
        assert (r.max_charges, r.shortest_ms, r.base_charges, r.longest_ms) == (2, 80_000, 1, 100_000)

    def test_exact_unless_a_proc_or_haste_may_touch_it(self):
        shield = BUILDS.get(SHIELD)
        assert recovery(shield, build(1, 250, talents=[1000])).certainty == "exact"
        assert recovery(shield, build(1, 250, talents=[1000, 1002])).certainty == "prompt"
        assert recovery(shield, None).certainty == "prompt"  # the proc talent may be taken
        assert recovery(BUILDS.get(RAGE), build(1, 71, talents=[4000])).certainty == "prompt"  # hasted unknown

    def test_charges_left_with_one_charge(self):
        assert charges_left([0], 100, 1, 100) == 1
        assert charges_left([0], 99, 1, 100) == 0
        assert charges_left([], 5, 1, 100) == 1

    def test_charges_left_queues_recharges(self):
        # Two charges of 10 s: uses at 0 and 1 empty them; the first comes back at 10 and is spent at 12, and the
        # second is still recharging at 13. A count of uses in the last 10 s (one) would call it ready.
        assert charges_left([0, 1, 12], 13, 2, 10) == 0
        assert charges_left([0, 1, 12], 20, 2, 10) == 1
        assert charges_left([0, 1, 12], 30, 2, 10) == 2


# ===========================================================================
# Who knows what, ready and on cooldown
# ===========================================================================


class TestKnowsAndReady:
    def test_known_by_cast_talent_baseline_or_not_at_all(self):
        av = availability([cast(1_000, HEALER, WALL)])
        assert av.known_by(HEALER, WALL) == "cast"  # cast it, though not a Warrior
        assert av.known_by(TANK, WALL) == "baseline"  # baseline for every Warrior spec
        assert av.known_by(ALPHA, SHIELD) == "talent"
        assert av.known_by(HEALER, BARRIER) == "baseline"  # spec 256
        assert av.known_by(BETA, SHIELD) is None
        assert av.known_by(GAMMA, WALL) is None  # not a Warrior

    def test_a_replacing_talent_hides_the_spell(self):
        builds = [build(ALPHA, 250, talents=[1000, 1001])]
        assert availability([], builds).known_by(ALPHA, SHIELD) is None

    def test_without_builds_only_casts_count(self):
        av = availability([cast(1_000, ALPHA, SHIELD)], builds=None)
        assert av.known_by(ALPHA, SHIELD) == "cast"
        assert av.known_by(TANK, WALL) is None
        # A player missing from the builds is treated the same way.
        assert availability([], [build(HEALER, 256)]).known_by(TANK, WALL) is None

    def test_ready_after_the_longest_recovery_and_spent_before_the_shortest(self):
        av = availability([cast(10_000, BETA, WALL)])  # spec 72: longest 210 s, shortest 180 s
        assert av.ready(BETA, WALL, 5_000) == "cast"  # ready at the pull's start; a cast anywhere in it counts
        assert av.ready(BETA, WALL, 200_000) is None
        assert av.ready(BETA, WALL, 220_000) == "cast"
        use, certainty = av.spent(BETA, WALL, 189_999)
        assert (use.t_ms, certainty) == (10_000, "exact")
        assert av.spent(BETA, WALL, 190_000) is None  # between the bounds: nothing is claimed either way
        assert av.ready(BETA, WALL, 190_000) is None

    def test_a_proc_makes_on_cooldown_a_prompt(self):
        builds = [build(ALPHA, 250, talents=[1000, 1002])]
        _, certainty = availability([cast(0, ALPHA, SHIELD)], builds).spent(ALPHA, SHIELD, 30_000)
        assert certainty == "prompt"

    def test_an_aura_up_at_the_pull_start_counts_as_a_use_at_0(self):
        builds = [*PLAYER_BUILDS[:2], build(ALPHA, 250, talents=[1000], auras=[(SHIELD, ALPHA)]), *PLAYER_BUILDS[3:]]
        av = availability([], builds)
        assert av.known_by(ALPHA, SHIELD) == "cast"
        assert av.ready(ALPHA, SHIELD, 30_000) is None
        assert av.ready(ALPHA, SHIELD, 60_000) == "cast"
        assert av.spent(ALPHA, SHIELD, 30_000) is None  # no cast to cite
        # Someone else's aura on the player is not the player's use.
        other = [build(ALPHA, 250, talents=[1000], auras=[(SHIELD, HEALER)])]
        assert availability([], other).ready(ALPHA, SHIELD, 30_000) == "talent"

    def test_a_buffs_remove_with_no_apply_counts_as_a_use_at_0(self):
        remove = {"t_ms": 2_000, "type": "removebuff", "source_id": ALPHA, "target_id": ALPHA, "ability_id": SHIELD}
        av = availability([remove])
        assert av.ready(ALPHA, SHIELD, 30_000) is None
        assert av.ready(ALPHA, SHIELD, 60_000) == "cast"

    def test_dead_players_are_never_ready_until_alive_again(self):
        av = availability([death(5_000, TANK), cast(20_000, TANK, 1)])
        assert av.ready(TANK, WALL, 5_000) == "baseline"  # alive just before the death
        assert av.ready(TANK, WALL, 10_000) is None
        assert av.ready(TANK, WALL, 25_000) == "baseline"  # cast something after a battle res
        assert not av.alive_throughout(TANK, 4_000, 6_000)
        assert av.alive_throughout(TANK, 21_000, 30_000)


# ===========================================================================
# Records
# ===========================================================================


def window(t, last=None) -> WindowCoverage:
    return WindowCoverage(
        ref=f"ev:TEST:1:win:w:{t}",
        window_id="w",
        occurrence=1,
        t_ms=t,
        end_ms=t if last is None else last,
        defensive_cooldowns_active=[],
        covered=False,
        expected_defensive_cooldowns=1,
    )


class TestRecords:
    def test_window_lists_ready_raid_and_external_defensives_and_spent_ones(self):
        rows = [cast(30_000, TANK, WALL), cast(95_000, HEALER, BARRIER), cast(99_000, HEALER, BARRIER)]
        av = availability(rows)
        (w,) = window_availability(av, [window(100_000)])
        # Barrier's two charges are spent but its aura (10 s) still covers the window: used, not listed.
        assert [(x.player, x.spell_name, x.known_by) for x in w.ready_unused] == [
            ("Healer", "Guard", "talent"),
            ("Beta", "Wall", "baseline"),
        ]
        (spent,) = w.spent_before
        assert (spent.player, spent.spell_name, spent.before_ms, spent.certainty) == ("Tank", "Wall", 70_000, "exact")
        assert spent.cast_ref == "ev:TEST:1:cd:910:1"

    def test_personal_defensives_are_not_window_items(self):
        (w,) = window_availability(availability([]), [window(100_000)])
        assert "Shield" not in {x.spell_name for x in w.ready_unused}

    def test_death_lists_personals_ready_and_unused(self):
        rows = [death(50_000, ALPHA), cast(60_000, ALPHA, 1), cast(70_000, ALPHA, SHIELD), death(72_000, ALPHA)]
        av = availability(rows)
        first, second = death_availability(av, death_records(av.a, ACTORS, DEFENSIVE))
        assert [(x.spell_name, x.known_by) for x in first.personals_ready] == [("Shield", "cast")]
        assert second.personals_ready == []  # used in the window

    def test_death_lists_short_personals_apart(self):
        rows = [cast(10_000, ALPHA, SHIELD), cast(20_000, ALPHA, DODGE), death(90_000, ALPHA)]
        av = availability(rows)
        (d,) = death_availability(av, death_records(av.a, ACTORS, DEFENSIVE))
        assert [x.spell_name for x in d.personals_ready] == ["Shield"]
        assert [(x.spell_name, x.known_by) for x in d.short_personals_ready] == [("Dodge", "cast")]

    def test_burn_window_used_held_and_spent(self):
        rows = [
            cast(100_000, GAMMA, LUST),  # raid offensive, its aura covers the window
            cast(10_000, TANK, RAGE),  # spent before: on cooldown at 115 s (90 s)
            death(118_000, HEALER),
        ]
        av = availability(rows)
        (b,) = burn_availability(av, [burn_span(1, 60_000, 80_000, "critical")])
        assert b.stakes == "critical"  # the window's stakes carry through to the record
        assert b.offensives_used == []
        # Gamma's Surge is ready and unused; Lust (a raid offensive) is never held; Tank's Rage is spent.
        assert [(x.player, x.spell_name) for x in b.held] == [("Gamma", "Surge")]
        assert [(x.player, x.spell_name, x.before_ms, x.certainty) for x in b.spent_before] == [
            ("Tank", "Rage", 50_000, "prompt")
        ]
        (late,) = burn_availability(av, [burn_span(2, 110_000, 125_000, "optimal")])
        assert late.stakes == "optimal"
        assert [(x.player, x.spell_name) for x in late.offensives_used] == [("Gamma", "Lust")]
        assert [(x.player, x.spell_name) for x in late.held] == [("Tank", "Rage"), ("Gamma", "Surge")]

    def test_a_player_who_dies_in_the_window_holds_nothing(self):
        av = availability([death(70_000, GAMMA)])
        (b,) = burn_availability(av, [burn_span(1, 60_000, 80_000, "optimal")])
        assert "Gamma" not in {x.player for x in b.held}


@pytest.mark.parametrize("builds", [None, []])
def test_no_build_data_lists_only_what_was_cast(builds):
    av = availability([cast(1_000, TANK, WALL), cast(2_000, GAMMA, SURGE)], builds)
    (w,) = window_availability(av, [window(300_000)])
    assert [(x.player, x.spell_name, x.known_by) for x in w.ready_unused] == [("Tank", "Wall", "cast")]
