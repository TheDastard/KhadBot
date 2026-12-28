"""
tests/unit/encounter/test_analysis.py

Analysis functions: death records, friendly damage, mechanic stats, cooldown uses and damage-window coverage,
on SYNTH01 and on small hand-written frames for edge cases (battle res, no HP data, aura edges).
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.events import BOSS, make_actors, make_events, make_positions, make_pull
from helpers.encounter.real_fixtures import REAL_REPORTS

from khadbot.encounter.analysis.aggro import aggro_bands, aggro_holder, aggro_summaries
from khadbot.encounter.analysis.cooldowns import (
    AURA_MATCH_MS,
    ECHO_MS,
    aura_intervals,
    cast_spans,
    cooldown_uses,
    window_coverage,
)
from khadbot.encounter.analysis.deaths import death_records
from khadbot.encounter.analysis.friendly_damage import friendly_damage
from khadbot.encounter.analysis.mechanics import mechanic_clusters, mechanic_stats, unplaced_mechanics
from khadbot.encounter.annotate import annotate, annotate_pull, type_is
from khadbot.encounter.config_files import load_cooldowns, parse_cooldowns, parse_encounter, parse_friendly_damage
from khadbot.encounter.models import Actor, FriendlyDamage

ACTORS = make_actors()


@pytest.fixture
def synth(synth_ingested, synth_enc, synth_defensive):
    """Annotated SYNTH01 pulls plus everything the analysis functions take."""
    actors = synth_ingested.actors("SYNTH01")
    abilities = synth_ingested.abilities("SYNTH01")

    def get(fight):
        a = annotate_pull(f"SYNTH01:{fight}", synth_ingested, synth_enc)
        deaths = death_records(a, actors, synth_defensive, abilities)
        return a, deaths

    return get, actors


# ===========================================================================
# Deaths
# ===========================================================================


class TestDeathsSynth:
    def test_every_death_in_order_with_refs(self, synth):
        get, _ = synth
        _, deaths = get(1)
        assert [(d.name, d.t_ms) for d in deaths] == [
            ("Alphadps", 8_000),
            ("Gammadps", 23_000),
            ("Betadps", 41_000),
            ("Tankyboi", 50_000),
        ]
        assert [d.ref for d in deaths] == [f"ev:SYNTH01:1:death:{n}" for n in range(1, 5)]
        assert [d.after_cutoff for d in deaths] == [False, False, False, True]
        assert [d.phase_id for d in deaths] == ["p1", "p1", "p2", "p2"]

    def test_one_shot(self, synth):
        get, _ = synth
        one_shot = get(1)[1][0]
        assert one_shot.time_to_die_ms == 100
        assert one_shot.killing_ability_name == "Synth Swirl"
        assert one_shot.overkill == 40_000
        assert one_shot.top_hits[0].amount == 100_000
        assert one_shot.top_hits[0].source_name == "Synthetic Boss"
        assert one_shot.mechanic_ids == ["swirl"]
        assert one_shot.window_healing == 14_000

    def test_multi_hit(self, synth):
        get, _ = synth
        multi = get(1)[1][1]
        assert multi.killing_ability_id == 900102
        assert multi.time_to_die_ms == 8_900
        fire_pools = [h for h in multi.top_hits if h.ability_id == 900102]
        assert len(fire_pools) == 3
        assert len(multi.top_hits) == 5
        assert [h.amount for h in multi.top_hits] == sorted((h.amount for h in multi.top_hits), reverse=True)
        # Swirl, Cataclysm, then three Fire Pools (the last capped by overkill).
        assert multi.window_damage == 14_000 + 35_000 + 28_000 + 28_000 + 10_000
        assert multi.active_defensives == [900301]  # Link Totem aura 18-26 s

    def test_kill_death(self, synth):
        get, _ = synth
        (death,) = get(2)[1]
        assert (death.name, death.t_ms, death.after_cutoff) == ("Gammadps", 55_000, False)


def _hit(t, target, amount, hp_pct=None, ability=100):
    return {
        "t_ms": t,
        "type": "damage",
        "source_id": BOSS,
        "target_id": target,
        "ability_id": ability,
        "amount": amount,
        "overkill": 0,
        "hp_pct": hp_pct,
    }


def _death(t, target, ability=100):
    return {"t_ms": t, "type": "death", "source_id": BOSS, "target_id": target, "ability_id": ability}


class TestDeathsEdgeCases:
    def test_same_player_dies_twice(self):
        rows = [
            _hit(1_000, 1, 50_000, 95.0),
            _hit(2_000, 1, 50_000, 0.0),
            _death(2_000, 1),
            # battle res at ~5 s; second life
            {"t_ms": 5_000, "type": "heal", "source_id": 2, "target_id": 1, "amount": 30_000, "hp_pct": 92.0},
            _hit(8_000, 1, 40_000, 0.0, ability=200),
            _death(8_000, 1, ability=200),
        ]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        first, second = death_records(a, ACTORS)
        assert first.window_damage == 100_000
        assert first.time_to_die_ms == 1_000
        # The second window starts after the first death even though 10 s would reach back to 0.
        assert second.window_damage == 40_000
        assert [h.ability_id for h in second.top_hits] == [200]
        assert second.window_healing == 30_000
        assert second.time_to_die_ms == 3_000
        assert (first.ref, second.ref) == ("ev:TEST:1:death:1", "ev:TEST:1:death:2")

    def test_no_hp_data_and_no_healing(self):
        rows = [_hit(1_000, 1, 50_000), _hit(2_000, 1, 60_000), _death(2_000, 1)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS)
        assert d.time_to_die_ms is None
        assert d.window_healing is None  # Healing never ingested
        assert d.killing_ability_name is None  # no ability names given
        assert d.active_defensives == []

    def test_window_excludes_old_damage_and_pets(self):
        rows = [_hit(1_000, 1, 99_000), _hit(15_000, 1, 10_000), _death(15_000, 1), _death(16_000, 77)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS)  # actor 77 is not a player
        assert d.window_damage == 10_000

    def test_killing_ability_falls_back_to_last_hit(self):
        rows = [_hit(1_000, 1, 10_000, ability=300), {**_death(1_000, 1), "ability_id": None}]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS, abilities={300: "Smash"})
        assert (d.killing_ability_id, d.killing_ability_name) == (300, "Smash")

    def test_death_ability_zero_falls_back_to_last_hit(self):
        # Events normalized before the killing ability was filled in carry WCL's placeholder 0.
        rows = [_hit(1_000, 1, 10_000, ability=300), _death(1_000, 1, ability=0)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS, abilities={0: "Unknown Ability", 300: "Smash"})
        assert (d.killing_ability_id, d.killing_ability_name) == (300, "Smash")

    def test_death_ability_zero_without_hits_is_unknown(self):
        a = annotate(make_pull(), make_events([_death(1_000, 1, ability=0)]), None, ACTORS)
        (d,) = death_records(a, ACTORS, abilities={0: "Unknown Ability"})
        assert (d.killing_ability_id, d.killing_ability_name) == (None, None)

    def test_killer_is_the_death_rows_source(self):
        a = annotate(make_pull(), make_events([_hit(1_000, 1, 10_000), _death(1_000, 1)]), None, ACTORS)
        (d,) = death_records(a, ACTORS)
        names = {x.actor_id: x.name for x in ACTORS}
        assert (d.killer_id, d.killer_name) == (BOSS, names[BOSS])

    def test_no_killer_when_wcl_names_none(self):
        # WCL writes killerID -1 when no actor dealt the blow; the killing blow's own source is not used instead.
        rows = [_hit(1_000, 1, 10_000), {**_death(1_000, 1), "source_id": -1}]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS)
        assert (d.killer_id, d.killer_name) == (None, None)
        missing = annotate(make_pull(), make_events([{**_death(1_000, 1), "source_id": None}]), None, ACTORS)
        assert death_records(missing, ACTORS)[0].killer_id is None

    def test_window_self_damage_counts_self_inflicted_registry_abilities(self):
        rows = [
            _from(1_000, 3, 3, SELF_BURN, 2_000),
            _from(2_000, -1, 3, SELF_BURN, 1_000),  # Environment-sourced, still matched by ability ID
            _from(3_000, 2, 3, LINK, 5_000),  # redistribution, not self-inflicted
            _from(3_500, 3, 3, PROC, 700),  # involuntary: self-damage, but not the player's choice
            _hit(4_000, 3, 50_000),
            _death(4_000, 3),
        ]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS, friendly=FRIENDLY)
        assert (d.window_damage, d.window_self_damage) == (58_700, 3_000)
        (without,) = death_records(a, ACTORS)
        assert without.window_self_damage == 0

    def test_window_self_damage_respects_the_window(self):
        rows = [_from(1_000, 3, 3, SELF_BURN, 2_000), _hit(15_000, 3, 50_000), _death(15_000, 3)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS, friendly=FRIENDLY)
        assert d.window_self_damage == 0

    @staticmethod
    def _heal(t, target, amount, hp_pct=None):
        return {"t_ms": t, "type": "heal", "source_id": 2, "target_id": target, "amount": amount, "hp_pct": hp_pct}

    def _two_lives(self, shuffled=False):
        """
        One actor dying at 15 000 and again at 40 000 (window 10 s), with rows on and either side of every bound:
        life start 15 000 (excluded), first lower bound 5 000 and second lower bound 30 000 (included), each death's
        own time (included) and one ms after it (excluded). ``shuffled`` swaps rows so ``t_ms`` is not
        monotonic in ``seq`` order, which a real pull never is.
        """
        rows = [
            _hit(4_999, 1, 1_000),  # just below the first lower bound
            _hit(5_000, 1, 2_000),  # at the first lower bound
            self._heal(8_000, 1, 700, hp_pct=95.0),
            _hit(15_000, 1, 4_000, 0.0, ability=200),  # at the first death's time, and the second life's start
            _death(15_000, 1, ability=200),
            self._heal(15_001, 1, 300, hp_pct=96.0),  # first row of the second life, before its window
            _hit(29_999, 1, 8_000),  # just below the second lower bound
            _hit(30_000, 1, 16_000),  # at the second lower bound
            _hit(40_000, 1, 32_000, 0.0, ability=300),  # at the second death's time
            _death(40_000, 1, ability=300),
            _hit(40_001, 1, 64_000),  # after the second death
        ]
        if shuffled:
            rows[0], rows[1] = rows[1], rows[0]
            rows[6], rows[7] = rows[7], rows[6]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        times = a.frame.filter(pl.col("target_id") == 1)["t_ms"]
        assert times.is_sorted() is not shuffled  # which path death_records takes
        return a

    @pytest.mark.parametrize("shuffled", [False, True], ids=["time-sorted", "not-time-sorted"])
    def test_window_and_life_bounds_are_exact(self, shuffled):
        first, second = death_records(self._two_lives(shuffled), ACTORS)
        # Rows at the death's time and at the lower bound count; one ms outside either does not.
        assert (first.window_damage, first.window_healing, first.time_to_die_ms) == (6_000, 700, 7_000)
        assert [h.ability_id for h in first.top_hits] == [200, 100]
        assert first.killing_ability_id == 200
        # Rows at the previous death's time are out of the second life; rows in the life but before the window
        # count only towards time to die.
        assert (second.window_damage, second.window_healing) == (48_000, 0)
        assert second.time_to_die_ms == 24_999
        assert [(h.t_ms, h.amount) for h in second.top_hits] == [(40_000, 32_000), (30_000, 16_000)]
        assert second.killing_ability_id == 300

    def test_null_amounts_count_as_zero_in_sums_and_hit_order(self):
        rows = [
            _hit(1_000, 1, None),
            _hit(2_000, 1, 5),
            _hit(3_000, 1, None),
            _hit(4_000, 1, 5),
            _hit(5_000, 1, 9, 0.0),
            _death(5_000, 1),
        ]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS)
        assert d.window_damage == 19
        # Largest first, equal amounts in time order, and a null amount shown as 0.
        assert [(h.t_ms, h.amount) for h in d.top_hits] == [(5_000, 9), (2_000, 5), (4_000, 5), (1_000, 0), (3_000, 0)]

    def test_actors_interleaved_in_time_do_not_share_rows(self):
        rows = [
            _hit(1_000, 1, 100, 95.0),
            _hit(1_500, 3, 10, 95.0),
            _hit(2_000, 1, 200, 0.0),
            _death(2_000, 1),
            _hit(2_500, 3, 20),
            self._heal(3_000, 1, 5, hp_pct=92.0),
            _hit(3_500, 3, 40, 0.0),
            _death(3_500, 3),
            _hit(4_000, 1, 400, 0.0),
            _death(4_000, 1),
        ]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        tank, alpha, tank_again = death_records(a, ACTORS)
        assert (tank.name, tank.window_damage, tank.window_healing, tank.time_to_die_ms) == ("Tank", 300, 0, 1_000)
        assert (alpha.name, alpha.window_damage, alpha.window_healing, alpha.time_to_die_ms) == ("Alpha", 70, 0, 2_000)
        assert (tank_again.window_damage, tank_again.window_healing, tank_again.time_to_die_ms) == (400, 5, 1_000)


# ===========================================================================
# Friendly damage
# ===========================================================================

SELF_BURN, LINK, DELAY, PROC, STRAY = 701, 702, 703, 704, 799
FRIENDLY = parse_friendly_damage(
    {
        "abilities": [
            {"ability_id": SELF_BURN, "name": "Self Burn", "class": "self_inflicted"},
            {"ability_id": LINK, "name": "Link", "class": "redistribution"},
            {"ability_id": DELAY, "name": "Delay", "class": "delayed_boss"},
            {"ability_id": PROC, "name": "Proc", "class": "involuntary"},
        ]
    }
)
NAMES = {SELF_BURN: "Self Burn", LINK: "Link", DELAY: "Delay", PROC: "Proc", STRAY: "Stray Bolt"}


def _from(t, source, target, ability, amount):
    return {
        "t_ms": t,
        "type": "damage",
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "amount": amount,
    }


def _enc_naming(*ability_ids):
    return parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}}],
            "ignored_abilities": [{"ability_id": i, "name": "n", "difficulties": ["heroic"]} for i in ability_ids],
        }
    )


class TestDefensivesStrippedByDeath:
    """The game strips a dying player's auras just before WCL's death row."""

    DEFENSIVE = {
        "category": "defensive",
        "cooldowns": [{"spell_id": 10, "name": "Rally", "class": "Warrior", "target": "raid", "aura_spell_ids": [11]}],
    }

    @staticmethod
    def _buff(t, typ, target, spell=11):
        return {"t_ms": t, "type": typ, "source_id": 2, "target_id": target, "ability_id": spell}

    def _defensives(self, rows, defensive=None):
        rows = sorted(rows, key=lambda r: r["t_ms"])  # stable: the remove stays before the death row
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (d,) = death_records(a, ACTORS, parse_cooldowns(defensive or self.DEFENSIVE, "defensive"))
        return d.active_defensives

    def test_stripped_while_still_up_on_others(self):
        rows = [
            self._buff(1_000, "applybuff", 1),
            self._buff(1_000, "applybuff", 2),
            self._buff(7_990, "removebuff", 1),
            _death(8_000, 1),
            self._buff(11_000, "removebuff", 2),
        ]
        assert self._defensives(rows) == [10]

    def test_expired_just_before_death_is_not_active(self):
        # Rally falling off takes its extra health with it: it ran out everywhere, so it was not stripped.
        rows = [
            self._buff(1_000, "applybuff", 1),
            self._buff(1_000, "applybuff", 2),
            self._buff(7_950, "removebuff", 1),
            self._buff(7_950, "removebuff", 2),
            _death(8_000, 1),
        ]
        assert self._defensives(rows) == []

    def test_stripped_within_registry_duration(self):
        defensive = {**self.DEFENSIVE, "cooldowns": [{**self.DEFENSIVE["cooldowns"][0], "duration_s": 10}]}
        rows = [self._buff(1_000, "applybuff", 1), self._buff(7_990, "removebuff", 1), _death(8_000, 1)]
        assert self._defensives(rows) == []  # no other player, no duration
        assert self._defensives(rows, defensive) == [10]

    def test_removed_well_before_death_is_not_active(self):
        rows = [
            self._buff(1_000, "applybuff", 1),
            self._buff(1_000, "applybuff", 2),
            self._buff(6_000, "removebuff", 1),  # walked out of the zone
            _death(8_000, 1),
            self._buff(11_000, "removebuff", 2),
        ]
        assert self._defensives(rows) == []


class TestFriendlyDamage:
    def test_classes_players_and_unclassified(self):
        rows = [
            _hit(500, 1, 100_000),  # boss damage: not friendly
            _from(1_000, 3, 3, SELF_BURN, 4_000),
            _from(2_000, -1, 4, SELF_BURN, 6_000),  # Environment source, matched by ability ID
            _from(3_000, 2, 1, LINK, 10_000),
            _from(4_000, 4, 4, DELAY, 3_000),
            _from(4_500, 5, 5, PROC, 1_000),  # involuntary: counted, never in the per-player list
            _from(5_000, 5, 1, STRAY, 2_000),  # friendly source, no file names it
            _from(6_000, -1, 1, 555, 9_000),  # Environment, unknown ability: encounter damage, not friendly
        ]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        fd = friendly_damage(a, None, FRIENDLY, ACTORS, NAMES)
        assert fd.damage == 26_000
        assert fd.share_pct == round(26_000 / 135_000 * 100, 1)
        assert fd.by_class == {
            "redistribution": 10_000,
            "delayed_boss": 3_000,
            "self_inflicted": 10_000,
            "involuntary": 1_000,
            "unclassified": 2_000,
        }
        assert list(fd.by_class) == ["redistribution", "delayed_boss", "self_inflicted", "involuntary", "unclassified"]
        assert [
            (p.name, p.damage, [(x.ability_id, x.name, x.damage) for x in p.abilities]) for p in fd.self_inflicted
        ] == [
            ("Beta", 6_000, [(SELF_BURN, "Self Burn", 6_000)]),
            ("Alpha", 4_000, [(SELF_BURN, "Self Burn", 4_000)]),
        ]
        assert [(u.ability_id, u.name, u.damage, u.share_pct) for u in fd.unclassified] == [
            (STRAY, "Stray Bolt", 2_000, 1.5)
        ]

    def test_encounter_file_abilities_are_never_unclassified(self):
        rows = [_from(1_000, 3, 4, STRAY, 2_000), _from(2_000, 3, 4, 800, 1_000)]
        enc = _enc_naming(STRAY)
        a = annotate(make_pull(difficulty=4), make_events(rows), enc, ACTORS)
        fd = friendly_damage(a, enc, FRIENDLY, ACTORS, NAMES)
        assert [u.ability_id for u in fd.unclassified] == [800]

    def test_registry_wins_over_the_encounter_file(self):
        enc = _enc_naming(SELF_BURN)
        a = annotate(make_pull(difficulty=4), make_events([_from(1_000, 3, 3, SELF_BURN, 2_000)]), enc, ACTORS)
        assert friendly_damage(a, enc, FRIENDLY, ACTORS, NAMES).by_class == {"self_inflicted": 2_000}

    def test_caps_and_tie_order(self):
        rows = [_from(1_000 + i, p, p, SELF_BURN, 1_000) for i, p in enumerate([5, 4, 3, 2, 1])]
        rows += [_from(2_000, 3, 4, 800 + i, 100 * (i + 1)) for i in range(3)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        fd = friendly_damage(a, None, FRIENDLY, ACTORS, NAMES, player_cap=2, unclassified_cap=2)
        assert [p.name for p in fd.self_inflicted] == ["Tank", "Healer"]  # equal damage: actor ID order
        assert [u.ability_id for u in fd.unclassified] == [802, 801]
        assert fd.by_class["unclassified"] == 600  # totals are never capped

    def test_top_three_abilities_per_player(self):
        reg = parse_friendly_damage(
            {"abilities": [{"ability_id": i, "name": str(i), "class": "self_inflicted"} for i in (1, 2, 3, 4)]}
        )
        rows = [_from(1_000, 3, 3, i, 1_000 * i) for i in (1, 2, 3, 4)]
        a = annotate(make_pull(), make_events(rows), None, ACTORS)
        (p,) = friendly_damage(a, None, reg, ACTORS, {}).self_inflicted
        assert p.damage == 10_000
        assert [(x.ability_id, x.name, x.damage) for x in p.abilities] == [
            (4, None, 4_000),
            (3, None, 3_000),
            (2, None, 2_000),
        ]

    def test_none(self):
        a = annotate(make_pull(), make_events([_hit(500, 1, 1_000)]), None, ACTORS)
        assert friendly_damage(a, None, FRIENDLY, ACTORS, NAMES) == FriendlyDamage()
        empty = parse_friendly_damage({"abilities": []})
        fd = friendly_damage(
            annotate(make_pull(), make_events([_from(500, 3, 4, STRAY, 1_000)]), None, ACTORS), None, empty, ACTORS, {}
        )
        assert fd.by_class == {"unclassified": 1_000} and fd.unclassified[0].name is None


# ===========================================================================
# Mechanics
# ===========================================================================


class TestMechanics:
    def test_failure_counts(self, synth, synth_enc):
        get, actors = synth
        a, deaths = get(1)
        stats = {m.mechanic_id: m for m in mechanic_stats(a, synth_enc, actors, deaths)}
        swirl = stats["swirl"]
        assert (swirl.hits, swirl.clusters, swirl.failures) == (8, 8, 8)
        assert swirl.failures_by_player == {"Betadps": 3, "Alphadps": 2, "Healz": 2, "Gammadps": 1}
        assert swirl.deaths_in_window == 3
        assert swirl.ref == "ev:SYNTH01:1:mech:swirl"
        bolt = stats["shadow_bolt"]
        assert (bolt.failures, bolt.hits, bolt.failures_by_player) == (1, 1, {})  # the cast is the failure
        curse = stats["curse"]
        assert (curse.failures, curse.hits, curse.failures_by_player) == (1, 0, {"Tankyboi": 1})

    def test_kill_has_clean_interrupts(self, synth, synth_enc):
        get, actors = synth
        a, deaths = get(2)
        stats = {m.mechanic_id: m for m in mechanic_stats(a, synth_enc, actors, deaths)}
        assert stats["shadow_bolt"].failures == 0
        assert stats["curse"].failures == 0

    def test_without_encounter_file(self, synth):
        get, actors = synth
        a, deaths = get(1)
        assert mechanic_stats(a, None, actors, deaths) == []


# ===========================================================================
# Cooldowns and coverage
# ===========================================================================


class TestCooldowns:
    def test_uses_including_unverified(self, synth, synth_defensive):
        get, actors = synth
        a, _ = get(1)
        uses = cooldown_uses(a, [synth_defensive], actors)
        assert [(u.spell_name, u.caster, u.t_ms, u.phase_id) for u in uses] == [
            ("Synth Link Totem", "Healz", 18_000, "p1"),
            ("Synth Guardian", "Gammadps", 38_000, "p2"),
        ]
        assert not synth_defensive.get(900302).verified  # still listed; the digest flags it
        assert uses[1].ref == "ev:SYNTH01:1:cd:900302:1"

    def test_refs_numbered_per_spell(self, synth, synth_defensive):
        get, actors = synth
        a, _ = get(2)
        assert [u.ref for u in cooldown_uses(a, [synth_defensive], actors)] == [
            "ev:SYNTH01:2:cd:900301:1",
            "ev:SYNTH01:2:cd:900301:2",
        ]

    def test_a_cast_under_a_logged_cast_id_is_a_use_of_the_player_spell(self):
        offensive = parse_cooldowns(
            {
                "category": "offensive",
                "cooldowns": [
                    {
                        "spell_id": 20,
                        "name": "Meta",
                        "class": "Demon Hunter",
                        "target": "personal",
                        "cast_spell_ids": [21],
                    }
                ],
            },
            "offensive",
        )
        cast = lambda t, spell: {"t_ms": t, "type": "cast", "source_id": 3, "target_id": -1, "ability_id": spell}  # noqa: E731
        a = annotate(make_pull(), make_events([cast(1_000, 21), cast(5_000, 20), cast(9_000, 21)]), None, ACTORS)
        uses = cooldown_uses(a, [offensive], ACTORS)
        # The player spell itself is not a logged cast ID, so only the two casts under 21 count.
        assert [(u.spell_id, u.t_ms, u.ref.rsplit(":cd:", 1)[1]) for u in uses] == [
            (20, 1_000, "20:1"),
            (20, 9_000, "20:2"),
        ]

    @pytest.mark.parametrize(("fight", "covered"), [(1, [True, False]), (2, [True, True])])
    def test_window_coverage(self, synth, synth_defensive, fight, covered, synth_enc):
        get, _ = synth
        a, _ = get(fight)
        rows = window_coverage(a, synth_enc, synth_defensive)
        assert [w.covered for w in rows] == covered
        assert [w.occurrence for w in rows] == [1, 2]
        assert rows[0].defensive_cooldowns_active == [900301]
        assert rows[1].ref == f"ev:SYNTH01:{fight}:win:cataclysm:2"
        (window,) = [w for w in synth_enc.damage_windows if w.id == "cataclysm"]
        assert {w.expected_defensive_cooldowns for w in rows} == {window.expected_defensive_cooldowns}

    def test_externals_do_not_cover_raid_windows(self, synth, synth_defensive, synth_enc):
        # Fight 1's second Cataclysm (40 s) lands while Guardian (external) is on the tank.
        get, _ = synth
        a, _ = get(1)
        second = window_coverage(a, synth_enc, synth_defensive)[1]
        assert second.t_ms == 40_000
        assert second.defensive_cooldowns_active == []

    def test_late_raid_cooldowns(self, synth, synth_defensive, synth_enc):
        # Copy fight 1's Link Totem aura to start 1 s after the uncovered 40 s Cataclysm, and again past the
        # 5 s grace (the window is a single hit).
        get, _ = synth
        a, _ = get(1)
        aura = a.frame.filter(pl.col("ability_id") == 900311)
        shifted = [
            aura.with_columns(pl.col("t_ms") + shift, pl.col("seq") + 1_000_000 * k)
            for k, shift in [(1, 41_000 - 18_050), (2, 46_000 - 18_050)]
        ]
        late = a.replace(frame=pl.concat([a.frame, *shifted]))
        first, second = window_coverage(late, synth_enc, synth_defensive)
        assert first.defensive_cooldowns_late == []  # Link Totem was already up
        assert (second.covered, second.defensive_cooldowns_active) == (False, [])
        assert [(c.spell_id, c.late_ms) for c in second.defensive_cooldowns_late] == [(900301, 1_000)]
        assert all(w.defensive_cooldowns_late == [] for w in window_coverage(a, synth_enc, synth_defensive))

    @pytest.mark.parametrize(
        ("cast_at", "covered", "late"),
        [
            (39_000, True, []),
            (31_000, True, []),
            (29_000, False, []),  # its 10 s ended before the 40 s Cataclysm
            (41_000, False, [(108280, 1_000)]),
        ],
    )
    def test_raid_cooldown_without_an_aura_counts_from_its_cast(self, synth, synth_enc, cast_at, covered, late):
        # Healing Tide Totem logs no aura on players, so its cast plus its registry duration covers the window.
        get, _ = synth
        a, _ = get(1)
        totem = a.frame.filter(type_is("cast") & pl.col("source_friendly")).head(1)
        totem = totem.with_columns(
            pl.lit(cast_at, a.frame.schema["t_ms"]).alias("t_ms"),
            pl.lit(108280, a.frame.schema["ability_id"]).alias("ability_id"),
        )
        rows = window_coverage(a.replace(frame=pl.concat([a.frame, totem])), synth_enc, load_cooldowns("defensive"))
        assert rows[1].t_ms == 40_000
        assert rows[1].defensive_cooldowns_active == ([108280] if covered else [])
        assert [(c.spell_id, c.late_ms) for c in rows[1].defensive_cooldowns_late] == late

    def test_a_logged_aura_wins_over_the_cast(self, synth, synth_defensive, synth_enc):
        # Link Totem's aura is on the log, so a cast of it that buffed no one covers nothing.
        get, _ = synth
        a, _ = get(1)
        link = a.frame.filter(type_is("cast") & (pl.col("ability_id") == 900301)).head(1)
        assert link.height == 1
        again = link.with_columns(pl.lit(39_000, a.frame.schema["t_ms"]).alias("t_ms"))
        rows = window_coverage(a.replace(frame=pl.concat([a.frame, again])), synth_enc, synth_defensive)
        assert rows[1].defensive_cooldowns_active == []

    def test_no_windows_without_encounter_file(self, synth, synth_defensive):
        get, _ = synth
        a, _ = get(1)
        assert window_coverage(a, None, synth_defensive) == []


class TestCastSpans:
    """Each cast's target, role, effect end and recipient, as the timeline draws it."""

    DEFENSIVE = {
        "category": "defensive",
        "cooldowns": [
            {"spell_id": 10, "name": "Rally", "class": "Warrior", "target": "raid", "aura_spell_ids": [11]},
            {"spell_id": 20, "name": "Wall", "class": "Warrior", "target": "personal"},
            {"spell_id": 30, "name": "Pain Sup", "class": "Priest", "target": "external", "duration_s": 8},
            {"spell_id": 40, "name": "Barrier", "class": "Priest", "target": "raid", "duration_s": 10},
            {"spell_id": 50, "name": "Mystery", "class": "Priest", "target": "raid"},
        ],
    }
    UTILITY = {
        "category": "utility",
        "cooldowns": [
            {"spell_id": 60, "name": "Rebirth", "class": "Druid", "target": "external", "role": "resurrect"},
            {"spell_id": 70, "name": "Stun", "class": "Warrior", "target": "enemy", "role": "stun", "duration_s": 4},
        ],
    }

    @staticmethod
    def _cast(t, source, spell, target=-1):
        return {"t_ms": t, "type": "cast", "source_id": source, "target_id": target, "ability_id": spell}

    @staticmethod
    def _buff(t, typ, source, target, spell):
        return {"t_ms": t, "type": typ, "source_id": source, "target_id": target, "ability_id": spell}

    def _spans(self, rows):
        a = annotate(make_pull(), make_events(sorted(rows, key=lambda r: r["t_ms"])), None, ACTORS)
        registries = [parse_cooldowns(self.DEFENSIVE, "defensive"), parse_cooldowns(self.UTILITY, "utility")]
        spans = cast_spans(a, registries, ACTORS)
        assert list(spans) == [u.ref for u in cooldown_uses(a, registries, ACTORS)]
        return {ref.rsplit(":cd:", 1)[1]: span for ref, span in spans.items()}

    def test_raid_takes_the_latest_aura_the_cast_started(self):
        rows = [self._cast(1_000, 1, 10)]
        rows += [self._buff(1_050, "applybuff", 1, p, 11) for p in (1, 2, 3)]
        rows += [self._buff(t, "removebuff", 1, p, 11) for p, t in ((1, 9_000), (2, 11_000), (3, 10_000))]
        rows += [self._buff(1_100 + AURA_MATCH_MS, "applybuff", 1, 4, 11)]  # too late: not this cast's
        (span,) = self._spans(rows).values()
        assert (span.target, span.role, span.end_ms, span.recipient) == ("raid", None, 11_000, None)

    def test_personal_takes_the_casters_aura(self):
        rows = [
            self._cast(2_000, 3, 20),
            self._buff(2_000, "applybuff", 3, 3, 20),
            self._buff(2_000, "applybuff", 4, 4, 20),  # another player's Wall, cast unlogged
            self._buff(6_000, "removebuff", 3, 3, 20),
            self._buff(9_000, "removebuff", 4, 4, 20),
        ]
        assert self._spans(rows)["20:1"].end_ms == 6_000

    def test_external_takes_the_recipients_aura_and_names_them(self):
        rows = [
            self._cast(3_000, 2, 30, target=1),
            self._buff(3_010, "applybuff", 2, 1, 30),
            self._buff(3_010, "applybuff", 2, 2, 30),  # the caster's own copy (a talent)
            self._buff(5_000, "removebuff", 2, 2, 30),
            self._buff(7_500, "removebuff", 2, 1, 30),
        ]
        span = self._spans(rows)["30:1"]
        assert (span.target, span.end_ms, span.recipient) == ("external", 7_500, "Tank")

    def test_external_without_its_aura_uses_the_duration(self):
        span = self._spans([self._cast(3_000, 2, 30, target=4)])["30:1"]
        assert (span.end_ms, span.recipient) == (3_000 + 8_000, "Beta")

    def test_external_with_no_target_names_no_one(self):
        rows = [
            self._cast(3_000, 2, 30),
            self._buff(3_000, "applybuff", 2, 1, 30),
            self._buff(4_000, "removebuff", 2, 1, 30),
        ]
        span = self._spans(rows)["30:1"]
        assert (span.end_ms, span.recipient) == (11_000, None)

    def test_without_an_aura_or_a_duration_the_end_is_unknown(self):
        spans = self._spans([self._cast(1_000, 2, 40), self._cast(2_000, 2, 50), self._cast(58_000, 2, 40)])
        assert spans["40:1"].end_ms == 11_000
        assert spans["50:1"].end_ms is None
        assert spans["40:2"].end_ms == 60_000  # capped at the pull's end

    def test_an_aura_before_the_cast_is_not_its_own(self):
        rows = [
            self._buff(500, "applybuff", 1, 1, 11),
            self._buff(4_000, "removebuff", 1, 1, 11),
            self._cast(1_000, 1, 10),
        ]
        assert self._spans(rows)["10:1"].end_ms is None

    def test_how_long_the_log_shows_a_personal_up(self):
        # end_ms stays as it is: the records' availability and the drawn bars go by it.
        assert (
            self._spans([self._cast(3_000, 2, 30, target=4)])["30:1"].up_to_ms == 11_000
        )  # never logged: its duration
        rows = [
            self._buff(2_990, "applybuff", 2, 4, 30),  # written just before its cast
            self._cast(3_000, 2, 30, target=4),
            self._buff(5_000, "removebuff", 2, 4, 30),
            self._buff(20_000, "applybuff", 2, 4, 30),
            self._cast(24_000, 2, 30, target=4),  # cast again while up, with no apply of its own
            self._buff(25_000, "removebuff", 2, 4, 30),
            self._cast(40_000, 2, 30, target=4),  # no aura of it, though the log has others
            self._cast(50_000, 2, 30),  # on no one the log names
        ]
        spans = self._spans(rows)
        got = [(s.end_ms, s.up_to_ms) for s in spans.values()]
        assert got == [(11_000, 5_000), (32_000, 25_000), (48_000, None), (58_000, None)]

    def test_a_buff_with_no_cast_is_no_use(self):
        assert self._spans([self._buff(3_000, "applybuff", 3, 3, 20), self._buff(9_000, "removebuff", 3, 3, 20)]) == {}

    def test_only_a_personal_or_external_with_an_end_says_how_long_it_was_up(self):
        spans = self._spans([self._cast(1_000, 2, 40), self._cast(2_000, 3, 20), self._cast(3_000, 1, 70, target=BOSS)])
        assert [s.up_to_ms for s in spans.values()] == [None, None, None]

    def test_an_echo_on_the_caster_is_not_a_use(self):
        # WarcraftLogs logs Power Infusion on its target, then on its caster a few milliseconds later.
        rows = [
            self._cast(3_000, 2, 30, target=1),
            self._cast(3_015, 2, 30, target=2),  # the echo
            self._cast(20_000, 2, 30, target=2),  # a self-cast logs one row
            self._cast(40_000, 2, 30, target=4),
            self._cast(40_000 + ECHO_MS + 1, 2, 30, target=2),  # too late for an echo: a use of its own
            self._cast(50_000, 3, 20, target=3),  # a self-cast after no row on another target
            self._cast(50_010, 3, 20, target=3),  # a double press on oneself is two uses
        ]
        spans = self._spans(rows)
        assert [(k, s.recipient) for k, s in spans.items() if k.startswith("30:")] == [
            ("30:1", "Tank"),
            ("30:2", "Healer"),
            ("30:3", "Beta"),
            ("30:4", "Healer"),
        ]
        assert [k for k in spans if k.startswith("20:")] == ["20:1", "20:2"]

    def test_utility_roles_and_resurrect_recipient(self):
        spans = self._spans([self._cast(5_000, 2, 60, target=3), self._cast(6_000, 1, 70, target=BOSS)])
        assert (spans["60:1"].role, spans["60:1"].recipient, spans["60:1"].end_ms) == ("resurrect", "Alpha", None)
        assert (spans["70:1"].target, spans["70:1"].role, spans["70:1"].recipient) == ("enemy", "stun", None)
        assert spans["70:1"].end_ms == 10_000

    def test_synth_casts(self, synth, synth_defensive):
        get, actors = synth
        a, _ = get(1)
        spans = cast_spans(a, [synth_defensive], actors)
        totem, guardian = spans["ev:SYNTH01:1:cd:900301:1"], spans["ev:SYNTH01:1:cd:900302:1"]
        assert (totem.target, totem.end_ms, totem.recipient) == ("raid", 26_050, None)
        assert (guardian.target, guardian.end_ms, guardian.recipient) == ("external", 44_050, "Tankyboi")


class TestRaidOffensives:
    """Bloodlust and its kin: a cast on a Sated raid reached no one and is no use; a pet's cast is its owner's."""

    OFFENSIVE = {
        "category": "offensive",
        "cooldowns": [
            {"spell_id": 80, "name": "Lust", "class": "Shaman", "target": "raid", "duration_s": 40},
            {"spell_id": 81, "name": "Rage", "class": "Hunter", "target": "raid", "duration_s": 40},
            {"spell_id": 90, "name": "Wrath", "class": "Paladin", "target": "personal", "duration_s": 20},
        ],
    }
    PET = 50
    ACTORS = [
        *ACTORS,
        Actor(actor_id=50, name="Spot", kind="pet", wcl_type="Pet", sub_type=None, owner_id=4, game_id=None),
    ]

    @staticmethod
    def _cast(t, source, spell):
        return {
            "t_ms": t,
            "type": "cast",
            "source_id": source,
            "target_id": -1,
            "ability_id": spell,
            "source_friendly": True,
        }

    @staticmethod
    def _buff(t, target, spell, typ="applybuff"):
        return {"t_ms": t, "type": typ, "source_id": 1, "target_id": target, "ability_id": spell}

    def _uses(self, rows):
        a = annotate(make_pull(), make_events(sorted(rows, key=lambda r: r["t_ms"])), None, self.ACTORS)
        registries = [parse_cooldowns(self.OFFENSIVE, "offensive")]
        uses = cooldown_uses(a, registries, self.ACTORS)
        spans = cast_spans(a, registries, self.ACTORS)
        assert list(spans) == [u.ref for u in uses]
        return uses, spans

    def test_a_cast_on_a_sated_raid_is_no_use(self):
        rows = [self._cast(1_000, 2, 80), *(self._buff(1_010, p, 80) for p in (1, 2, 3, 4, 5))]
        rows += [self._cast(1_400, 3, 81)]  # pressed after the first: everyone is Sated, no buff
        uses, spans = self._uses(rows)
        assert [(u.spell_name, u.caster, u.t_ms) for u in uses] == [("Lust", "Healer", 1_000)]
        assert spans[uses[0].ref].reached is None  # the whole raid: nothing to say

    def test_a_second_cast_for_a_rezzed_player_stays_and_says_how_many(self):
        rows = [self._cast(1_000, 2, 80), *(self._buff(1_010, p, 80) for p in (1, 2, 3, 5))]
        rows += [self._cast(30_000, 3, 81), self._buff(30_005, 4, 81)]  # only the player who missed the first
        uses, spans = self._uses(rows)
        assert [u.spell_name for u in uses] == ["Lust", "Rage"]
        assert [spans[u.ref].reached for u in uses] == [None, 1]

    def test_a_pull_without_offensive_buffs_keeps_every_cast(self):
        # The recorded fixtures' pinned filters fetched no offensive Buffs: no cast can be judged.
        uses, spans = self._uses([self._cast(1_000, 2, 80), self._cast(1_400, 3, 81)])
        assert [u.spell_name for u in uses] == ["Lust", "Rage"]
        assert [spans[u.ref].end_ms for u in uses] == [41_000, 41_400]

    def test_any_offensive_aura_shows_the_data_was_fetched(self):
        rows = [self._cast(1_000, 2, 80), self._buff(500, 3, 90), self._buff(9_000, 3, 90, "removebuff")]
        uses, _ = self._uses(rows)
        assert uses == []

    def test_a_pets_cast_is_its_owners(self):
        rows = [self._cast(2_000, self.PET, 81), *(self._buff(2_010, p, 81) for p in (1, 2, 3, 4, 5))]
        (use,), _ = self._uses(rows)
        assert (use.caster, use.spell_name) == ("Beta", "Rage")


class TestAuraIntervals:
    def test_pairs_open_and_preexisting(self):
        def aura(t, typ, target, spell=1):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": target, "ability_id": spell}

        rows = [
            aura(2_000, "removebuff", 3),  # up before the pull
            aura(5_000, "applybuff", 1),
            aura(9_000, "removebuff", 1),
            aura(50_000, "applybuff", 4),  # never removed
            aura(6_000, "applybuff", 5, spell=2),  # not requested
        ]
        frame = make_events(sorted(rows, key=lambda r: r["t_ms"]))
        got = aura_intervals(frame, [1], end_ms=60_000)
        assert [(i.target_id, i.start_ms, i.end_ms) for i in got] == [
            (3, 0, 2_000),
            (1, 5_000, 9_000),
            (4, 50_000, 60_000),
        ]
        assert got[1].active_at(9_000) and not got[1].active_at(9_001)
        assert aura_intervals(frame, [], end_ms=60_000) == []

    def test_buffs_on_enemies_never_count(self):
        rows = [
            {"t_ms": 1_000, "type": "applybuff", "source_id": 10, "target_id": 10, "ability_id": 1},  # the boss
            {"t_ms": 2_000, "type": "applybuff", "source_id": 2, "target_id": 3, "ability_id": 1},
        ]
        got = aura_intervals(make_events(rows), [1], end_ms=60_000)
        assert [(i.target_id, i.start_ms) for i in got] == [(3, 2_000)]

    def test_aura_ids_map_to_their_cooldown(self):
        def aura(t, typ, target, spell):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": target, "ability_id": spell}

        rows = [
            aura(1_000, "applybuff", 1, 11),  # aura ID of cooldown 10
            aura(2_000, "applybuff", 1, 10),  # the cast ID as an aura pairs on its own
            aura(3_000, "removebuff", 1, 11),
            aura(4_000, "removebuff", 1, 10),
            aura(5_000, "applybuff", 3, 11),  # never removed
        ]
        frame = make_events(rows)
        got = aura_intervals(frame, {10: 10, 11: 10}, end_ms=60_000)
        assert [(i.target_id, i.spell_id, i.start_ms, i.end_ms) for i in got] == [
            (1, 10, 1_000, 3_000),
            (1, 10, 2_000, 4_000),
            (3, 10, 5_000, 60_000),
        ]

    def test_refreshes_extend_and_an_unlogged_end_is_inferred(self):
        # Divine Hymn's pattern: a 15 s buff stacked and refreshed through the channel, its end never logged, then
        # applied again by the next Hymn a minute later.
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        rows = [
            aura(10_000, "applybuff"),
            aura(11_000, "applybuffstack"),
            aura(12_000, "refreshbuff"),
            aura(70_000, "applybuff"),  # no remove between: the first buff ended unlogged at 12 s + 15 s
            aura(71_000, "applybuff"),  # a second use while it is up extends it
            aura(86_000, "removebuff"),
            aura(200_000, "applybuff"),  # never removed: ends at its duration, not the pull's end
        ]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000, durations_ms={1: 15_000})
        assert [(i.start_ms, i.end_ms) for i in got] == [(10_000, 27_000), (70_000, 86_000), (200_000, 215_000)]

    def test_a_remove_after_an_inferred_end_moves_it(self):
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        # The duration is too short for this aura: its logged end wins over the inferred one.
        rows = [aura(10_000, "applybuff"), aura(40_000, "removebuff")]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000, durations_ms={1: 15_000})
        assert [(i.start_ms, i.end_ms) for i in got] == [(10_000, 40_000)]

    def test_a_remove_within_the_grace_closes_normally(self):
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        rows = [aura(10_000, "applybuff"), aura(25_040, "removebuff")]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000, durations_ms={1: 15_000})
        assert [(i.start_ms, i.end_ms) for i in got] == [(10_000, 25_040)]

    def test_a_repeated_remove_is_not_an_aura_from_the_pull_start(self):
        # Some players' rows are all logged twice; only a remove that comes first means up before the pull.
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        rows = [
            aura(5_000, "removebuff"),
            aura(10_000, "applybuff"),
            aura(20_000, "removebuff"),
            aura(20_000, "removebuff"),
        ]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000, durations_ms={1: 15_000})
        assert [(i.start_ms, i.end_ms) for i in got] == [(0, 5_000), (10_000, 20_000)]

    def test_a_remove_without_its_apply_starts_one_duration_before(self):
        # Anti-Magic Shell in the recordings: removes with no applies. The first means up before the pull; each later
        # one started at most its duration before it, and without a duration it adds nothing.
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        rows = [aura(4_000, "removebuff"), aura(100_000, "removebuff"), aura(200_000, "removebuff")]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000, durations_ms={1: 5_000})
        assert [(i.start_ms, i.end_ms) for i in got] == [(0, 4_000), (95_000, 100_000), (195_000, 200_000)]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000)
        assert [(i.start_ms, i.end_ms) for i in got] == [(0, 4_000)]

    def test_without_a_duration_an_aura_stays_open(self):
        def aura(t, typ):
            return {"t_ms": t, "type": typ, "source_id": 2, "target_id": 3, "ability_id": 1}

        rows = [aura(10_000, "applybuff"), aura(70_000, "applybuff")]
        got = aura_intervals(make_events(rows), [1], end_ms=400_000)
        assert [(i.start_ms, i.end_ms) for i in got] == [(10_000, 400_000)]

    def test_registry_targets_filter(self, synth_defensive):
        assert synth_defensive.spell_ids(["raid"]) == [900301]
        reg = parse_cooldowns({"category": "defensive", "cooldowns": []}, "defensive")
        assert reg.spell_ids() == []


def test_mechanic_failures_count_the_blamed_player():
    rule = {"rule": "per_cluster", "blame": {"by": "cast_target", "ability_id": 555, "ms": 5_000}}
    enc = parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}}],
            "mechanics": [
                {
                    "id": "m",
                    "name": "m",
                    "difficulties": ["heroic"],
                    "ability_ids": [100],
                    "kind": "avoidable",
                    "failure": rule,
                    "description": "Test mechanic.",
                }
            ],
        }
    )
    rows = [
        {"t_ms": 0, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 555},
        _hit(500, 3, 1000),
        _hit(500, 4, 1000),
    ]
    actors = make_actors()
    a = annotate(make_pull(), make_events(rows), enc, actors)
    [stat] = mechanic_stats(a, enc, actors, [])
    assert (stat.failures, stat.failures_by_player) == (1, {"Tank": 1})
    [cluster] = mechanic_clusters(a, "m", actors)
    assert (cluster.failures, cluster.failed_players) == (1, ["Tank"])


def test_unplaced_mechanics_names_ranged_mechanics_with_unplaced_hits():
    def mech(mid, ability, failure):
        return {
            "id": mid,
            "name": mid,
            "difficulties": ["heroic"],
            "ability_ids": [ability],
            "kind": "avoidable",
            "failure": failure,
            "description": "Test mechanic.",
        }

    ranged = {"rule": "any_hit", "range": {"npc_game_id": 2, "within_yd": 10}}
    enc = parse_encounter(
        {
            "encounter_id": 1,
            "name": "X",
            "zone": {"id": 1, "name": "Z"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "P1", "difficulties": ["heroic"], "start": {"trigger": "pull"}}],
            "mechanics": [mech("b", 100, ranged), mech("a", 200, ranged), mech("c", 300, {"rule": "any_hit"})],
        }
    )
    rows = [_hit(5_000, 1, 1, ability=100), _hit(5_000, 2, 1, ability=200), _hit(5_000, 2, 1, ability=300)]
    positions = make_positions([(0, 11, 0, 0), (5_000, 1, 0, 0)])  # player 2 has no sample
    a = annotate(make_pull(), make_events(rows), enc, make_actors(), positions=positions)
    assert unplaced_mechanics(a) == ["a"]
    assert unplaced_mechanics(annotate(make_pull(), make_events(rows), enc, make_actors())) == ["a", "b"]


def test_aggro_counts_swings_and_taunts():
    rows = [
        {"t_ms": 0, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 1, "data_type": "Threat"},
        {"t_ms": 1, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 1, "data_type": "Threat"},
        {"t_ms": 2, "type": "applydebuff", "source_id": 2, "target_id": BOSS, "ability_id": 9, "data_type": "Threat"},
        {"t_ms": 3, "type": "cast", "source_id": BOSS, "target_id": 2, "ability_id": 1, "data_type": "Threat"},
        {"t_ms": 4, "type": "cast", "source_id": 11, "target_id": 3, "ability_id": 1, "data_type": "Threat"},  # an add
        {"t_ms": 5, "type": "cast", "source_id": BOSS, "target_id": 1, "ability_id": 1},  # not Threat data
    ]
    a = annotate(make_pull(), make_events(rows), None, make_actors())
    [boss] = aggro_summaries(a, make_actors())
    assert (boss.npc, boss.swings, boss.taunts) == ("Boss", 3, {"Healer": 1})
    assert [(t.name, t.swings, t.share_pct) for t in boss.targets] == [("Tank", 2, 66.7), ("Healer", 1, 33.3)]


def test_aggro_empty_without_threat_data():
    a = annotate(make_pull(), make_events([_hit(0, 1, 100)]), None, make_actors())
    assert aggro_summaries(a, make_actors()) == []


def _swing(t, target, npc=BOSS, inst=None):
    return {
        "t_ms": t,
        "type": "cast",
        "source_id": npc,
        "source_instance": inst,
        "target_id": target,
        "ability_id": 1,
        "data_type": "Threat",
    }


def _taunt(t, player, npc=BOSS, inst=None):
    return {
        "t_ms": t,
        "type": "applydebuff",
        "source_id": player,
        "target_id": npc,
        "target_instance": inst,
        "ability_id": 9,
        "data_type": "Threat",
    }


def _npc_death(t, npc=11, inst=None):
    return {"t_ms": t, "type": "death", "target_id": npc, "target_instance": inst, "data_type": "Threat"}


def _bands(rows, duration_ms=60_000):
    a = annotate(make_pull(duration_ms=duration_ms), make_events(rows), None, make_actors())
    return [(b.npc_id, b.npc_instance, b.player_id, b.start_ms, b.end_ms, b.start) for b in aggro_bands(a)]


class TestAggroBands:
    def test_switch_and_taunt(self):
        rows = [_swing(0, 1), _swing(2_000, 1), _taunt(3_000, 2), _swing(4_000, 2), _swing(5_000, 1)]
        assert _bands(rows, duration_ms=10_000) == [
            (BOSS, None, 1, 0, 3_000, "melee"),
            (BOSS, None, 2, 3_000, 5_000, "taunt"),
            (BOSS, None, 1, 5_000, 10_000, "melee"),  # runs to the pull end
        ]

    def test_npc_death_ends_the_band(self):
        rows = [_swing(0, 3, npc=11, inst=1), _npc_death(4_000, inst=1), _swing(5_000, 3, npc=11, inst=2)]
        assert _bands(rows, duration_ms=10_000) == [
            (11, 1, 3, 0, 4_000, "melee"),
            (11, 2, 3, 5_000, 10_000, "melee"),
        ]

    def test_quiet_gap_ends_at_the_last_event(self):
        rows = [_swing(0, 1), _swing(1_000, 1), _swing(30_000, 1)]  # 29 s without a swing
        assert _bands(rows, duration_ms=100_000) == [
            (BOSS, None, 1, 0, 1_000, "melee"),
            (BOSS, None, 1, 30_000, 30_000, "melee"),  # quiet until the pull end too
        ]

    def test_instances_are_separate(self):
        rows = [_swing(0, 1, npc=11, inst=1), _swing(100, 2, npc=11, inst=2), _swing(200, 1, npc=11, inst=1)]
        bands = _bands(rows, duration_ms=1_000)
        assert bands == [(11, 1, 1, 0, 1_000, "melee"), (11, 2, 2, 100, 1_000, "melee")]

    def test_holder(self):
        a = annotate(
            make_pull(duration_ms=10_000),
            make_events([_swing(0, 1), _taunt(3_000, 2), _swing(0, 3, npc=11, inst=4)]),
            None,
            make_actors(),
        )
        bands = aggro_bands(a)
        assert aggro_holder(bands, {BOSS}, 2_999) == 1
        assert aggro_holder(bands, {BOSS}, 3_000) == 2
        assert aggro_holder(bands, {11}, 5_000, instance=4) == 3
        assert aggro_holder(bands, {11}, 5_000, instance=5) is None
        assert aggro_holder(bands, {99}, 5_000) is None


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _overlap(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> int:
    return sum(max(0, min(e1, e2) - max(s1, s2)) for s1, e1 in a for s2, e2 in b)


@pytest.mark.skipif(not REAL_REPORTS, reason="real WCL fixtures not pulled from Git LFS")
@pytest.mark.parametrize(
    ("code", "fight", "wcl_bands", "differing"),
    [
        # Each differing band is WCL keeping a holder longer after the NPC stops swinging: Gore Rattle in
        # Stage One on both pulls, and Ula'tek in the kill's last 24 s.
        ("trMgApZCVYkv3jdq", 18, 36, 1),
        ("H7z1fqDXjRTFnbtg", 20, 67, 2),
    ],
)
def test_aggro_bands_match_wcl_threat_table(code, fight, wcl_bands, differing):
    """Merged per NPC actor and player, the bands reproduce WCL's threat table and never name another player."""
    import asyncio
    import json
    import tempfile
    from pathlib import Path

    from helpers.encounter.real_fixtures import ingest_fixture
    from helpers.encounter.synth import FIXTURES

    from khadbot.encounter.store import ParquetEventStore

    with tempfile.TemporaryDirectory() as tmp:
        store = ParquetEventStore(Path(tmp))
        # The recorded filters, not the live registry's: a registry edit must not leave the fixture without Buffs.
        result = asyncio.run(ingest_fixture(code, store, [fight]))
        assert not result.failed
        a = annotate_pull(f"{code}:{fight}", store, None)
        bosses = {x.actor_id for x in store.actors(code) if x.kind == "boss"}
    ours: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for b in aggro_bands(a):  # merge instances of one NPC actor, as WCL's table does
        ours.setdefault((b.npc_id, b.player_id), []).append((b.start_ms, b.end_ms))
    ours = {k: _merged(v) for k, v in ours.items()}
    table = json.loads((FIXTURES / "wcl_views" / f"{code}_{fight}_threat_table.json").read_text())
    start = a.pull.start_ms
    wcl = {
        (t["id"], p["id"]): _merged([(b["startTime"] - start, b["endTime"] - start) for b in t["bands"]])
        for p in table["data"]["threat"]
        for t in p["targets"]
    }
    keys = set(wcl) | set(ours)
    assert sum(len(v) for v in wcl.values()) == wcl_bands
    assert sum(len(v) for v in ours.values()) == wcl_bands
    assert sum(1 for k in keys for b in wcl.get(k, []) if b not in ours.get(k, [])) == differing
    # Everything we call aggro, WCL does too (ours only ever ends a band earlier).
    assert sum(_overlap(ours.get(k, []), wcl.get(k, [])) for k in keys) == sum(
        e - s for v in ours.values() for s, e in v
    )
    # On single-instance bosses, the two never name different players at the same moment.
    wrong = sum(
        _overlap(o, w)
        for (n1, p1), o in ours.items()
        for (n2, p2), w in wcl.items()
        if n1 == n2 and n1 in bosses and p1 != p2
    )
    assert wrong == 0
