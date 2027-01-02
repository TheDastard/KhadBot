"""
tests/unit/api/test_positions.py

``GET /v1/reports/{code}/pulls/{fight}/positions`` on the synthetic report (its positions are generated, see
``tests/fixtures/encounter/wcl/README.md``) and on the recorded reports, and the builders behind it.
"""

from __future__ import annotations

import polars as pl
import pytest
import yaml
from helpers.api.datasets import MULTI_GROUP_REPORT, build_synth
from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE, install_synth_encounter

from khadbot.api.positions import (
    DEATH_ECHO_MS,
    QUIET_MS,
    TRACK_THIN_MS,
    _debuffs,
    _tracks,
    drop_death_echoes,
    npc_deaths,
    npc_departures,
    thin_track,
)
from khadbot.api.schemas import PullPositions
from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.analysis.units import number_npcs, numbered_npcs
from khadbot.encounter.config_files import load_encounter_view
from khadbot.encounter.models import FetchManifest, ManifestEntry
from khadbot.encounter.spec_roles import Spec, SpecRoles
from khadbot.encounter.store import EVENT_SCHEMA, POSITION_SCHEMA

SYNTH_MAP = 900001
LONGEST_RECORDED = (MULTI_GROUP_REPORT, 15)  # Heroic Ula'tek, 618 s


def get(client, code: str, fight: int, **headers):
    return client.get(f"/v1/reports/{code}/pulls/{fight}/positions", headers=headers)


def parsed(client, code: str, fight: int) -> PullPositions:
    resp = get(client, code, fight)
    assert resp.status_code == 200, resp.text
    return PullPositions.model_validate(resp.json())


def events_frame(rows: list[dict]) -> pl.DataFrame:
    full = [{**{c: None for c in EVENT_SCHEMA}, "seq": i, **r} for i, r in enumerate(rows)]
    return pl.DataFrame(full, schema=EVENT_SCHEMA)


def positions_frame(rows: list[tuple]) -> pl.DataFrame:
    cols = list(POSITION_SCHEMA)
    return pl.DataFrame([dict(zip(cols, r, strict=True)) for r in rows], schema=POSITION_SCHEMA)


# ===========================================================================
# Builders
# ===========================================================================


def test_to_world_swaps_the_axes_and_scales_to_yards():
    assert to_world(-52_000, 102_000) == (1020.0, 520.0)
    assert to_world(150, -250) == (-2.5, -1.5)


def test_thinning_keeps_the_first_sample_each_interval_and_every_map_change():
    t = [0, 50, 199, 200, 390, 410, 420, 430]
    maps = [1, 1, 1, 1, 1, 1, 2, 2]
    keep = thin_track(t, maps, 200)
    assert [t[i] for i in keep] == [0, 200, 410, 420]  # 420 is the first on map 2; 430 follows it too closely


def test_tracks_drop_map_zero_and_thin_players_and_npcs_alike():
    rows = [(t, 1, None, 100 * t, 200 * t + 100, 7) for t in range(0, 1000, 50)]  # a player every 50 ms
    rows += [(500, 1, None, 5, 5, 0)]  # map 0
    # An NPC hit in bursts, as the damage it takes places it: three hits in 15 ms, another at 210 ms, a lone sample
    # 5 s later.
    rows += [(5, 2, 3, 5, 5, 7), (10, 2, 3, 5, 5, 7), (20, 2, 3, 5, 5, 7), (210, 2, 3, 5, 5, 7), (5_210, 2, 3, 5, 5, 7)]
    rows += [(10, 9, None, 1, 1, 7)]  # an actor the report doesn't list
    tracks, floors = _tracks(positions_frame(rows), {1: "player", 2: "npc"})
    player, npc = tracks
    assert player.t_ms == [0, 200, 400, 600, 800]
    assert (player.x[1], player.y[1]) == (401.0, -200.0)  # at 200 ms: x = 20000, y = 40100 WCL units
    assert (player.x[0], str(player.y[0])) == (1.0, "0.0")  # never a negative zero
    assert (npc.actor_id, npc.instance, npc.t_ms) == (2, 3, [5, 210, 5_210])
    assert floors == [7]


def test_a_sample_at_the_worlds_origin_places_nothing():
    # WCL logged two hits on an add at exactly (0, 0), 1,100 yd from its room, and the replay zoomed out to fit them.
    room = [(1_000, 2, 1, 2_096, 113_734, 7), (3_000, 2, 1, 0, 113_734, 7), (4_000, 2, 1, 2_096, 0, 7)]
    tracks, _ = _tracks(positions_frame([*room, (2_000, 2, 1, 0, 0, 7)]), {2: "npc"})
    assert [t.t_ms for t in tracks] == [[1_000, 3_000, 4_000]]  # one axis at 0 is a place like any other


def test_an_npc_numbered_on_only_some_rows_is_one_unit():
    # Its casts carry no instance and the hits it takes do; a second NPC is never numbered, and a player never is.
    rows = [(1_000, 2, None, 5, 5, 7), (2_000, 2, 1, 5, 5, 7), (3_000, 2, None, 5, 5, 7), (1_500, 2, 2, 5, 5, 7)]
    rows += [(1_000, 3, None, 5, 5, 7), (1_000, 1, None, 5, 5, 7)]
    positions = positions_frame(rows)
    kinds = {1: "player", 2: "npc", 3: "npc"}
    numbered = numbered_npcs(positions, {2, 3})
    assert numbered == [2]
    tracks, _ = _tracks(number_npcs(positions, numbered, "actor_id", "instance"), kinds)
    assert [(t.actor_id, t.instance, t.t_ms) for t in tracks] == [
        (1, None, [1_000]),
        (2, 1, [1_000, 2_000, 3_000]),
        (2, 2, [1_500]),
        (3, None, [1_000]),
    ]


def _debuff_events(rows: list[tuple]) -> pl.DataFrame:
    return events_frame(
        [
            {"t_ms": t, "data_type": "Debuffs", "type": kind, "target_id": tgt, "ability_id": ab, "stack": st}
            for t, kind, tgt, ab, st in rows
        ]
    )


def test_debuff_intervals_with_stacks_open_ends_and_removals_before_the_pull():
    ev = _debuff_events(
        [
            (1000, "applydebuff", 1, 10, None),
            (2000, "applydebuffstack", 1, 10, 2),
            (3000, "applydebuffstack", 1, 10, 3),
            (4000, "removedebuff", 1, 10, None),
            (5000, "applydebuff", 1, 10, None),  # a second application
            (6000, "removedebuff", 2, 10, None),  # up before the pull
            (6000, "removedebuff", 2, 10, None),  # the log carries it twice
            (4500, "removedebuff", 1, 10, None),  # nothing open: not up since the pull began
            (7000, "applydebuff", 2, 11, None),  # never removed
            (800, "applydebuff", 1, 99, None),  # an ability no mechanic lists
            (900, "applydebuff", 50, 10, None),  # not a player
        ]
    )
    out = _debuffs(ev, {1, 2}, {10: "mech_a", 11: "mech_b"}, 9000, {}, recorded=True)
    assert sorted(out) == [1, 2]
    first, second = out[1]
    assert (first.ability_id, first.mechanic_id, first.start_ms, first.end_ms) == (10, "mech_a", 1000, 4000)
    assert [(s.t_ms, s.n) for s in first.stacks] == [(1000, 1), (2000, 2), (3000, 3)]
    assert (second.start_ms, second.end_ms) == (5000, 9000)
    before, open_ = out[2]
    assert (before.start_ms, before.end_ms) == (0, 6000)
    assert (open_.ability_id, open_.start_ms, open_.end_ms) == (11, 7000, 9000)


def test_debuff_stacks_fall_as_they_are_removed():
    ev = _debuff_events(
        [
            (1000, "applydebuff", 1, 10, None),
            (2000, "applydebuffstack", 1, 10, 4),
            (3000, "removedebuffstack", 1, 10, 2),
            (4000, "applydebuffstack", 1, 10, 3),
            (5000, "removedebuffstack", 1, 10, 1),
            (6000, "removedebuff", 1, 10, None),
            (500, "removedebuffstack", 2, 10, 2),  # nothing open: the removal still reads as up since the pull
            (800, "removedebuff", 2, 10, None),
        ]
    )
    out = _debuffs(ev, {1, 2}, {10: "mech_a"}, 9000, {}, recorded=True)
    [falling] = out[1]
    assert [(s.t_ms, s.n) for s in falling.stacks] == [(1000, 1), (2000, 4), (3000, 2), (4000, 3), (5000, 1)]
    [before] = out[2]
    assert (before.start_ms, before.end_ms) == (0, 800)


def test_npc_deaths_read_a_missing_instance_as_the_first_and_skip_players():
    events = events_frame(
        [
            {"t_ms": 30_000, "type": "death", "data_type": "Threat", "target_id": 11, "target_instance": 1},
            # The same actor dying again later is a second death; another instance has its own; a missing instance
            # is the first (WCL numbers instances only when several NPCs share an actor).
            {"t_ms": 70_000, "type": "death", "data_type": "Threat", "target_id": 11},
            {"t_ms": 40_000, "type": "death", "data_type": "Threat", "target_id": 11, "target_instance": 2},
            {"t_ms": 50_000, "type": "death", "data_type": "Deaths", "target_id": 3},  # a player
            {"t_ms": 20_000, "type": "damage", "data_type": "DamageTaken", "target_id": 11, "target_instance": 1},
        ]
    )
    assert npc_deaths(events, {11}) == {(11, 1): [30_000, 70_000], (11, 2): [40_000]}
    assert npc_deaths(events, set()) == {}


def test_a_late_hit_on_a_unit_that_just_died_is_no_sample_of_it():
    def death(t: int, target: int, instance: int | None) -> dict:
        return {"t_ms": t, "type": "death", "data_type": "Threat", "target_id": target, "target_instance": instance}

    events = events_frame([death(5_000, 2, None), death(6_000, 1, None)])
    rows = [(4_000, 2, 1, 5, 5, 7), (5_000, 2, 1, 5, 5, 7), (5_300, 2, 1, 5, 5, 7)]  # the last is a late hit
    rows += [(5_001 + DEATH_ECHO_MS, 2, 1, 5, 5, 7)]  # alive again
    rows += [(5_300, 2, 2, 5, 5, 7)]  # another instance, still alive
    rows += [(5_900, 1, None, 5, 5, 7), (6_200, 1, None, 5, 5, 7)]  # a player
    kept = drop_death_echoes(positions_frame(rows), events, {2})
    assert kept.columns == list(POSITION_SCHEMA)
    assert kept.select("t_ms", "actor_id", "instance").rows() == [
        (4_000, 2, 1),
        (5_000, 2, 1),
        (5_001 + DEATH_ECHO_MS, 2, 1),
        (5_300, 2, 2),
        (5_900, 1, None),
    ]


def test_an_npc_that_leaves_is_gone_when_the_log_last_has_it():
    end = 60_000
    sampled = {
        (2, 1): 10_000,
        (2, 2): 10_000,
        (2, 3): 10_000,
        (2, 4): 10_000,
        (2, 5): end - QUIET_MS + 1,
        (3, None): 10_000,
    }
    tracks, _ = _tracks(
        positions_frame(
            [(t, actor, inst, 5, 5, 7) for (actor, inst), t in sampled.items()] + [(10_000, 1, None, 5, 5, 7)]
        ),
        {1: "player", 2: "npc", 3: "npc"},
    )
    events = events_frame(
        [
            # Instance 1: a floor effect of its own goes on hitting, which says nothing of it.
            {"t_ms": 30_000, "type": "damage", "source_id": 2, "source_instance": 1, "target_id": 1},
            # Instance 2: its debuff is still on a player; instance 3: a player casts at it.
            {"t_ms": 18_000, "type": "removedebuff", "source_id": 2, "source_instance": 2, "target_id": 1},
            {"t_ms": 12_000, "type": "cast", "source_id": 1, "target_id": 2, "target_instance": 3},
            # The boss only ever deals damage.
            {"t_ms": 40_000, "type": "damage", "source_id": 3, "target_id": 1},
        ]
    )
    gone = npc_departures(events, tracks, {2, 3}, {3}, {(2, 4): [10_000]}, end)
    # Instance 4 died, and instance 5 was there near the end.
    assert gone == {(2, 1): 10_000, (2, 2): 18_000, (2, 3): 12_000, (3, 1): 40_000}


def test_no_encounter_file_means_no_debuffs():
    ev = _debuff_events([(1000, "applydebuff", 1, 10, None)])
    assert _debuffs(ev, {1}, {}, 5000, {}, recorded=True) == {}


# ===========================================================================
# The route on the synthetic report
# ===========================================================================


def test_synth_positions_are_world_yards_on_the_synthetic_floor(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    assert body.pull_key == "SYNTH01:1"
    assert body.positions_hash == synth_dataset.store.positions_hash("SYNTH01:1")
    assert body.uimap_ids == [SYNTH_MAP]
    by_name = {a.name: a for a in body.actors}
    assert {"Tankyboi", "Healz", "Alphadps", "Betadps", "Gammadps", "Synthetic Boss"} <= set(by_name)
    assert by_name["Tankyboi"].kind == "player" and by_name["Tankyboi"].class_name == "Warrior"
    assert by_name["Synthetic Boss"].kind == "npc" and by_name["Synthetic Boss"].class_name is None
    assert "Fido" not in by_name  # pets are left out
    tracks = {t.actor_id: t for t in body.tracks}
    for t in tracks.values():
        n = len(t.t_ms)
        assert n == len(t.x) == len(t.y) == len(t.uimap_id) > 0
        assert t.t_ms == sorted(t.t_ms)
        assert all(990 < v < 1_050 for v in t.x) and all(490 < v < 550 for v in t.y)  # world yards, not WCL units
        assert set(t.uimap_id) == {SYNTH_MAP}
    tank = tracks[by_name["Tankyboi"].id]
    assert all(b - a >= TRACK_THIN_MS for a, b in zip(tank.t_ms, tank.t_ms[1:], strict=False))
    boss = tracks[by_name["Synthetic Boss"].id]
    # Placed by every hit it takes (each 500 ms) and its own casts, thinned like a player.
    assert len(boss.t_ms) > 100
    assert all(b - a >= TRACK_THIN_MS for a, b in zip(boss.t_ms, boss.t_ms[1:], strict=False))


def test_the_boss_is_flagged_and_npcs_carry_their_recorded_deaths(synth_dataset):
    wipe = {a.name: a for a in parsed(synth_dataset.client, "SYNTH01", 1).actors}
    kill = {a.name: a for a in parsed(synth_dataset.client, "SYNTH01", 2).actors}
    assert wipe["Synthetic Boss"].boss and not wipe["Synthetic Add"].boss and not wipe["Tankyboi"].boss
    # An NPC carries its game ID, which the portraits are listed by.
    assert wipe["Synthetic Boss"].game_id is not None and wipe["Tankyboi"].game_id is None
    # NPC deaths come from Threat: the add's at 30 s, and the boss's at the kill's last millisecond.
    assert wipe["Synthetic Add"].death_ms == [30_000] and wipe["Synthetic Boss"].death_ms == []
    assert kill["Synthetic Add"].death_ms == [30_000] and kill["Synthetic Boss"].death_ms == [79_999]
    assert all(a.death_ms == [] for a in wipe.values() if a.kind == "player")  # Alphadps died: the timeline has it


def test_each_synthetic_npc_is_one_unit(synth_dataset):
    # The add's own casts carry no instance; its death and the hits it takes name instance 1.
    for fight in (1, 2):
        body = parsed(synth_dataset.client, "SYNTH01", fight)
        assert sorted(a.name for a in body.actors if a.kind == "npc") == ["Synthetic Add", "Synthetic Boss"]
        units = [(h.actor_id, h.instance) for h in body.health]
        assert len(units) == len(set(units))


def test_a_player_has_no_samples_after_dying(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    alpha = next(a for a in body.actors if a.name == "Alphadps")
    track = next(t for t in body.tracks if t.actor_id == alpha.id)
    assert max(track.t_ms) <= 8_000  # Alphadps dies at 8 s in fight 1


def test_synth_health_is_at_most_once_a_second(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    assert body.health
    for h in body.health:
        assert len(h.t_ms) == len(h.pct)
        assert all(0 <= p <= 100 for p in h.pct)
        assert len({t // 1000 for t in h.t_ms}) == len(h.t_ms)


def test_synth_debuffs_are_the_encounter_files_curse_only(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    tank = next(a for a in body.actors if a.name == "Tankyboi")
    [player] = body.debuffs
    assert player.actor_id == tank.id
    [curse] = player.intervals
    assert (curse.ability_id, curse.mechanic_id, curse.start_ms, curse.end_ms) == (900601, "curse", 14_000, 30_000)
    assert [s.n for s in curse.stacks] == [1]
    assert (curse.outcome, curse.reapplied_ms) == ("dispelled", None)
    # The flask every player has up, Battle Cry and the add's shield are auras outside the file.


def _curse_end(ds) -> tuple[str, str]:
    """How fight 1's one encounter debuff ended, and the answer's ETag."""
    [player] = parsed(ds.client, "SYNTH01", 1).debuffs
    [curse] = player.intervals
    return curse.outcome, get(ds.client, "SYNTH01", 1).headers["etag"]


def _without_the_dispel(ds) -> None:
    """Fight 1 as if nobody had dispelled the curse, which lasts 16 s by its encounter file."""
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]
    events, positions = ds.store.events(pull.pull_key), ds.store.positions(pull.pull_key)
    ds.store.write_pull(pull, events.filter(pl.col("type") != "dispel"), "no-dispel", [], positions)
    _lasting(ds, 16)


def _lasting(ds, seconds: int, dispellable: bool = True) -> None:
    """The synthetic boss's file with its curse lasting ``seconds``."""
    data = yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))
    [curse] = [m for m in data["mechanics"] if m["id"] == "curse"]
    curse["replay"] = {"debuffs": [{"ability_id": 900601, "lasts_s": seconds, "dispellable": dispellable}]}
    install_synth_encounter(ds.enc_root, yaml.safe_dump(data, sort_keys=False))


def test_how_a_debuff_ended_follows_the_file_and_the_etag_follows_both(tmp_path):
    ds = build_synth(tmp_path)
    _without_the_dispel(ds)
    said = [_curse_end(ds)]
    _lasting(ds, 16, dispellable=False)
    said.append(_curse_end(ds))
    _lasting(ds, 30)
    said.append(_curse_end(ds))
    assert [outcome for outcome, _ in said] == ["not_dispelled", "ran_out", "early"]
    assert len({etag for _, etag in said}) == 3


@pytest.mark.parametrize("stream", ["Debuffs", "Dispels", "Deaths"])
def test_nobody_is_blamed_when_rows_are_missing(tmp_path, stream):
    ds = build_synth(tmp_path)
    _without_the_dispel(ds)
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]
    events, positions = ds.store.events(pull.pull_key), ds.store.positions(pull.pull_key)
    outcome, whole = _curse_end(ds)
    assert outcome == "not_dispelled"

    ds.store.write_pull(pull, events, "no-dispel", [stream], positions)  # cut short
    outcome, cut = _curse_end(ds)
    assert outcome == "unknown" and cut != whole

    ds.store.write_pull(pull, events, "no-dispel", [], positions)  # never asked for
    others = [ManifestEntry(data_type=s) for s in ("Debuffs", "Dispels", "Deaths") if s != stream]
    ds.ctx.raw.write_manifest("SYNTH01", 1, FetchManifest(specs=others))
    outcome, unasked = _curse_end(ds)
    assert outcome == "unknown" and unasked != whole


def test_roles_come_from_each_players_spec(synth_dataset, monkeypatch):
    # SYNTH01's spec IDs are synthetic (9001+), so the shipped registry lists none of them: every role is null.
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    assert {a.role for a in body.actors} == {None}
    spec = {"class": "Warrior", "spec": "Protection"}
    roles = SpecRoles(
        by_id={
            9001: Spec.model_validate({**spec, "role": "tank"}),
            9002: Spec.model_validate({**spec, "role": "healer"}),
        },
        digest="test",
    )
    etag = get(synth_dataset.client, "SYNTH01", 1).headers["etag"]
    monkeypatch.setattr(synth_dataset.client.app.state, "spec_roles", roles)
    resp = get(synth_dataset.client, "SYNTH01", 1, **{"if-none-match": etag})
    assert resp.status_code == 200  # the registry is part of the ETag
    by_name = {a.name: a for a in PullPositions.model_validate(resp.json()).actors}
    assert by_name["Tankyboi"].role == "tank"
    assert by_name["Healz"].role == "healer"
    assert by_name["Alphadps"].role is None  # 9003: not in this registry
    assert by_name["Synthetic Boss"].role is None


def test_responses_are_gzipped_when_accepted_and_revalidate_by_etag(synth_dataset):
    client = synth_dataset.client
    plain = get(client, "SYNTH01", 1, **{"accept-encoding": "identity"})
    assert "content-encoding" not in plain.headers
    zipped = get(client, "SYNTH01", 1, **{"accept-encoding": "gzip"})
    assert zipped.headers["content-encoding"] == "gzip"
    assert zipped.json() == plain.json()
    assert zipped.headers["vary"] == "Accept-Encoding"
    etag = zipped.headers["etag"]
    assert etag.startswith(f'"{synth_dataset.store.positions_hash("SYNTH01:1")}')
    assert zipped.headers["cache-control"] == "private, no-cache"
    again = get(client, "SYNTH01", 1, **{"if-none-match": etag})
    assert (again.status_code, again.content) == (304, b"")
    assert get(client, "SYNTH01", 1, **{"if-none-match": '"other"'}).status_code == 200


def test_a_pull_stored_before_positions_answers_positions_unavailable(tmp_path):
    ds = build_synth(tmp_path)
    store = ds.store
    pull = next(p for p in store.pulls("SYNTH01") if p.fight_id == 2)
    store.write_pull(pull, store.events(pull.pull_key), store.events_hash(pull.pull_key), [], None)
    assert store.positions_hash(pull.pull_key) is None
    resp = get(ds.client, "SYNTH01", 2)
    assert resp.status_code == 404
    assert resp.json()["code"] == "positions_unavailable"
    assert get(ds.client, "SYNTH01", 1).status_code == 200  # the other pull is unaffected


def test_unknown_pull_and_report(synth_dataset):
    resp = get(synth_dataset.client, "SYNTH01", 99)
    assert (resp.status_code, resp.json()["code"]) == (404, "pull_not_found")
    resp = get(synth_dataset.client, "NOSUCHREPORT", 1)
    assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")


# ===========================================================================
# The route on a recorded report
# ===========================================================================


def test_recorded_pull_debuffs_are_only_the_encounter_files(real_dataset):
    code, fight = LONGEST_RECORDED
    store = real_dataset.store
    pull = next(p for p in store.pulls(code) if p.fight_id == fight)
    enc = load_encounter_view(pull.encounter_id, pull.difficulty)
    assert enc is not None
    mechanic_of = {a: m.id for m in enc.mechanics for a in m.ability_ids}

    body = parsed(real_dataset.client, code, fight)
    intervals = [(p.actor_id, i) for p in body.debuffs for i in p.intervals]
    assert intervals
    players = {a.id for a in body.actors if a.kind == "player"}
    for actor_id, i in intervals:
        assert actor_id in players
        assert mechanic_of[i.ability_id] == i.mechanic_id
        assert 0 <= i.start_ms <= i.end_ms <= pull.duration_ms
        assert i.stacks
    # Teeth: the pull has other debuffs on players, and none of them appears.
    on_players = store.events(pull.pull_key, types=["applydebuff"]).filter(pl.col("target_id").is_in(list(players)))
    outside = set(on_players["ability_id"].to_list()) - set(mechanic_of)
    assert outside
    assert not outside & {i.ability_id for _, i in intervals}
    pairs = {(t, a) for t, a in on_players.select("target_id", "ability_id").iter_rows() if a in mechanic_of}
    assert pairs <= {(actor, i.ability_id) for actor, i in intervals}  # every encounter debuff applied is there


def test_recorded_pull_players_have_their_specs_roles(real_dataset):
    code, fight = LONGEST_RECORDED
    body = parsed(real_dataset.client, code, fight)
    players = [a for a in body.actors if a.kind == "player"]
    roles = [a.role for a in players]
    assert roles.count("tank") == 2  # a Heroic raid's two tanks
    assert 2 <= roles.count("healer") <= 6
    assert roles.count("damage") > roles.count("healer")
    assert all(a.role is None for a in body.actors if a.kind == "npc")


def test_recorded_pull_tracks_health_and_floors(real_dataset):
    code, fight = LONGEST_RECORDED
    body = parsed(real_dataset.client, code, fight)
    positions = real_dataset.store.positions(f"{code}:{fight}")
    npcs = {a.id for a in body.actors if a.kind == "npc"}
    positions = number_npcs(positions, numbered_npcs(positions, npcs), "actor_id", "instance")
    assert set(body.uimap_ids) <= set(positions["map_id"].drop_nulls().unique().to_list()) - {0}
    kinds = {a.id: a.kind for a in body.actors}
    for t in body.tracks:
        assert 0 not in t.uimap_id
        assert all(
            b - a >= TRACK_THIN_MS or m1 != m2
            for a, b, m1, m2 in zip(t.t_ms, t.t_ms[1:], t.uimap_id, t.uimap_id[1:], strict=False)
        )
    # Every NPC unit with a raw sample keeps a track, starting at its first sample.
    npc_ids = {i for i, k in kinds.items() if k == "npc"}
    raw_npc = positions.filter(pl.col("actor_id").is_in(list(npc_ids)) & (pl.col("map_id").fill_null(0) > 0))
    first = {
        (actor, instance): t
        for actor, instance, t in raw_npc.group_by("actor_id", "instance").agg(pl.col("t_ms").min()).iter_rows()
    }
    assert {(t.actor_id, t.instance): t.t_ms[0] for t in body.tracks if t.actor_id in npc_ids} == first


def test_the_longest_recorded_pull_is_under_a_megabyte_compressed(real_dataset):
    code, fight = LONGEST_RECORDED
    resp = get(real_dataset.client, code, fight, **{"accept-encoding": "gzip"})
    assert resp.status_code == 200
    assert int(resp.headers["content-length"]) < 1_000_000
