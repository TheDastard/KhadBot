"""
tests/unit/encounter/scene/test_bursts.py

``encounter.scene``'s raid bursts on made-up rows: what counts as one, damage over time, steady pulses, and every way a
burst's source is settled or left unknown. Recorded pulls are in ``tests/unit/api/test_scene_route.py``.
"""

from __future__ import annotations

from collections.abc import Sequence

import polars as pl
import pytest

from khadbot.encounter.config_files import EncounterFile, ReplayOutcome, ReplayView, ReplayViewDebuff
from khadbot.encounter.models import Actor, Pull
from khadbot.encounter.scene import PullScene, SceneSource, build_scene
from khadbot.encounter.scene.bursts import (
    BEAT_SLACK_MS,
    END_BEFORE_MS,
    LINK_VOLLEYS,
    SPOT_MAX_AGE_MS,
    WINDOW_MS,
    SceneBurst,
)
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA

PULL_MS = 300_000
RAID = list(range(1, 11))  # ten players
ANA, BEN, CAT = RAID[:3]
BOSS, ADD, CRATE, ENVIRONMENT = 50, 51, 52, -1
BLAST, INFECTION, ROT, SCREAM, FEAR, HEX = 900_801, 900_802, 900_803, 900_804, 900_805, 900_806
ABILITIES = {BLAST: "Blast", INFECTION: "Infection", ROT: "Rot", SCREAM: "Fear", FEAR: "Fear", HEX: "Hex"}


def _actor(actor_id: int, name: str, kind: str) -> Actor:
    return Actor(
        actor_id=actor_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        wcl_type=None,
        sub_type=None,
        owner_id=None,
        game_id=actor_id * 100 if kind in ("npc", "boss") else None,
    )


ACTORS = [
    *(_actor(p, f"Player{p}", "player") for p in RAID),
    _actor(BOSS, "Boss", "boss"),
    _actor(ADD, "Add", "npc"),
    _actor(CRATE, "Crate", "npc"),
    _actor(ENVIRONMENT, "Environment", "npc"),
]
PULL = Pull(
    report_code="MADEUP01",
    fight_id=1,
    encounter_id=1,
    encounter_name="Made up",
    difficulty=4,
    kill=False,
    start_ms=0,
    end_ms=PULL_MS,
    duration_ms=PULL_MS,
    last_phase=None,
    boss_pct=None,
    friendly_player_ids=RAID,
)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def _row(t: int, data_type: str, kind: str, source: int | None, target: int, ability: int | None, **more) -> dict:
    return {
        "t_ms": t,
        "data_type": data_type,
        "type": kind,
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "source_friendly": source in RAID,
        "target_friendly": target in RAID,
        **more,
    }


def blast(
    t: int, ability: int = BLAST, by: int | None = BOSS, on: Sequence[int] = RAID, instance: int | None = None, **more
) -> list[dict]:
    """One hit on each of ``on``, a millisecond after the last."""
    amounts = {"amount": 100, "absorbed": 20, **more}
    return [
        _row(t + i, "DamageTaken", "damage", by, p, ability, source_instance=instance, **amounts)
        for i, p in enumerate(on)
    ]


def aura(t: int, kind: str, on: Sequence[int], ability: int, by: int = BOSS, instance: int | None = None) -> list[dict]:
    return [_row(t, "Debuffs", f"{kind}debuff", by, p, ability, source_instance=instance) for p in on]


def carried(start: int, end: int, player: int, ability: int = INFECTION) -> list[dict]:
    return aura(start, "apply", [player], ability) + aura(end, "remove", [player], ability)


def death(t: int, unit: int, instance: int | None = None) -> dict:
    return _row(t, "Deaths", "death", None, unit, None, target_instance=instance)


def cast(t: int, ability: int = BLAST, by: int = BOSS) -> dict:
    return _row(t, "Casts", "cast", by, ENVIRONMENT, ability)


def scene(
    *rows: dict | list[dict],
    positions: list[tuple] | None = None,
    enc: EncounterFile | None = None,
    truncated: list[str] | None = None,
    replay: ReplayView | None = None,
) -> PullScene:
    flat = [r for row in rows for r in (row if isinstance(row, list) else [row])]
    blank = dict.fromkeys(EVENT_SCHEMA)
    events = pl.DataFrame(
        [{**blank, "seq": i, **r} for i, r in enumerate(sorted(flat, key=lambda r: r["t_ms"]))], schema=EVENT_SCHEMA
    )
    placed = [(0, BOSS, None, 0, 0, 7)] if positions is None else positions
    table = pl.DataFrame([dict(zip(POSITION_SCHEMA, p, strict=True)) for p in placed], schema=POSITION_SCHEMA)
    return build_scene(SceneSource.of(PULL, events, table, ACTORS, ABILITIES, enc, truncated or [], replay=replay))


def bursts(*rows: dict | list[dict], **options) -> list[SceneBurst]:
    return scene(*rows, **options).bursts


def named(found: list[SceneBurst]) -> list[tuple[str, list[int]]]:
    return [(b.source, [u.actor_id for u in b.sources]) for b in found]


# ---------------------------------------------------------------------------
# What a burst is
# ---------------------------------------------------------------------------


def test_a_burst_carries_who_it_hit_the_damage_and_its_first_row():
    [burst] = bursts(blast(5_000))
    assert (burst.t_ms, burst.ability_id, burst.mechanic_id) == (5_000, BLAST, None)
    assert burst.hit == RAID
    assert burst.damage == 10 * 120  # what shields absorbed counts
    assert (burst.pulses, burst.until_ms) == (1, 5_000)
    assert burst.event_ref == "ev:MADEUP01:1:event:0"


def test_two_thirds_of_the_living_make_a_burst():
    assert len(bursts(blast(5_000, on=RAID[:7]))) == 1
    assert bursts(blast(5_000, on=RAID[:6])) == []
    # With two dead, six of eight are enough.
    dead = [death(1_000, p) for p in RAID[8:]]
    assert len(bursts(dead, blast(5_000, on=RAID[:6]))) == 1
    # A player seen casting again counts as living.
    back = _row(4_000, "Casts", "cast", RAID[8], ENVIRONMENT, HEX)
    assert len(bursts(dead, back, blast(5_000, on=RAID[:6]))) == 1  # six of nine
    assert bursts(dead, back, blast(5_000, on=RAID[:5])) == []


def test_the_last_few_alive_are_no_raid():
    dead = [death(1_000, p) for p in RAID[4:]]
    assert bursts(dead, blast(5_000, on=RAID[:4])) == []


def test_hits_apart_are_not_one_burst():
    late = WINDOW_MS + 10
    assert bursts(blast(5_000, on=RAID[:5]), blast(5_000 + late, on=RAID[5:])) == []
    assert len(bursts(blast(5_000, on=RAID[:5]), blast(5_050, on=RAID[5:]))) == 1


def test_players_spells_are_left_out():
    assert bursts(blast(5_000, by=ANA)) == []


# ---------------------------------------------------------------------------
# Damage over time
# ---------------------------------------------------------------------------


def _rot(start: int, ticks: Sequence[int], instance: int | None = None) -> list[dict]:
    rows = aura(start, "apply", RAID, ROT, by=ADD, instance=instance)
    rows += [r for t in ticks for r in blast(t, ROT, by=ADD, instance=instance)]
    return rows + aura(ticks[-1] + 20, "remove", RAID, ROT, by=ADD, instance=instance)


def test_a_debuffs_ticks_are_one_burst_at_the_application_hit():
    [burst] = bursts(_rot(5_000, [5_000, 6_000, 7_300, 8_000]))
    assert (burst.t_ms, burst.pulses, burst.damage) == (5_000, 1, 10 * 120)


def test_a_debuff_that_hits_only_later_is_a_burst_at_its_first_tick():
    assert [b.t_ms for b in bursts(_rot(5_000, [7_000, 9_000, 11_100]))] == [7_000]


def test_each_application_and_each_new_stack_is_a_burst():
    again = bursts(_rot(5_000, [5_000, 6_000]), _rot(20_000, [20_000, 21_000]))
    assert [b.t_ms for b in again] == [5_000, 20_000]
    stack = [{**r, "type": "applydebuffstack"} for r in aura(6_700, "apply", RAID, ROT, by=ADD)]
    assert [b.t_ms for b in bursts(_rot(5_000, [5_000, 6_000, 6_700, 8_000]), stack)] == [5_000, 6_700]


def test_two_adds_debuffs_on_one_player_dont_end_each_other():
    # The first add's runs out while the second's still ticks.
    found = bursts(_rot(5_000, [5_000, 6_000, 7_000], instance=1), _rot(6_500, [6_500, 7_600, 8_400], instance=2))
    assert [(b.t_ms, b.sources[0].instance) for b in found] == [(5_000, 1), (6_500, 2)]


def test_a_steady_pulse_is_one_burst_that_says_how_long_it_went_on():
    pulses = [r for t in range(5_000, 25_000, 2_000) for r in blast(t)]
    [burst] = bursts(pulses)
    assert (burst.t_ms, burst.pulses, burst.until_ms) == (5_000, 10, 23_000)
    # After a break it starts anew.
    later = [r for t in range(61_000, 69_000, 2_000) for r in blast(t)]
    assert [(b.t_ms, b.pulses) for b in bursts(pulses, later)] == [(5_000, 10), (61_000, 4)]


def test_two_things_pulsing_in_turn_are_two_bursts():
    rows = [r for start in (5_000, 5_700) for t in range(start, start + 20_000, 2_000) for r in blast(t)]
    assert [(b.t_ms, b.pulses) for b in bursts(rows)] == [(5_000, 10), (5_700, 10)]


def test_repeated_hits_off_the_beat_stay_apart():
    times = [5_000, 6_000, 7_000 + 3 * BEAT_SLACK_MS, 9_500]
    assert [b.t_ms for b in bursts(*(blast(t) for t in times))] == times
    assert len(bursts(blast(5_000), blast(7_000))) == 2  # two hits make no beat


# ---------------------------------------------------------------------------
# The source the log names
# ---------------------------------------------------------------------------


def test_a_boss_and_an_add_are_themselves_and_the_environment_is_unknown():
    found = bursts(blast(5_000), blast(9_000, ROT, by=ADD, instance=3), blast(12_000, HEX, by=ENVIRONMENT))
    assert named(found) == [("boss", [BOSS]), ("add", [ADD]), ("unknown", [])]
    assert found[1].sources[0].instance == 3
    assert named(bursts(blast(5_000, by=None))) == [("unknown", [])]


# ---------------------------------------------------------------------------
# A player's debuff sets it off
# ---------------------------------------------------------------------------


def _infections(*ends: tuple[int, int]) -> list[dict]:
    return [r for t, player in ends for r in carried(t - 4_000, t, player)]


THREE = _infections((10_000, ANA), (17_000, BEN), (31_000, CAT))
BLASTS = [r for t in (10_010, 17_010, 31_010) for r in blast(t)]


def test_an_unknown_debuff_that_always_ends_as_the_raid_is_hit_names_its_carriers():
    # Another name and no encounter file: the log alone, though it credits the boss.
    assert named(bursts(THREE, BLASTS)) == [("player", [ANA]), ("player", [BEN]), ("player", [CAT])]


def test_too_few_hits_to_tell_from_timing_are_unknown():
    assert LINK_VOLLEYS == 3
    two = [_infections((10_000, ANA), (17_000, BEN)), blast(10_010), blast(17_010)]
    assert named(bursts(*two)) == [("unknown", [])] * 2


def _file(*mechanics: dict) -> EncounterFile:
    every = {"difficulties": ["heroic"]}
    return EncounterFile.model_validate(
        {
            "encounter_id": 1,
            "name": "Made up",
            "zone": {"id": 1, "name": "Nowhere"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "One", "start": {"trigger": "pull"}, **every}],
            "mechanics": [{**every, **m} for m in mechanics],
        }
    )


def _leads_to(effect: str) -> ReplayView:
    debuff = ReplayViewDebuff(
        mechanic_id="infection",
        name="Infection",
        dispellable=True,
        lasts_ms=None,
        no_fixed_length=False,
        then=ReplayOutcome.model_validate({"effect": effect, "when": ["dispel", "expiry"], "label": "Explodes"}),
        radius=None,
        stack_limit=None,
        tank_stacks=None,
    )
    return ReplayView(debuffs={INFECTION: debuff})


def test_the_encounter_file_settles_it_from_the_first_hit():
    one = [_infections((10_000, ANA)), blast(10_010)]
    assert named(bursts(*one)) == [("unknown", [])]
    assert named(bursts(*one, replay=_leads_to("explode"))) == [("player", [ANA])]
    # What it leads to must be something that can hit the raid.
    assert named(bursts(*one, replay=_leads_to("control"))) == [("unknown", [])]


def test_a_debuff_of_the_same_spell_settles_it_from_the_first_hit():
    assert named(bursts(carried(6_000, 10_000, BEN, FEAR), blast(10_010, SCREAM))) == [("player", [BEN])]


def test_one_mechanic_joins_a_debuff_and_its_damage_under_other_names():
    both = _file({"id": "infection", "name": "I", "ability_ids": [INFECTION, BLAST], "kind": "dispel"})
    [burst] = bursts(_infections((10_000, ANA)), blast(10_010), enc=both)
    assert (burst.mechanic_id, named([burst])) == ("infection", [("player", [ANA])])


def test_a_death_that_ends_the_debuff_sets_it_off_too():
    rows = [*THREE, *_infections((40_000, BEN)), death(40_000, BEN), *BLASTS]
    survivors = [p for p in RAID if p != BEN]
    assert named(bursts(rows, blast(40_010, on=survivors)))[-1] == ("player", [BEN])


def test_a_debuff_only_a_death_ended_names_nobody():
    rows = [*carried(6_000, 10_000, ANA, FEAR), death(10_000, ANA), *blast(10_010, SCREAM, on=RAID[1:])]
    assert named(bursts(rows)) == [("unknown", [])]


def test_a_hit_with_no_ended_debuff_is_unknown_never_the_boss():
    ends = _infections(*((10_000 + 7_000 * i + 300 * i**2, RAID[i]) for i in range(5)))
    hits = [r for i in range(5) for r in blast(10_010 + 7_000 * i + 300 * i**2)]
    found = bursts(ends, hits, blast(90_000))
    assert named(found) == [*(("player", [RAID[i]]) for i in range(5)), ("unknown", [])]


def test_two_at_once_are_both_named_when_both_went_off_and_neither_when_one_did():
    ended = _infections((40_000, CAT), (40_020, ANA))
    both = bursts(THREE, BLASTS, ended, blast(40_010), blast(40_030))
    assert named(both)[3:] == [("player", [ANA, CAT])]
    assert both[-1].at is None  # no one spot
    one = bursts(THREE, BLASTS, ended, blast(40_010))
    assert named(one)[3:] == [("unknown", [])]


def test_the_first_player_hit_or_the_nearest_is_never_named():
    rows = [r for t in (10_010, 17_010, 31_010) for r in blast(t, on=[CAT, *RAID[3:], ANA, BEN])]
    assert named(bursts(THREE, rows)) == [("player", [ANA]), ("player", [BEN]), ("player", [CAT])]


def test_a_debuff_that_also_ends_at_other_times_is_no_link():
    more = _infections(*((50_000 + 3_000 * i, RAID[4 + i % 5]) for i in range(5)))
    assert named(bursts(THREE, BLASTS, more)) == [("boss", [BOSS])] * 3


def test_an_end_too_long_before_the_hit_is_no_link():
    late = [r for t in (10_000, 17_000, 31_000) for r in blast(t + END_BEFORE_MS + 1)]
    assert named(bursts(THREE, late)) == [("boss", [BOSS])] * 3


def test_damage_that_strips_a_debuff_wasnt_set_off_by_it():
    # Each hit ends the debuff on three players at once, and lands once.
    ends = [r for t in (10_000, 17_000, 31_000) for p in (ANA, BEN, CAT) for r in carried(t - 4_000, t, p)]
    assert named(bursts(ends, BLASTS)) == [("boss", [BOSS])] * 3


def test_the_debuff_the_damage_leaves_isnt_what_set_it_off():
    rows = [r for t in (10_000, 17_000, 31_000) for r in blast(t, ROT) + carried(t - 4_000, t, ANA, ROT)]
    assert named(bursts(rows)) == [("boss", [BOSS])] * 3


def test_a_boss_that_finishes_a_cast_as_it_hits_is_the_source_whoever_it_marked():
    casts = [cast(t) for t in (10_005, 17_005, 31_005)]
    assert named(bursts(THREE, BLASTS, casts)) == [("boss", [BOSS])] * 3
    assert named(bursts(THREE, BLASTS, [cast(t, HEX) for t in (10_005, 17_005, 31_005)]))[0] == ("player", [ANA])


def test_evenly_spaced_carriers_are_not_a_steady_pulse():
    ends = _infections((10_000, ANA), (12_000, BEN), (14_000, CAT), (16_000, ANA))
    found = bursts(ends, [r for t in range(10_010, 17_000, 2_000) for r in blast(t)])
    assert named(found) == [("player", [ANA]), ("player", [BEN]), ("player", [CAT]), ("player", [ANA])]


def test_a_debuff_ending_during_a_steady_pulse_names_nobody():
    pulses = [r for t in range(10_010, 30_000, 2_000) for r in blast(t, SCREAM)]
    assert named(bursts(pulses, carried(6_000, 14_000, ANA, FEAR))) == [("boss", [BOSS])]


# ---------------------------------------------------------------------------
# An add's death sets it off
# ---------------------------------------------------------------------------


def test_an_adds_death_the_log_credits_to_the_boss():
    deaths = [death(10_000, CRATE, 1), death(17_000, CRATE, 2), death(31_000, CRATE, 3), death(31_020, CRATE, 4)]
    found = bursts(deaths, BLASTS, blast(31_030))
    assert named(found) == [("add", [CRATE]), ("add", [CRATE]), ("add", [CRATE, CRATE])]
    assert [u.instance for b in found for u in b.sources] == [1, 2, 3, 4]


def test_adds_the_log_names_need_no_deaths():
    # Two die at once and each names its own damage, so neither is in doubt.
    deaths = [death(t, ADD, i) for i, t in ((1, 10_000), (2, 10_000), (3, 17_000), (4, 31_000))]
    hits = [r for i, t in ((1, 10_010), (2, 10_020), (3, 17_010), (4, 31_010)) for r in blast(t, by=ADD, instance=i)]
    assert [(b.source, b.sources[0].instance) for b in bursts(deaths, hits)] == [
        ("add", 1),
        ("add", 2),
        ("add", 3),
        ("add", 4),
    ]


# ---------------------------------------------------------------------------
# Where, and what's missing
# ---------------------------------------------------------------------------


def test_the_spot_is_the_sources_last_recent_position():
    positions = [(9_500, ANA, None, 100, 200, 7), (10_020, ANA, None, 900, 900, 7)]
    [burst, *_] = bursts(THREE, BLASTS, positions=positions)
    assert burst.at is not None
    assert (burst.at.x, burst.at.y, burst.at.uimap_id) == (2.0, -1.0, 7)  # world yards, never a later sample


@pytest.mark.parametrize(
    "sample", [(10_010 - SPOT_MAX_AGE_MS - 1, ANA, None, 100, 200, 7), (9_900, ANA, None, 1, 2, 0)]
)
def test_an_old_or_mapless_position_gives_no_spot(sample):
    [burst, *_] = bursts(THREE, BLASTS, positions=[sample])
    assert (named([burst]), burst.at) == ([("player", [ANA])], None)


def test_an_adds_spot_is_its_own_instances():
    positions = [(4_900, ADD, 1, 100, 0, 7), (4_950, ADD, 2, 300, 0, 7)]
    [burst] = bursts(blast(5_000, by=ADD, instance=2), positions=positions)
    assert burst.at is not None and burst.at.y == -3.0


def test_a_source_the_log_never_places_is_listed():
    result = scene(blast(5_000, by=ADD, instance=4))
    assert [(u.actor_id, u.instance) for u in result.unplaced_units] == [(ADD, 4)]


def test_a_pull_without_positions_still_has_bursts():
    assert named(bursts(THREE, BLASTS, positions=[]))[0] == ("player", [ANA])


def test_rows_cut_short_are_a_gap():
    assert scene().bursts == [] and "bursts" not in {g.section for g in scene().gaps}
    gaps = scene(blast(5_000), truncated=["DamageTaken"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "bursts"] == [("truncated", True)]
    assert "bursts" not in {g.section for g in scene(truncated=["Healing"]).gaps}
