"""
tests/unit/encounter/scene/test_casts.py

``encounter.scene``'s casts on made-up rows: every way a cast ends, the ties between them, targets, hits, pets, NPC
instances and pulls with something missing. Recorded pulls are in ``tests/unit/api/test_scene_route.py``.
"""

from __future__ import annotations

import polars as pl

from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Actor, Pull
from khadbot.encounter.scene import PullScene, SceneSource, build_scene
from khadbot.encounter.scene.casts import HIT_AFTER_MS, SceneCast
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA

PULL_MS = 60_000
ALICE, BOB, PET, BOSS, ADD, ENVIRONMENT = 1, 2, 3, 10, 11, -1
BOLT, BOLT_DAMAGE, SLAM, SLAM_DAMAGE, KICK, BITE = 900_401, 900_402, 900_501, 900_502, 900_701, 900_702
ABILITIES = {BOLT: "Bolt", BOLT_DAMAGE: "Bolt", SLAM: "Slam", SLAM_DAMAGE: "Shockwave", KICK: "Kick", BITE: "Bite"}


def _actor(actor_id: int, name: str, kind: str, owner: int | None = None) -> Actor:
    return Actor(
        actor_id=actor_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        wcl_type=None,
        sub_type=None,
        owner_id=owner,
        game_id=actor_id * 100 if kind in ("npc", "boss") else None,
    )


ACTORS = [
    _actor(ALICE, "Alice", "player"),
    _actor(BOB, "Bob", "player"),
    _actor(PET, "Rex", "pet", owner=BOB),
    _actor(BOSS, "Boss", "boss"),
    _actor(ADD, "Add", "npc"),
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
    friendly_player_ids=[ALICE, BOB],
)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def _row(
    t: int, data_type: str, kind: str, source: int | None, target: int | None, ability: int | None, **more
) -> dict:
    friendly = {ALICE, BOB, PET}
    return {
        "t_ms": t,
        "data_type": data_type,
        "type": kind,
        "source_id": source,
        "target_id": target,
        "ability_id": ability,
        "source_friendly": source in friendly,
        "target_friendly": target in friendly,
        **more,
    }


def begin(t: int, ability: int = BOLT, caster: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "Casts", "begincast", caster, ENVIRONMENT, ability, source_instance=instance)


def finish(
    t: int,
    ability: int = BOLT,
    caster: int = BOSS,
    target: int | None = ENVIRONMENT,
    instance: int | None = None,
    **more,
) -> dict:
    return _row(t, "Casts", "cast", caster, target, ability, source_instance=instance, **more)


def kick(t: int, stopped: int = BOLT, target: int = BOSS, by: int = ALICE, instance: int | None = None) -> dict:
    return _row(t, "Interrupts", "interrupt", by, target, KICK, extra_ability_id=stopped, target_instance=instance)


def death(t: int, target: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "Threat", "death", None, target, None, target_instance=instance)


def hit(t: int, player: int, ability: int = BOLT_DAMAGE, caster: int = BOSS, instance: int | None = None) -> dict:
    return _row(t, "DamageTaken", "damage", caster, player, ability, amount=1, source_instance=instance)


def scene(
    *rows: dict,
    positions: list[tuple] | None = None,
    enc: EncounterFile | None = None,
    truncated: list[str] | None = None,
) -> PullScene:
    blank = dict.fromkeys(EVENT_SCHEMA)
    events = pl.DataFrame(
        [{**blank, "seq": i, **r} for i, r in enumerate(sorted(rows, key=lambda r: r["t_ms"]))], schema=EVENT_SCHEMA
    )
    placed = [(0, BOSS, None, 0, 0, 7), (0, ADD, 1, 0, 0, 7)] if positions is None else positions
    table = pl.DataFrame([dict(zip(POSITION_SCHEMA, p, strict=True)) for p in placed], schema=POSITION_SCHEMA)
    return build_scene(SceneSource.of(PULL, events, table, ACTORS, ABILITIES, enc, truncated or []))


def only(result: PullScene) -> SceneCast:
    [cast] = result.casts
    return cast


# ---------------------------------------------------------------------------
# Endings
# ---------------------------------------------------------------------------


def test_a_finished_cast_has_its_own_length_target_and_hits():
    cast = only(scene(begin(1_000), finish(3_000, target=ALICE), hit(3_020, ALICE), hit(3_020, BOB)))
    assert (cast.ended, cast.start_ms, cast.end_ms, cast.length_ms) == ("finished", 1_000, 3_000, 2_000)
    assert cast.target is not None and (cast.target.actor_id, cast.target.instance) == (ALICE, None)
    assert cast.hit == [ALICE, BOB]
    assert cast.kick is None
    assert cast.event_ref == "ev:MADEUP01:1:event:0"


def test_a_kicked_cast_takes_its_length_from_the_spells_finished_ones_and_has_no_target():
    casts = scene(begin(1_000), finish(3_000, target=ALICE), begin(10_000), kick(11_000, by=BOB)).casts
    kicked = casts[1]
    assert (kicked.ended, kicked.end_ms, kicked.length_ms) == ("kicked", 11_000, 2_000)
    assert kicked.kick is not None
    assert (kicked.kick.t_ms, kicked.kick.player_id, kicked.kick.ability_id) == (11_000, BOB, KICK)
    assert kicked.target is None and kicked.hit == []


def test_a_pets_kick_is_its_owners_and_an_unknown_kicker_is_null():
    assert only(scene(begin(1_000), kick(2_000, by=PET))).kick.player_id == BOB
    assert only(scene(begin(1_000), kick(2_000, by=99))).kick.player_id is None


def test_a_spell_that_never_finished_has_no_length():
    cast = only(scene(begin(1_000), kick(2_000)))
    assert (cast.ended, cast.length_ms) == ("kicked", None)


def test_finishes_too_far_apart_give_no_length():
    rows = [begin(1_000), finish(3_000), begin(10_000), finish(14_000), begin(20_000), kick(21_000)]
    assert [c.length_ms for c in scene(*rows).casts] == [2_000, 4_000, None]


def test_an_interrupted_cast_that_ran_past_the_usual_length_has_none():
    casts = scene(begin(1_000), finish(3_000), begin(10_000), kick(15_000)).casts
    assert (casts[1].ended, casts[1].length_ms) == ("kicked", None)


def test_a_caster_that_dies_mid_cast():
    cast = only(scene(begin(1_000), death(1_800)))
    assert (cast.ended, cast.end_ms) == ("caster_died", 1_800)


def test_a_death_long_after_the_cast_should_have_finished_is_not_its_ending():
    casts = scene(begin(1_000), finish(3_000), begin(10_000), death(30_000)).casts
    assert (casts[1].ended, casts[1].end_ms) == ("not_logged", 12_000)


def test_the_earliest_ending_wins():
    assert only(scene(begin(1_000), kick(2_000), death(2_500))).ended == "kicked"
    assert only(scene(begin(1_000), death(2_000), kick(2_500))).ended == "caster_died"
    assert only(scene(begin(1_000), kick(2_000), finish(2_500))).ended == "kicked"
    # Some NPCs have a death row and act on, so a finish outranks it.
    assert only(scene(begin(1_000), death(2_000), finish(2_500))).ended == "finished"
    # In one millisecond the finish stands.
    assert only(scene(begin(1_000), finish(2_000), kick(2_000))).ended == "finished"


def test_a_kick_after_the_finish_stopped_the_channel():
    cast = only(scene(begin(1_000), finish(3_000), kick(4_500)))
    assert (cast.ended, cast.end_ms) == ("finished", 3_000)
    assert cast.kick is not None and cast.kick.t_ms == 4_500


def test_a_cast_still_running_when_the_pull_ends():
    casts = scene(begin(1_000), finish(3_000), begin(PULL_MS - 500)).casts
    assert (casts[1].ended, casts[1].end_ms, casts[1].length_ms) == ("pull_ended", PULL_MS, 2_000)


def test_a_cast_with_no_ending_stops_at_the_casters_next_cast_or_has_no_end():
    recast, last = scene(begin(1_000), begin(5_000, SLAM)).casts
    assert (recast.ended, recast.end_ms) == ("not_logged", 5_000)
    assert (last.ended, last.end_ms, last.length_ms) == ("not_logged", None, None)


def test_a_finish_after_the_casters_next_start_is_not_this_casts():
    first, second = scene(begin(1_000), begin(2_000), finish(4_000)).casts
    assert first.ended == "not_logged"
    assert (second.ended, second.length_ms) == ("finished", 2_000)


def test_a_kick_of_another_spell_ends_nothing():
    assert only(scene(begin(1_000), kick(2_000, stopped=SLAM))).ended == "not_logged"


def test_a_cast_row_without_a_start_is_left_out():
    assert scene(finish(3_000)).casts == []


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------


def test_two_instances_cast_at_once():
    rows = [begin(1_000, caster=ADD, instance=1), begin(1_500, caster=ADD, instance=2)]
    rows += [kick(2_000, target=ADD, instance=2), finish(3_000, caster=ADD, instance=1)]
    one, two = scene(*rows).casts
    assert (one.caster.instance, one.ended) == (1, "finished")
    assert (two.caster.instance, two.ended) == (2, "kicked")


def test_a_missing_instance_and_1_are_one_unit_named_as_the_positions_name_it():
    # The cast rows carry no number; the kick and the position samples say 1.
    numbered = scene(begin(1_000, caster=ADD), kick(2_000, target=ADD, instance=1))
    assert (only(numbered).ended, only(numbered).caster.instance) == ("kicked", 1)
    # Here the samples carry none and the cast rows do.
    plain = scene(begin(1_000, instance=1), finish(3_000, instance=1))
    assert (only(plain).ended, only(plain).caster.instance) == ("finished", None)
    assert numbered.unplaced_units == plain.unplaced_units == []


def test_an_npc_without_a_position_is_named_once_and_players_never_are():
    rows = [begin(1_000, caster=ADD, instance=4), finish(3_000, caster=ADD, instance=4, target=ALICE)]
    rows += [begin(5_000, caster=ADD, instance=4)]
    [unit] = scene(*rows).unplaced_units
    assert (unit.actor_id, unit.instance, unit.name, unit.game_id) == (ADD, 4, "Add", ADD * 100)


def test_a_sample_on_map_zero_places_nobody():
    # The positions route drops those samples, so it lists no such unit.
    result = scene(begin(1_000), positions=[(0, BOSS, None, 0, 0, 0)])
    assert [u.actor_id for u in result.unplaced_units] == [BOSS]


def test_a_pull_without_positions_still_has_casts():
    result = scene(begin(1_000), finish(3_000), positions=[])
    assert only(result).ended == "finished"
    assert [u.name for u in result.unplaced_units] == ["Boss"]


# ---------------------------------------------------------------------------
# Targets and hits
# ---------------------------------------------------------------------------


def test_the_environment_and_the_caster_itself_are_no_target():
    assert only(scene(begin(1_000), finish(3_000))).target is None
    assert only(scene(begin(1_000), finish(3_000, target=BOSS))).target is None


def test_another_npc_is_a_target():
    target = only(scene(begin(1_000), finish(3_000, target=ADD, target_instance=None))).target
    assert target is not None and (target.actor_id, target.instance) == (ADD, 1)


def test_a_target_named_beside_the_finish_counts_unless_there_are_several():
    beside = [begin(1_000), finish(3_000), finish(3_020, BOLT_DAMAGE, target=ALICE)]
    cast = only(scene(*beside))
    assert cast.target is not None and cast.target.actor_id == ALICE
    assert only(scene(*beside, finish(3_030, BOLT_DAMAGE, target=BOB))).target is None
    # Too long after, or another spell: not this cast's.
    assert only(scene(begin(1_000), finish(3_000), finish(3_500, BOLT_DAMAGE, target=ALICE))).target is None
    assert only(scene(begin(1_000), finish(3_000), finish(3_020, SLAM, target=ALICE))).target is None


def test_hits_are_the_casters_own_of_that_spell_within_the_window():
    late = 3_000 + HIT_AFTER_MS + 1
    rows = [begin(1_000), finish(3_000), hit(3_010, ALICE)]
    assert only(scene(*rows, hit(late, BOB))).hit == [ALICE]
    assert only(scene(*rows, hit(3_010, BOB, SLAM_DAMAGE))).hit == [ALICE]
    assert only(scene(*rows, hit(3_010, BOB, caster=ADD))).hit == [ALICE]


def _file(*ability_ids: int) -> EncounterFile:
    every = {"difficulties": ["heroic"]}
    slam = {"id": "slam", "name": "Slam", "ability_ids": list(ability_ids), "kind": "unavoidable", **every}
    return EncounterFile.model_validate(
        {
            "encounter_id": 1,
            "name": "Made up",
            "zone": {"id": 1, "name": "Nowhere"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "One", "start": {"trigger": "pull"}, **every}],
            "mechanics": [slam],
        }
    )


def test_a_mechanic_joins_a_cast_to_damage_under_another_name():
    rows = [begin(1_000, SLAM), finish(3_000, SLAM), hit(3_010, ALICE, SLAM_DAMAGE)]
    alone = only(scene(*rows))
    assert (alone.mechanic_id, alone.hit) == (None, [])
    joined = only(scene(*rows, enc=_file(SLAM, SLAM_DAMAGE)))
    assert (joined.mechanic_id, joined.hit) == ("slam", [ALICE])


# ---------------------------------------------------------------------------
# Gaps
# ---------------------------------------------------------------------------


def test_rows_cut_short_are_a_gap_and_none_are_not():
    assert scene().gaps == [] and scene().casts == []
    [gap] = scene(begin(1_000), truncated=["Casts-Enemies"]).gaps
    assert (gap.section, gap.reason, gap.partial) == ("casts", "truncated", True)
    assert scene(truncated=["Interrupts"]).gaps[0].partial is False
    assert scene(begin(1_000), truncated=["Healing"]).gaps == []  # nothing the casts read
