"""
tests/unit/api/test_scene_route.py

``GET /v1/reports/{code}/pulls/{fight}/scene`` and its ``/casts`` on the synthetic report and the recorded ones: their
units against the positions route's, a recorded cast for each ending, recorded grips, dispels and raid bursts, that a
player's casts never hold an aura, a made-up boss described by its encounter file alone, their caching, and that nothing
in a review depends on them. The rules on made-up rows are in ``tests/unit/encounter/scene/``.
"""

from __future__ import annotations

import ast
from pathlib import Path
from urllib.parse import quote

import polars as pl
import pytest
import yaml
from helpers.api.datasets import MULTI_GROUP_REPORT, build_synth
from helpers.encounter.made_up_scene import aura, boss_cast, boss_file, hit, mechanic
from helpers.encounter.synth import SYNTH_ENCOUNTER_ID, install_synth_encounter

import khadbot.api.scene
import khadbot.encounter
from khadbot.api.schemas import PlayerCasts, PullPositions, PullScene
from khadbot.encounter.config_files import (
    ReplayUtility,
    encfile_hash,
    load_encounter_view,
    load_replay_utility,
    load_replay_view,
    pull_day,
)
from khadbot.encounter.models import FetchManifest, ManifestEntry
from khadbot.encounter.scene import build
from khadbot.encounter.store import (
    EVENT_SCHEMA,
    FACING_SCHEMA,
    POSITION_SCHEMA,
    REPLAY_AURA_KINDS,
    REPLAY_AURA_SCHEMA,
)

LONGEST_RECORDED = (MULTI_GROUP_REPORT, 15)  # Heroic Ula'tek, 618 s
EVERY_ENDING = ("trMgApZCVYkv3jdq", 11)
GRIPS = ("trMgApZCVYkv3jdq", 18)  # a Rescue and two Death Grips on an add


def get(client, code: str, fight: int, **headers):
    return client.get(f"/v1/reports/{code}/pulls/{fight}/scene", headers=headers)


def parsed(client, code: str, fight: int) -> PullScene:
    resp = get(client, code, fight)
    assert resp.status_code == 200, resp.text
    return PullScene.model_validate(resp.json())


def get_casts(client, code: str, fight: int, player: object, **headers):
    return client.get(f"/v1/reports/{code}/pulls/{fight}/scene/casts", params={"player": player}, headers=headers)


def etag_of(client, code: str = "SYNTH01", fight: int = 1) -> str:
    return get(client, code, fight).headers["etag"]


# ===========================================================================
# The scene
# ===========================================================================


def test_synth_casts(synth_dataset):
    body = parsed(synth_dataset.client, "SYNTH01", 1)
    assert (body.pull_key, body.unplaced_units) == ("SYNTH01:1", [])
    # The recording was made without the replay's own requests.
    assert [(g.section, g.reason) for g in body.gaps] == [("enemy_control", "not_recorded")]
    bolts = [c for c in body.casts if c.ability_id == 900401]
    # The add's first bolt is kicked, its second lands on the healer.
    assert [(c.start_ms, c.ended, c.end_ms, c.length_ms) for c in bolts] == [
        (10_000, "kicked", 11_970, 2_000),
        (30_000, "finished", 32_000, 2_000),
    ]
    actors = {a.name: a.actor_id for a in synth_dataset.store.actors("SYNTH01")}
    assert bolts[0].kick is not None and bolts[0].kick.player_id == actors["Betadps"]
    assert bolts[1].hit == [actors["Healz"]]


def test_a_casts_ref_resolves_to_its_start(synth_dataset):
    cast = parsed(synth_dataset.client, "SYNTH01", 1).casts[0]
    resp = synth_dataset.client.get("/v1/evidence/" + quote(cast.event_ref, safe=""))
    assert resp.status_code == 200, resp.text


def test_a_bursts_ref_resolves_to_its_first_hit(real_dataset):
    burst = parsed(real_dataset.client, *EVERY_ENDING).bursts[0]
    resp = real_dataset.client.get("/v1/evidence/" + quote(burst.event_ref, safe=""))
    assert resp.status_code == 200, resp.text


def test_every_unit_is_the_positions_routes_or_named_as_unplaced(real_dataset):
    unplaced = 0
    for code in real_dataset.store.reports():
        for pull in real_dataset.store.pulls(code):
            body = parsed(real_dataset.client, code, pull.fight_id)
            resp = real_dataset.client.get(f"/v1/reports/{code}/pulls/{pull.fight_id}/positions")
            actors = PullPositions.model_validate(resp.json()).actors
            placed = {(a.id, a.instance) for a in actors}
            named = {(u.actor_id, u.instance) for u in body.unplaced_units}
            units = {(u.actor_id, u.instance) for c in body.casts for u in (c.caster, c.target) if u is not None}
            units |= {(e.target.actor_id, e.target.instance) for e in [*body.grips, *body.utility] if e.target}
            others = [k.caster for k in body.kicks] + [h.boss for h in body.holds] + [s.unit for s in body.shields]
            units |= {(u.actor_id, u.instance) for u in others}
            units |= {(u.actor_id, u.instance) for b in body.bursts for u in b.sources}
            assert units <= placed | named
            assert not named & placed
            assert named <= units  # only the ones an event names
            players = {a.id for a in actors if a.kind == "player"}
            assert {p for c in [*body.casts, *body.bursts] for p in c.hit} <= players
            assert {c.kick.player_id for c in body.casts if c.kick} <= players
            unplaced += len(named)
    assert unplaced  # the recordings do hold such NPCs


def test_each_ending_on_a_recorded_pull(real_dataset):
    code, fight = EVERY_ENDING
    pull_ms = next(p.duration_ms for p in real_dataset.store.pulls(code) if p.fight_id == fight)
    casts = {c.start_ms: c for c in parsed(real_dataset.client, code, fight).casts if c.start_ms != 242_806}
    names = real_dataset.store.abilities(code)

    finished = casts[10_018]
    assert (names[finished.ability_id], finished.ended, finished.length_ms) == ("Mother's Wrath", "finished", 5_017)
    assert finished.target is not None and finished.hit == [finished.target.actor_id]

    kicked = casts[178_452]
    assert (names[kicked.ability_id], kicked.ended, kicked.end_ms) == ("Malice", "kicked", 179_240)
    assert kicked.kick is not None and (kicked.kick.t_ms, kicked.kick.ability_id) == (179_240, 47_528)
    assert (kicked.target, kicked.length_ms) == (None, None)  # no Malice finished in this pull

    died = casts[218_391]
    assert (names[died.ability_id], died.ended, died.end_ms) == ("Writhing Gestation", "caster_died", 218_953)
    assert died.length_ms == 3_005  # from the ones that finished

    unfinished = casts[164_132]
    assert (names[unfinished.ability_id], unfinished.ended, unfinished.end_ms) == ("Hatching Doom", "not_logged", None)

    running = [c for c in parsed(real_dataset.client, code, fight).casts if c.start_ms == 242_806]
    assert [(c.ended, c.end_ms) for c in running] == [("pull_ended", pull_ms)] * 2


def test_every_start_in_the_log_is_one_cast(real_dataset):
    code, fight = LONGEST_RECORDED
    begins = real_dataset.store.events(f"{code}:{fight}", types=["begincast"]).filter(
        (pl.col("data_type").cast(pl.Utf8) == "Casts") & ~pl.col("source_friendly")
    )
    assert begins.height > 50
    assert [c.start_ms for c in parsed(real_dataset.client, code, fight).casts] == begins.sort("seq")["t_ms"].to_list()


DESPERATE_THRASH, WATER_JET = 1305709, 1281951


def test_recorded_frontals_have_the_aims_their_boss_files_say(real_dataset):
    code, fight = LONGEST_RECORDED
    body = parsed(real_dataset.client, code, fight)
    thrashes = [c for c in body.casts if c.ability_id == DESPERATE_THRASH and c.ended == "finished"]
    aims = {a.cast_ref: a for a in body.aims}
    assert len(thrashes) == 4 and set(aims) <= {c.event_ref for c in thrashes}
    assert len(aims) >= 3
    for cast in thrashes:
        if (aim := aims.get(cast.event_ref)) is not None:
            assert (aim.start_ms, aim.settled_from_ms, aim.end_ms) == (cast.start_ms, cast.end_ms, cast.end_ms)
            assert aim.known_by == "melee_target" and aim.player_id in cast.hit

    # Mythic Nymrissa: a frontal whose file gives no aim.
    body = parsed(real_dataset.client, MULTI_GROUP_REPORT, 23)
    assert WATER_JET in body.mechanics.frontals and body.mechanics.frontals[WATER_JET].aim is None
    assert WATER_JET in {c.ability_id for c in body.casts}
    assert (body.aims, [g for g in body.gaps if g.section == "aims"]) == ([], [])


def test_recorded_grips(real_dataset):
    code, fight = GRIPS
    names = real_dataset.store.abilities(code)
    rescue, *death_grips = parsed(real_dataset.client, code, fight).grips
    assert (names[rescue.ability_id], rescue.t_ms, rescue.distance_yd) == ("Rescue", 224_265, 29.6)
    assert rescue.from_spot is not None and rescue.to_spot is not None
    assert rescue.landed_ms is not None and rescue.t_ms < rescue.landed_ms <= rescue.t_ms + 2_500
    assert (rescue.from_spot.x, rescue.from_spot.y, rescue.to_spot.x, rescue.to_spot.y) == (1624.4, 75.7, 1603.5, 96.6)
    assert [(names[g.ability_id], g.t_ms) for g in death_grips] == [("Death Grip", 383_402), ("Death Grip", 385_945)]
    assert all(g.from_spot is not None and g.to_spot is None for g in death_grips)  # an add's landing is never read
    assert [g.landed_ms for g in death_grips] == [None, None]


def test_every_recorded_dispel_of_a_player_is_in_the_scene(real_dataset):
    code, fight = GRIPS
    pull = next(p for p in real_dataset.store.pulls(code) if p.fight_id == fight)
    rows = real_dataset.store.events(pull.pull_key, types=["dispel"]).filter(
        pl.col("target_id").is_in(pull.friendly_player_ids)
    )
    body = parsed(real_dataset.client, code, fight)
    removed = [r for d in body.dispels for r in d.removed]
    assert rows.height == len(removed) > 0
    assert [(r.player_id, r.aura_id) for r in removed] == rows.sort("seq").select(
        "target_id", "extra_ability_id"
    ).rows()
    resp = real_dataset.client.get("/v1/evidence/" + quote(removed[0].event_ref, safe=""))
    assert resp.status_code == 200, resp.text


def test_recorded_placed_spells(real_dataset):
    code, fight = LONGEST_RECORDED
    names = real_dataset.store.abilities(code)
    [pull] = [p for p in real_dataset.store.pulls(code) if p.fight_id == fight]
    spells = {(names[s.ability_id], s.t_ms): s for s in parsed(real_dataset.client, code, fight).placed}

    zephyr = spells["Zephyr", 175_696]
    [spot] = zephyr.spots
    assert (spot.found, zephyr.radius_yd, zephyr.end_ms) == ("caster", 20, None)
    assert (spot.at.x, spot.at.y) == (1556.5, -83.5)
    assert zephyr.reached and set(zephyr.reached) <= set(pull.friendly_player_ids)

    # The recording was made before Spirit Link's buff was fetched, so nothing says where the totem stood, and its
    # caster's place is not served instead.
    moved = spells["Spirit Link Totem", 377_653]
    assert (moved.spots, moved.place) == ([], "unknown")
    assert (moved.radius_yd, moved.reached, moved.end_ms) == (None, None, 383_653)

    resp = real_dataset.client.get("/v1/evidence/" + quote(moved.event_ref, safe=""))
    assert resp.status_code == 200, resp.text


def test_a_players_casts_hold_only_their_casts_and_never_an_aura(real_dataset):
    code, fight = GRIPS
    pull = next(p for p in real_dataset.store.pulls(code) if p.fight_id == fight)
    events = real_dataset.store.events(pull.pull_key)
    cast_rows = {
        r["seq"]: r
        for r in events.filter(pl.col("data_type").cast(pl.Utf8) == "Casts")
        .select("seq", "source_id", "ability_id")
        .iter_rows(named=True)
    }
    positions = real_dataset.client.get(f"/v1/reports/{code}/pulls/{fight}/positions")
    placed = {(a.id, a.instance) for a in PullPositions.model_validate(positions.json()).actors}
    total = 0
    for player in pull.friendly_player_ids:
        body = PlayerCasts.model_validate(get_casts(real_dataset.client, code, fight, player).json())
        total += len(body.casts)
        for c in body.casts:
            row = cast_rows[int(c.event_ref.rsplit(":", 1)[1])]
            assert (row["source_id"], row["ability_id"]) == (player, c.ability_id)
        targets = {(c.target.actor_id, c.target.instance) for c in body.casts if c.target}
        assert targets <= placed | {(u.actor_id, u.instance) for u in body.unplaced_units}
    assert total > 1000


def test_a_players_casts_revalidate_and_differ_by_player(synth_dataset):
    client = synth_dataset.client
    one, two = get_casts(client, "SYNTH01", 1, 1), get_casts(client, "SYNTH01", 1, 2)
    assert one.status_code == two.status_code == 200
    assert one.headers["etag"] != two.headers["etag"]
    assert one.headers["cache-control"] == "private, no-cache"
    again = get_casts(client, "SYNTH01", 1, 1, **{"if-none-match": one.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")


@pytest.mark.parametrize(
    ("code", "fight", "player", "status", "error"),
    [
        ("SYNTH01", 1, 10, 400, "unknown_actor"),  # an NPC
        ("SYNTH01", 1, 999, 400, "unknown_actor"),
        ("SYNTH01", 1, "Healz", 422, "bad_request"),  # the player is named by actor ID
        ("SYNTH01", 99, 1, 404, "pull_not_found"),
        ("NOSUCHREPORT", 1, 1, 404, "report_not_found"),
    ],
)
def test_casts_of_an_unknown_player_pull_or_report(synth_dataset, code, fight, player, status, error):
    resp = get_casts(synth_dataset.client, code, fight, player)
    assert (resp.status_code, resp.json()["code"]) == (status, error)


def test_the_bursts_of_a_recorded_pull(real_dataset):
    code, fight = EVERY_ENDING
    names = real_dataset.store.abilities(code)
    bursts = {b.t_ms: b for b in parsed(real_dataset.client, code, fight).bursts}

    # Two adds, one hit each: the log names each add, and the scene its instance and place.
    coils = [b for b in bursts.values() if names[b.ability_id] == "Spectral Coils"]
    assert [(b.t_ms, b.source, b.sources[0].instance, len(b.hit), b.pulses) for b in coils[:2]] == [
        (27_681, "add", 1, 22, 1),
        (30_529, "add", 2, 22, 1),
    ]
    assert coils[0].at is not None and (coils[0].at.x, coils[0].at.y) == (1536.0, -44.4)

    # A boss that pulses the raid for two minutes is one burst, not one per pulse.
    vapors = bursts[1_021]
    assert (names[vapors.ability_id], vapors.source, vapors.pulses) == ("Necrotic Vapors", "boss", 117)
    assert vapors.until_ms == 117_011

    # The log names no NPC for this one, so nobody is named.
    vein = bursts[195_883]
    assert (names[vein.ability_id], vein.source, vein.sources, vein.at) == ("Blight Vein", "unknown", [], None)


def test_the_longest_recorded_pull_is_small(real_dataset):
    resp = get(real_dataset.client, *LONGEST_RECORDED, **{"accept-encoding": "gzip"})
    assert int(resp.headers["content-length"]) < 80_000


def test_recorded_kicks_holds_and_replay_facts(real_dataset):
    store = real_dataset.store
    kicks = holds = swaps = 0
    for code in store.reports():
        npcs = [a.actor_id for a in store.actors(code) if a.kind in ("npc", "boss")]
        for pull in store.pulls(code):
            body = parsed(real_dataset.client, code, pull.fight_id)
            # Every interrupt of an enemy in the pull's own rows is on one kick row, and only once.
            rows = store.events(pull.pull_key, types=["interrupt"]).sort("seq")
            rows = rows.filter(~pl.col("target_friendly") & pl.col("target_id").is_in(npcs))
            kicked = sorted((k.t_ms, r.ability_id, k.event_ref) for r in body.kicks for k in r.kickers)
            assert [(t, ability) for t, ability, _ in kicked] == sorted(rows.select("t_ms", "extra_ability_id").rows())
            assert len({ref for _, _, ref in kicked}) == len(kicked)
            assert all(bool(r.kickers) == (r.outcome == "kicked") for r in body.kicks)
            # A row for each cast that must be kicked or was, saying how the cast ended.
            listed = {r.event_ref: r for r in body.kicks}
            for c in body.casts:
                if not (c.must_kick or c.kick):
                    assert c.event_ref not in listed
                    continue
                row = listed[c.event_ref]
                ending = {"finished": "went_off", "caster_died": "caster_died"}.get(c.ended, "open")
                assert row.outcome == ("kicked" if c.kick else ending)
                assert (row.start_ms, row.end_ms) == (c.start_ms, c.kick.t_ms if c.kick else c.end_ms)
            # A boss attacks one player at a time.
            assert {h.player_id for h in body.holds} <= set(pull.friendly_player_ids)
            until: dict[tuple, int] = {}
            for h in body.holds:
                boss = (h.boss.actor_id, h.boss.instance)
                assert until.get(boss, 0) <= h.start_ms < h.end_ms
                # A swap takes the boss from another player, whose own hold on it had just run out.
                if h.swapped_from is not None:
                    assert h.swapped_from != h.player_id and h.start_ms - until[boss] <= 2000
                    swaps += 1
                until[boss] = h.end_ms
            # A catch has a cast whenever who held them is known, and a cast's catches are one player's.
            catches = [*body.control, *body.enemy_control]
            assert all((c.cast is None) == (c.by is None) for c in catches)
            assert len({(c.cast, c.by) for c in catches if c.cast is not None}) == len(
                {c.cast for c in catches} - {None}
            )
            # A shield said to end with its unit has that unit's death beside its end, as the positions route has it.
            drawn = real_dataset.client.get(f"/v1/reports/{code}/pulls/{pull.fight_id}/positions")
            actors = PullPositions.model_validate(drawn.json()).actors
            deaths = {(a.id, a.instance): a.death_ms or [] for a in actors}
            for s in body.shields:
                assert (s.ended_by_death is None) == (s.end_ms is None)
                died = deaths.get((s.unit.actor_id, s.unit.instance), [])
                if s.ended_by_death:
                    assert any(abs(t - s.end_ms) <= 500 for t in died) or not died
            # A vulnerable hit is a soak's only where one of its landings lists that hit.
            listed = {p.event_ref: s.event_ref for s in body.soaks for x in s.landings for p in x.players}
            assert [v.soak_ref for v in body.vulnerable] == [listed.get(v.event_ref) for v in body.vulnerable]
            day = pull_day(real_dataset.ctx.report_start_ms(code), pull.start_ms)
            assert body.mechanics == load_replay_view(pull.encounter_id, pull.difficulty, day=day)
            kicks += len(kicked)
            holds += len(body.holds)
    assert min(kicks, holds, swaps) > 0


# ===========================================================================
# A boss no code knows
# ===========================================================================

ORB_CAST, ORB, ORB_BURST, SLAM, SORE, MARK, MARK_TICK = range(990_001, 990_008)


def _new_boss() -> dict:
    """Orbs with a miss, a slam one player should take that leaves them vulnerable, and marks that clear at 6."""
    mark = {"ability_id": MARK, "lasts_s": 20, "merge": {"total": 6, "starts": [2, 4], "tick_id": MARK_TICK}}
    data = boss_file(
        mechanic("orbs", [ORB_CAST, ORB], replay={"soak": {"ability_id": ORB, "missed": "orb_burst"}}),
        mechanic("orb_burst", [ORB_BURST], kind="avoidable"),
        mechanic(
            "slam",
            [SLAM, SORE],
            replay={
                "soak": {"ability_id": SLAM, "shared": True, "max_players": 1},
                "debuffs": [{"ability_id": SORE, "worsens": [SLAM]}],
            },
        ),
        mechanic("marks", [MARK, MARK_TICK], kind="debuff", replay={"debuffs": [mark]}),
        encounter_id=SYNTH_ENCOUNTER_ID,
    )
    return as_synth_boss(data)


def as_synth_boss(data: dict) -> dict:
    """``data`` as SYNTH01's boss: its difficulty, and the name and zone the file's path is made of."""
    for entry in [*data["phases"], *data["mechanics"]]:
        entry["difficulties"] = ["mythic"]
    return {**data, "name": "Synthetic Boss", "zone": {"id": 9000, "name": "Synthetic Citadel"}}


def test_soaks_merges_and_vulnerable_hits_come_from_the_encounter_file_alone(tmp_path):
    ds = build_synth(tmp_path)
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]
    one, two, three, *_ = sorted(pull.friendly_player_ids)
    rows = [
        *(boss_cast(1_000, ORB_CAST), hit(2_000, one, ORB)),
        *(hit(3_000, p, ORB_BURST) for p in (one, two)),
        *(hit(4_000, one, SLAM), aura(4_000, one, SORE), hit(4_020, two, SLAM), hit(6_000, one, SLAM)),
        *(aura(7_000, one, MARK), aura(7_000, two, MARK), aura(7_000, three, MARK)),
        *(hit(8_000, one, MARK_TICK, 200), hit(8_000, two, MARK_TICK, 400), hit(8_000, three, MARK_TICK, 200)),
        *(aura(9_000, p, MARK, "removedebuff") for p in (one, two)),
    ]
    events = ds.store.events(pull.pull_key)
    blank = dict.fromkeys(events.columns)
    raid = {"source_friendly": False, "target_friendly": True}
    added = pl.DataFrame([{**blank, "seq": 0, **r, **raid} for r in rows], schema=events.schema)
    merged = pl.concat([events, added]).sort("t_ms", maintain_order=True)
    merged = merged.with_columns(pl.int_range(merged.height, dtype=events.schema["seq"]).alias("seq"))
    ds.store.write_pull(pull, merged, "with-the-new-boss", [], ds.store.positions(pull.pull_key))

    before = parsed(ds.client, "SYNTH01", 1)
    assert before.soaks == before.merges == before.vulnerable == []
    assert ds.enc_root is not None
    install_synth_encounter(ds.enc_root, yaml.safe_dump(_new_boss(), sort_keys=False))
    body = parsed(ds.client, "SYNTH01", 1)

    orbs, *slams = body.soaks
    assert (orbs.mechanic_id, orbs.start_ms, len(orbs.landings), len(orbs.missed)) == ("orbs", 1_000, 1, 1)
    landings = [landing for s in slams for landing in s.landings]
    assert [({p.player_id for p in x.players}, x.over_soaked) for x in landings] == [({one, two}, True), ({one}, False)]
    [again] = body.vulnerable
    assert (again.t_ms, again.player_id, again.aura_ability_id) == (6_000, one, SORE)
    assert again.soak_ref == slams[-1].event_ref
    [marks] = body.merges
    assert [(m.right, m.total, m.players, m.counts) for m in marks.merges] == [(True, 6, [one, two], [2, 4])]
    refs = [orbs.event_ref, orbs.missed[0].event_ref, again.event_ref, marks.merges[0].event_ref]
    for ref in refs:
        assert ds.client.get("/v1/evidence/" + quote(ref, safe="")).status_code == 200


def test_a_pull_from_before_a_hotfix_gets_the_value_of_its_day(tmp_path, monkeypatch):
    ds = build_synth(tmp_path)  # a night of November 2023
    assert ds.enc_root is not None

    def lasts(before: str) -> int | None:
        debuff = {"ability_id": MARK, "lasts_s": 12, "was": [{"before": before, "lasts_s": 16}]}
        boss = boss_file(mechanic("mark", [MARK], replay={"debuffs": [debuff]}), encounter_id=SYNTH_ENCOUNTER_ID)
        install_synth_encounter(ds.enc_root, yaml.safe_dump(as_synth_boss(boss), sort_keys=False))
        return parsed(ds.client, "SYNTH01", 1).mechanics.debuffs[MARK].lasts_ms

    assert lasts("2023-11-01") == 12_000
    assert lasts("2024-01-01") == 16_000
    # Once the report's metadata has expired, the read models still know the night.
    monkeypatch.setattr(ds.ctx.raw, "report_meta", lambda code: None)
    etag = etag_of(ds.client)
    assert lasts("2024-01-01") == 12_000  # neither knows it: as the game is now
    monkeypatch.setattr(ds.ctx.read_source, "start_ms", lambda code: 1_700_000_000_000)
    assert lasts("2024-01-01") == 16_000
    assert etag_of(ds.client) != etag


CONE_CASTS = CONE_FACED, CONE_NAMED, CONE_MELEE, CONE_MARKED = tuple(range(990_101, 990_105))
CONE_MARK = 990_105


def _boss_of_cones() -> dict:
    """One frontal for each way to know where one points."""
    how = {CONE_FACED: "facing", CONE_NAMED: "cast_target", CONE_MELEE: "melee_target"}
    how |= {CONE_MARKED: {"marked_by": CONE_MARK}}
    cones = [
        mechanic(
            f"cone_{i}", [i, CONE_MARK] if i == CONE_MARKED else [i], replay={"frontal": {"ability_id": i, "aim": a}}
        )
        for i, a in how.items()
    ]
    return as_synth_boss(boss_file(*cones, encounter_id=SYNTH_ENCOUNTER_ID))


def test_each_aim_comes_from_the_encounter_file_alone(tmp_path):
    ds = build_synth(tmp_path)
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]
    player = min(pull.friendly_player_ids)
    rows = [row for i in CONE_CASTS[:3] for row in (boss_cast(1_000, i, "begincast"), boss_cast(3_000, i))]
    rows[3]["target_id"] = player
    rows += [{**hit(500, player, 1), "data_type": "Threat", "type": "cast"}]
    rows += [aura(1_000, player, CONE_MARK), boss_cast(3_000, CONE_MARKED)]
    blank = dict.fromkeys(EVENT_SCHEMA)
    raid = {"source_friendly": False, "target_friendly": True}
    ordered = sorted(rows, key=lambda r: (r["t_ms"], r["ability_id"]))
    # One caster each: a unit casts one spell at a time.
    npcs = [a.actor_id for a in ds.store.actors("SYNTH01") if a.kind in ("npc", "boss") and a.actor_id > 0]
    for r in ordered:
        r["source_id"], r["source_instance"] = npcs[0], 1 + max(0, r["ability_id"] - CONE_FACED)
    swing = next(r for r in ordered if r["data_type"] == "Threat")
    swing["source_instance"] = 1 + CONE_MELEE - CONE_FACED
    events = pl.DataFrame([{**blank, "seq": i, **r, **raid} for i, r in enumerate(ordered)], schema=EVENT_SCHEMA)
    places = [(3_000, npcs[0], n, 0, 100, 7) for n in range(1, 6)] + [(3_000, player, None, 1_000, 100, 7)]
    positions = pl.DataFrame(places, schema=POSITION_SCHEMA, orient="row")
    faced = pl.DataFrame([(3_000, npcs[0], 1, -314)], schema=FACING_SCHEMA, orient="row")
    assert ds.enc_root is not None

    def loaded(facing: pl.DataFrame | None) -> PullScene:
        ds.store.write_pull(pull, events, "with-the-cones", [], positions, facing=facing)
        return parsed(ds.client, "SYNTH01", 1)

    assert loaded(faced).aims == []
    before = ds.enc_root / "none", encfile_hash(load_encounter_view(pull.encounter_id, pull.difficulty, ds.enc_root))
    assert before[1]
    install_synth_encounter(ds.enc_root, yaml.safe_dump(_boss_of_cones(), sort_keys=False))
    body = loaded(faced)
    assert {a.ability_id: a.known_by for a in body.aims} == {
        CONE_FACED: "facing",
        CONE_NAMED: "cast_target",
        CONE_MELEE: "melee_target",
        CONE_MARKED: "marked_player",
    }
    assert [a.ability_id for a in body.aims if a.cast_ref is None] == [CONE_MARKED]
    for aim in body.aims:
        assert ds.client.get("/v1/evidence/" + quote(aim.event_ref, safe="")).status_code == 200

    # Stored before facings were kept: the rest stand, and the scene says what it lacks.
    old = loaded(None)
    assert {a.ability_id for a in old.aims} == set(CONE_CASTS) - {CONE_FACED}
    assert [(g.reason, g.partial) for g in old.gaps if g.section == "aims"] == [("not_recorded", True)]


# ===========================================================================
# The route
# ===========================================================================


def test_responses_are_gzipped_when_accepted_and_revalidate_by_etag(synth_dataset):
    client = synth_dataset.client
    plain = get(client, "SYNTH01", 1, **{"accept-encoding": "identity"})
    zipped = get(client, "SYNTH01", 1, **{"accept-encoding": "gzip"})
    assert "content-encoding" not in plain.headers and zipped.headers["content-encoding"] == "gzip"
    assert zipped.json() == plain.json()
    assert zipped.headers["cache-control"] == "private, no-cache"
    again = get(client, "SYNTH01", 1, **{"if-none-match": zipped.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")


def test_the_etag_changes_with_a_sections_version(synth_dataset, monkeypatch):
    before = etag_of(synth_dataset.client)
    monkeypatch.setitem(build._VERSIONS, "casts", 999)
    assert etag_of(synth_dataset.client) != before


def test_the_etag_changes_with_the_spell_lists(synth_dataset, monkeypatch):
    seen = [etag_of(synth_dataset.client)]
    shipped = load_replay_utility()
    changed = ReplayUtility(grips=shipped.grips[1:], announce=shipped.announce, control=shipped.control)
    monkeypatch.setattr(khadbot.api.scene, "load_replay_utility", lambda: changed)
    seen.append(etag_of(synth_dataset.client))
    defensive, offensive, utility = synth_dataset.ctx.data.cooldown_registries()
    fewer = defensive.model_copy(update={"cooldowns": defensive.cooldowns[1:]})
    monkeypatch.setattr(synth_dataset.ctx.data, "cooldown_registries", lambda _=None: (fewer, offensive, utility))
    seen.append(etag_of(synth_dataset.client))
    assert len(set(seen)) == len(seen)


def test_the_etag_changes_with_the_events_the_positions_and_what_was_cut_short(tmp_path):
    ds = build_synth(tmp_path)
    store, key = ds.store, "SYNTH01:1"
    seen = [etag_of(ds.client)]
    [pull] = [p for p in store.pulls("SYNTH01") if p.pull_key == key]
    events, positions = store.events(key), store.positions(key)

    store.write_pull(pull, events.head(events.height - 1), "other-events", [], positions)
    seen.append(etag_of(ds.client))
    store.write_pull(pull, events, "other-events", [], positions.head(10))
    seen.append(etag_of(ds.client))
    store.write_pull(pull, events, "other-events", ["Interrupts"], positions.head(10))
    seen.append(etag_of(ds.client))
    assert len(set(seen)) == len(seen)


def test_the_etag_changes_with_the_facings_and_each_aura_table(tmp_path):
    ds = build_synth(tmp_path)
    store, key = ds.store, "SYNTH01:1"
    store.set_facing(key, pl.DataFrame(schema=FACING_SCHEMA))
    seen = [etag_of(ds.client)]
    [boss] = [a.actor_id for a in store.actors("SYNTH01") if a.kind == "boss"]
    store.set_facing(key, pl.DataFrame([(0, boss, 1, -314)], schema=FACING_SCHEMA, orient="row"))
    seen.append(etag_of(ds.client))
    assert "enemy_control" in {g.section for g in parsed(ds.client, "SYNTH01", 1).gaps}
    for kind in REPLAY_AURA_KINDS:
        store.write_replay_auras(key, kind, pl.DataFrame(schema=REPLAY_AURA_SCHEMA))
        seen.append(etag_of(ds.client))
    assert "enemy_control" not in {g.section for g in parsed(ds.client, "SYNTH01", 1).gaps}  # asked for, and none
    stun = pl.DataFrame([(5, "applydebuff", 1, 1, None, boss, None)], schema=REPLAY_AURA_SCHEMA, orient="row")
    store.write_replay_auras(key, "control", stun)
    seen.append(etag_of(ds.client))
    assert len(set(seen)) == len(seen)


def test_the_etag_changes_with_the_fields_no_reviews_key_covers(tmp_path):
    """A mechanic's ``fix`` stands for every field left out of ``encfile_hash``: the ETag hashes the whole file."""
    ds = build_synth(tmp_path)
    [pull] = [p for p in ds.store.pulls("SYNTH01") if p.fight_id == 1]

    def review_hash() -> str:
        return encfile_hash(load_encounter_view(pull.encounter_id, pull.difficulty, ds.enc_root))

    before = etag_of(ds.client), review_hash()
    assert ds.enc_root is not None
    [file] = [p for p in ds.enc_root.rglob("*.yaml") if "mechanics:" in p.read_text(encoding="utf-8")]
    file.write_text(
        file.read_text(encoding="utf-8").replace("    kind:", "    fix: Move.\n    kind:", 1), encoding="utf-8"
    )
    assert etag_of(ds.client) != before[0]
    assert review_hash() == before[1]


def test_the_etag_changes_with_what_the_fetch_manifest_names(tmp_path):
    ds = build_synth(tmp_path)
    before = etag_of(ds.client)
    assert ds.ctx.raw is not None
    entry = ManifestEntry(data_type="Buffs", hostility="Enemies")
    ds.ctx.raw.write_manifest("SYNTH01", 1, FetchManifest(specs=[entry]))
    assert etag_of(ds.client) != before


def test_a_pull_stored_before_positions_has_a_scene(tmp_path):
    ds = build_synth(tmp_path)
    store = ds.store
    pull = next(p for p in store.pulls("SYNTH01") if p.fight_id == 2)
    store.write_pull(pull, store.events(pull.pull_key), store.events_hash(pull.pull_key), [], None)
    body = parsed(ds.client, "SYNTH01", 2)
    assert body.casts
    assert {u.name for u in body.unplaced_units} == {"Synthetic Boss", "Synthetic Add"}


@pytest.mark.parametrize(
    ("code", "fight", "error"), [("SYNTH01", 99, "pull_not_found"), ("NOSUCHREPORT", 1, "report_not_found")]
)
def test_unknown_pull_and_report(synth_dataset, code, fight, error):
    resp = get(synth_dataset.client, code, fight)
    assert (resp.status_code, resp.json()["code"]) == (404, error)


# ===========================================================================
# Beside the records, never in them
# ===========================================================================


def test_no_review_depends_on_the_scene(tmp_path):
    root = Path(khadbot.encounter.__file__).parent
    for path in root.rglob("*.py"):
        if path.is_relative_to(root / "scene"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            names += [a.name for a in node.names] if isinstance(node, ast.Import) else []
            assert not any(n.startswith("khadbot.encounter.scene") for n in names), path

    ds = build_synth(tmp_path)
    digest = ds.digest(1)

    def files() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and "sqlite" not in p.name}

    before = files()
    parsed(ds.client, "SYNTH01", 1)
    assert get_casts(ds.client, "SYNTH01", 1, 1).status_code == 200
    assert files() == before  # a request stores nothing
    assert ds.digest(1) == digest
