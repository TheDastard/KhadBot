"""
tests/unit/api/test_routes.py

Every read endpoint and its error codes, on the synthetic report and on the recorded fixture reports. Expected
values come from the encounter pipeline itself (``build_pull_records``, ``evidence.resolve``), never hard-coded
numbers, so the tests survive changes to ingest and analysis.
"""

from __future__ import annotations

from dataclasses import replace
from urllib.parse import quote

import polars as pl
import pytest
from helpers.api.datasets import MULTI_GROUP_REPORT

from khadbot.api.views import EVENT_ROW_CAP, MAX_EVENT_WINDOW_MS, burn_markers, pull_overview
from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.health import health_readings
from khadbot.encounter.digest import UNREGISTERED_CAP, unregistered_damage
from khadbot.encounter.evidence import pull_summary


def records(ds, fight: int):
    return ds.records(fight)


def evidence(client, ref: str):
    return client.get(f"/v1/evidence/{quote(ref, safe='')}")


def assert_error(response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == code
    assert body["message"]


# ===========================================================================
# Health and reports
# ===========================================================================


def test_health(client):
    body = client.get("/v1/health").json()
    assert (body["status"], body["api_version"]) == ("ok", "1.0.0")
    assert not any(body["features"].values())


def test_reports_without_sign_in_lists_nothing(tmp_path):
    from fastapi.testclient import TestClient
    from helpers.api.apps import build_app

    body = TestClient(build_app(data_dir=tmp_path)).get("/v1/reports").json()
    assert body == {"reports": [], "truncated": False, "total": 0}
    assert not (tmp_path / "khadbot.sqlite").exists()  # reading never creates the findings database


def test_report_groups_and_pull_summaries(dataset, client):
    body = client.get(f"/v1/reports/{dataset.code}").json()
    pulls = sorted(dataset.store.pulls(dataset.code), key=lambda p: p.start_ms)
    assert body["code"] == dataset.code
    assert body["total"] == len(body["groups"])
    seen = []
    for group in body["groups"]:
        assert group["total"] == len(group["pulls"])
        assert group["truncated"] is False
        places = range(1, len(group["pulls"]) + 1)
        assert [p["ordinal"] for p in group["pulls"]] == [
            dataset.ordinal(p["fight"], i) for p, i in zip(group["pulls"], places, strict=True)
        ]
        for row in group["pulls"]:
            expected = pull_summary(records(dataset, row["fight"]))
            assert row["label"] == f"P{row['ordinal']}"
            for field in (
                "outcome",
                "duration_ms",
                "boss_pct",
                "boss_hp_pct",
                "phase_reached",
                "deaths",
                "deaths_before_cutoff",
                "coverage",
                "anomalies",
                "ref",
            ):
                assert row[field] == expected[field], field
            seen.append(row["fight"])
    assert sorted(seen) == sorted(p.fight_id for p in pulls)


def test_multi_group_report_has_two_groups(real_dataset):
    body = real_dataset.client.get(f"/v1/reports/{MULTI_GROUP_REPORT}").json()
    assert len(body["groups"]) == 2
    assert {g["difficulty_name"] for g in body["groups"]} == {"heroic", "mythic"}


def test_report_and_night_answer_while_records_are_built(dataset, client):
    """The report detail and night summary read no records, so they don't wait for the record lock."""
    from concurrent.futures import ThreadPoolExecutor

    lock = client.app.state.ctx.lock
    with ThreadPoolExecutor(max_workers=1) as pool, lock:  # as if a pull's records were being built
        for path in ("", "/night"):
            response = pool.submit(client.get, f"/v1/reports/{dataset.code}{path}").result(timeout=30)
            assert response.status_code == 200, response.text


def test_unknown_report(client):
    for path in ("", "/night", "/pulls/1", "/pulls/1/timeline", "/pulls/1/findings"):
        assert_error(client.get(f"/v1/reports/NOPE{path}"), 404, "report_not_found")
    assert_error(client.get("/v1/reports/NOPE/pulls/1/events?t_from_ms=0&t_to_ms=1000"), 404, "report_not_found")


@pytest.mark.parametrize("code", ["bad:code", "bad*code", "bad|code"])
def test_code_no_storage_key_can_hold_is_an_unknown_report(client, code):
    for path in ("", "/night", "/pulls/1"):
        assert_error(client.get(f"/v1/reports/{code}{path}"), 404, "report_not_found")


def test_unknown_pull(dataset, client):
    for path in ("", "/timeline", "/findings", "/events?t_from_ms=0&t_to_ms=1000"):
        assert_error(client.get(f"/v1/reports/{dataset.code}/pulls/9999{path}"), 404, "pull_not_found")


def test_bad_parameter_uses_the_error_body(dataset, client):
    assert_error(client.get(f"/v1/reports/{dataset.code}/pulls/abc"), 422, "bad_request")
    assert_error(client.get(f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/events"), 422, "bad_request")


# ===========================================================================
# Pull overview and timeline
# ===========================================================================


def test_pull_overview_hold_every_record_uncapped(dataset, client):
    friendly = client.app.state.ctx.data.friendly_registry()
    for fight in dataset.fights:
        r = records(dataset, fight)
        got = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}").json()
        assert [(d["ref"], d["name"], d["t_ms"], d["after_cutoff"], d["mechanic_ids"]) for d in got["deaths"]] == [
            (d.ref, d.name, d.t_ms, d.after_cutoff, d.mechanic_ids) for d in r.deaths
        ]
        assert got["windows"] == [w.model_dump(mode="json") for w in r.windows]
        unregistered, _ = unregistered_damage(r.annotated, r.enc, r.abilities, friendly)
        assert got["unregistered"] == [u.model_dump(mode="json") for u in unregistered]
        capped = r.digest.model_dump(mode="json")
        assert got["unregistered"][: len(capped["unregistered"])] == capped["unregistered"]
        same = ("pull_key", "encounter_name", "outcome", "duration_ms", "phase_reached", "boss_pct", "boss_hp_pct")
        for name in (*same, "cutoff_ms", "coverage", "anomalies"):
            assert got[name] == capped[name], name


def test_pull_overview_lists_every_unregistered_ability(real_dataset):
    # Without its encounter file, every ability that hit a player is unregistered.
    r = replace(records(real_dataset, real_dataset.fights[0]), enc=None)
    got = pull_overview(r, real_dataset.ctx.data.friendly_registry())
    assert len(got.unregistered) > UNREGISTERED_CAP


def test_timeline_mechanic_markers_carry_blame(real_dataset):
    if 10 not in real_dataset.fights:
        pytest.skip("fight 10 is not recorded")
    got = real_dataset.client.get(f"/v1/reports/{real_dataset.code}/pulls/10/timeline").json()["mechanics"]
    by_mechanic: dict[str, list[tuple[bool, str | None]]] = {}
    for m in got:
        by_mechanic.setdefault(m["mechanic_id"], []).append((len(m["failed_players"]) == 1, m["blame_state"]))
    # Per-cluster blame (test_real_fixtures.BLAME_CASES): a dead aggro holder is still charged; no holder charges no one.
    assert by_mechanic["unchecked_rage"] == [(True, "dead")] * 8
    assert by_mechanic["rattler_slam"] == [(False, "no_holder")] * 2
    # A mechanic without a per_cluster rule carries none.
    assert any(all(state is None for _, state in xs) for xs in by_mechanic.values())


def test_timeline_markers_come_from_the_records(dataset, client):
    from khadbot.encounter.analysis.mechanics import mechanic_clusters

    for fight in dataset.fights:
        r = records(dataset, fight)
        got = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()
        assert got["duration_ms"] == r.pull.duration_ms
        assert got["cutoff_ms"] == r.annotated.cutoff_ms
        assert [(p["id"], p["start_ms"], p["end_ms"]) for p in got["phases"]] == [
            (s.phase_id, s.start_ms, s.end_ms) for s in r.annotated.phases
        ]
        names = {p.id: p.name for p in r.enc.phases} if r.enc else {}
        assert all(p["name"] == names[p["id"]] for p in got["phases"])
        assert [(d["t_ms"], d["ref"], d["after_cutoff"]) for d in got["deaths"]] == [
            (d.t_ms, d.ref, d.after_cutoff) for d in r.deaths
        ]
        clusters = {
            (m.mechanic_id, c.cluster): c.blame_state
            for m in r.mechanics
            for c in mechanic_clusters(r.annotated, m.mechanic_id, r.actors)
        }
        assert len(got["mechanics"]) == len(clusters)
        assert {(m["mechanic_id"], m["cluster"]): m["blame_state"] for m in got["mechanics"]} == clusters
        assert [m["t_ms"] for m in got["mechanics"]] == sorted(m["t_ms"] for m in got["mechanics"])
        assert sum(m["failures"] for m in got["mechanics"]) <= sum(m.failures for m in r.mechanics)
        players = {
            (m.mechanic_id, c.cluster): c.failed_players
            for m in r.mechanics
            for c in mechanic_clusters(r.annotated, m.mechanic_id, r.actors)
        }
        assert all(m["failed_players"] == players[(m["mechanic_id"], m["cluster"])] for m in got["mechanics"])
        # Every failure is on its cluster or in the failures list.
        assert sum(m["failures"] for m in got["mechanics"]) + len(got["failures"]) == sum(
            m.failures for m in r.mechanics
        )
        refs = {m.mechanic_id: m.ref for m in r.mechanics}
        assert all(f["ref"] == refs[f["mechanic_id"]] for f in got["failures"])
        assert [f["t_ms"] for f in got["failures"]] == sorted(f["t_ms"] for f in got["failures"])
        # Each failure marker is its mechanic's failure row of the same number, with that row's event ref.
        for f in got["failures"]:
            row = dataset.ctx.data.resolve(f["ref"])["failure_rows"][f["failure"] - 1]
            assert (row["t_ms"], row["event_ref"], row["player"], row["target"]) == (
                f["t_ms"],
                f["event_ref"],
                f["player"],
                f["target"],
            )
        assert len(got["damage_taken_per_s"]) == len(got["healing_per_s"]) == -(-r.pull.duration_ms // 1000)
        assert [d["t_ms"] for d in got["dispels"]] == sorted(d["t_ms"] for d in got["dispels"])
        assert all(d["applied_ms"] is None or d["applied_ms"] <= d["t_ms"] for d in got["dispels"])
        assert all(d["event_ref"].startswith(f"ev:{r.pull.pull_key}:event:") for d in got["dispels"])
        assert [(c["ref"], c["category"]) for c in got["cooldowns"]] == [(c.ref, c.category) for c in r.cooldowns]
        spans = cast_spans(r.annotated, dataset.ctx.data.cooldown_registries(), r.actors)
        assert [(c["target"], c["role"], c["end_ms"], c["recipient"], c["reached"]) for c in got["cooldowns"]] == [
            tuple(spans[c.ref])[:5] for c in r.cooldowns
        ]
        assert all(c["end_ms"] is None or c["end_ms"] >= c["t_ms"] for c in got["cooldowns"])
        assert sorted(w["ref"] for w in got["windows"]) == sorted(w.ref for w in r.windows)
        windows = {w.ref: w.model_dump(mode="json") for w in r.windows}
        hits = r.annotated.frame.filter(
            (pl.col("type").cast(pl.Utf8) == "damage") & pl.col("target_friendly") & pl.col("window_id").is_not_null()
        )
        window_spans = {
            (w, n): (lo, hi)
            for w, n, lo, hi in hits.group_by("window_id", "window_occurrence")
            .agg(pl.col("t_ms").min(), pl.col("t_ms").alias("hi").max())
            .rows()
        }
        assert [(w["t_ms"], w["end_ms"]) for w in got["windows"]] == [
            window_spans[(w["window_id"], w["occurrence"])] for w in got["windows"]
        ]
        for w in got["windows"]:
            for field in ("defensive_cooldowns_active", "defensive_cooldowns_late", "ready_unused", "spent_before"):
                assert w[field] == windows[w["ref"]][field], (w["ref"], field)
        deaths = {d.ref: d.model_dump(mode="json")["personals_ready"] for d in r.deaths}
        assert all(d["personals_ready"] == deaths[d["ref"]] for d in got["deaths"])
        assert [b["ref"] for b in got["burns"]] == [b.ref for b in sorted(r.burns, key=lambda b: b.start_ms)]
        burns = {b.ref: b.model_dump(mode="json") for b in r.burns}
        for b in got["burns"]:
            for field in ("burn_id", "occurrence", "start_ms", "end_ms", "offensives_used", "held", "spent_before"):
                assert b[field] == burns[b["ref"]][field], (b["ref"], field)


def test_timeline_casts_say_what_they_were_up_for(dataset, client):
    for fight in dataset.fights:
        got = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()
        cutoff = got["cutoff_ms"]
        named = {f"{w['name']} #{w['occurrence']}" for w in (*got["windows"], *got["burns"])}
        for c in got["cooldowns"]:
            if c["category"] == "utility":
                assert c["met"] is None
            elif cutoff is not None and c["t_ms"] > cutoff:
                assert c["met"] == "after the wipe was decided"
            elif (c["category"], c["target"]) == ("defensive", "raid"):
                assert c["met"] is None  # the damage-taken route's to say
            elif c["met"] and "up for " in c["met"]:
                assert set(c["met"].split("up for ")[1].split(" and ")) <= named


def test_timeline_personal_defensives_carry_the_health_they_were_cast_at(dataset, client):
    for fight in dataset.fights:
        r = records(dataset, fight)
        ids = {a.name: a.actor_id for a in r.actors if a.actor_id in r.pull.friendly_player_ids}
        readings = health_readings(r.annotated)
        for c in client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()["cooldowns"]:
            if (c["category"], c["target"]) != ("defensive", "personal"):
                assert c["health_pct"] is None
                continue
            near = readings.filter(
                (pl.col("actor_id") == ids[c["caster"]])
                & pl.col("t_ms").is_between(c["t_ms"] - DEFAULT_LIMITS.reading_age_ms, c["t_ms"] - 1)
            )
            assert c["health_pct"] == (near["pct"][-1] if near.height else None), c["ref"]


def test_timeline_cooldown_spans_on_synth(synth_dataset):
    got = synth_dataset.client.get("/v1/reports/SYNTH01/pulls/1/timeline").json()
    cds = {c["ref"]: c for c in got["cooldowns"]}
    totem, guardian = cds["ev:SYNTH01:1:cd:900301:1"], cds["ev:SYNTH01:1:cd:900302:1"]
    assert (totem["target"], totem["role"], totem["end_ms"], totem["recipient"]) == ("raid", None, 26_050, None)
    assert (guardian["target"], guardian["end_ms"], guardian["recipient"]) == ("external", 44_050, "Tankyboi")
    assert (totem["met"], guardian["met"]) == (None, "on Tankyboi, up for Synth Cataclysm #2")
    assert [w["defensive_cooldowns_active"] for w in got["windows"]] == [[900301], []]


def test_timeline_names_burn_windows_in_time_order():
    from khadbot.encounter.models import BurnWindowUse, PlayerReadyCooldown, SpentCooldown, UsedCooldown

    held = PlayerReadyCooldown(player="Ann", spell_id=1, spell_name="Burst", known_by="talent")
    spent = SpentCooldown(
        player="Bo", spell_id=2, spell_name="Rage", cast_ref="ev:T:1:cd:2:1", before_ms=9_000, certainty="prompt"
    )
    used = UsedCooldown(player="Cy", spell_id=3, spell_name="Fury", cast_ref="ev:T:1:cd:3:1", t_ms=59_000)
    late = BurnWindowUse(
        ref="ev:T:1:burn:heart:2", burn_id="heart", occurrence=2, start_ms=90_000, end_ms=95_000, stakes="optimal"
    )
    early = BurnWindowUse(
        ref="ev:T:1:burn:heart:1",
        burn_id="heart",
        occurrence=1,
        start_ms=60_000,
        end_ms=80_000,
        stakes="critical",
        offensives_used=[used],
        held=[held],
        spent_before=[spent],
    )
    first, second = burn_markers([late, early], {"heart": "Venomous Heart"})
    assert (first.ref, first.name, first.start_ms, first.end_ms) == (early.ref, "Venomous Heart", 60_000, 80_000)
    assert (first.offensives_used, first.held, first.spent_before) == ([used], [held], [spent])
    assert (first.stakes, second.stakes) == ("critical", "optimal")
    assert second.ref == late.ref and second.offensives_used == [] and second.held == []
    assert burn_markers([early], {})[0].name is None


def test_timeline_burn_refs_resolve(real_dataset):
    got = real_dataset.client.get(f"/v1/reports/{real_dataset.code}/pulls/15/timeline").json()
    assert [(b["name"], b["occurrence"]) for b in got["burns"]] == [("Venomous Heart", n) for n in (1, 2, 3)]
    for b in got["burns"]:
        body = evidence(real_dataset.client, b["ref"]).json()
        assert body["kind"] == "burn"
        record = body["record"]
        assert (record["start_ms"], record["held"], record["spent_before"]) == (
            b["start_ms"],
            b["held"],
            b["spent_before"],
        )
        assert record["stakes"] == b["stakes"] == "critical"  # Ula'tek's file marks the heart phase critical


def test_timeline_refs_resolve(dataset, client):
    fight = dataset.fights[0]
    got = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/timeline").json()
    refs = {got["ref"]}
    for layer in ("deaths", "mechanics", "cooldowns", "windows"):
        refs |= {m["ref"] for m in got[layer][:3]}
    for ref in refs:
        assert evidence(client, ref).status_code == 200, ref


# Whose position a row of each data type carries (docs/wcl/positions.md); every other data type carries none here.
_ROW_UNIT = {"DamageTaken": ("target_id", "target_instance"), "Casts": ("source_id", "source_instance")}


def _expected_place(positions, actor_id, t_ms, *, instance=None, max_age_ms):
    """The place a marker should carry, looked up independently with ``analysis.positions.position_at``."""
    from khadbot.encounter.analysis.positions import position_at

    s = position_at(positions, [actor_id], t_ms, instance=instance, max_age_ms=max_age_ms)
    if s is None or s.map_id is None or s.instance != instance:
        return None
    return {"x": s.y / 100, "y": -s.x / 100, "uimap_id": s.map_id, "sample_age_ms": s.age_ms}


def _expected_row_place(positions, row):
    unit = _ROW_UNIT.get(row["data_type"])
    if unit is None or row[unit[0]] is None:
        return None
    return _expected_place(positions, row[unit[0]], row["t_ms"], instance=row[unit[1]], max_age_ms=0)


def test_timeline_places_markers_exactly_where_their_record_has_a_position(real_dataset):
    # The recorded Mythic pull (Nymrissa): each death, cluster and failure is placed by the sample its record has,
    # and has no place where it has none.
    if 23 not in real_dataset.fights:
        pytest.skip("fight 23 is not recorded")
    r = records(real_dataset, 23)
    assert r.pull.difficulty == 5  # Mythic
    positions = real_dataset.store.positions(r.pull.pull_key)
    got = real_dataset.client.get(f"/v1/reports/{real_dataset.code}/pulls/23/timeline").json()
    rows = {
        row["seq"]: row
        for row in r.annotated.frame.with_columns(pl.col("data_type").cast(pl.Utf8)).iter_rows(named=True)
    }

    deaths = [_expected_place(positions, d.actor_id, d.t_ms, max_age_ms=1_000) for d in r.deaths]
    assert [d["place"] for d in got["deaths"]] == deaths

    def first_seq(m):  # the cluster's event_ref names its first hit
        stat = next(s for s in r.mechanics if s.mechanic_id == m["mechanic_id"])
        return next(
            row["seq"]
            for row in sorted(rows.values(), key=lambda x: x["seq"])
            if row["mechanic_id"] == stat.mechanic_id and row["cluster_id"] == m["cluster"]
        )

    for m in got["mechanics"]:
        assert m["place"] == _expected_row_place(positions, rows[first_seq(m)]), m
        for f in m["failed_hits"]:
            seq = int(f["event_ref"].rsplit(":", 1)[1])
            assert f["place"] == _expected_row_place(positions, rows[seq])
            assert f["distance_yd"] is None and f["blamed_place"] is None  # Nymrissa has no position rule

    from khadbot.encounter.analysis.mechanics import unclustered_failures

    failures = unclustered_failures(r.annotated, r.actors)
    refs = {m.mechanic_id for m in r.mechanics}
    expected = [_expected_row_place(positions, rows[f.seq]) for f in failures if f.mechanic_id in refs]
    assert [f["place"] for f in got["failures"]] == expected

    # Not vacuous: most deaths and clusters are placed, and every placed cluster's first hit is 0 ms old.
    placed_deaths = [d for d in deaths if d is not None]
    placed_clusters = [m["place"] for m in got["mechanics"] if m["place"] is not None]
    assert len(placed_deaths) > len(deaths) / 2 and len(placed_clusters) > len(got["mechanics"]) / 2
    assert all(p["sample_age_ms"] == 0 for p in placed_clusters)
    assert all(0 <= p["sample_age_ms"] <= 1_000 for p in placed_deaths)


# ===========================================================================
# Events
# ===========================================================================


def _busiest_window(r) -> tuple[int, int]:
    """A 30 s window holding more rows than the cap when the pull has that many, else the whole first 30 s."""
    import polars as pl

    frame = r.annotated.frame
    starts = frame["t_ms"].to_list()[:: max(1, frame.height // 50)]
    best = max(starts, key=lambda t: frame.filter(pl.col("t_ms").is_between(t, t + MAX_EVENT_WINDOW_MS)).height)
    return best, best + MAX_EVENT_WINDOW_MS


def test_events_rows_resolve_like_event_refs(dataset, client):
    fight = dataset.fights[0]
    r = records(dataset, fight)
    t_from, t_to = _busiest_window(r)
    got = client.get(f"/v1/reports/{dataset.code}/pulls/{fight}/events?t_from_ms={t_from}&t_to_ms={t_to}").json()
    in_window = r.annotated.frame.filter(r.annotated.frame["t_ms"].is_between(t_from, t_to))
    assert got["total"] == in_window.height
    assert got["truncated"] == (in_window.height > EVENT_ROW_CAP)
    assert len(got["rows"]) == min(EVENT_ROW_CAP, in_window.height)
    assert got["refs"] == [row["ref"] for row in got["rows"]]
    assert [row["seq"] for row in got["rows"]] == sorted(row["seq"] for row in got["rows"])
    for row in got["rows"][:: max(1, len(got["rows"]) // 5)]:
        assert evidence(client, row["ref"]).json()["record"] == row


def test_events_cap_rows(real_dataset):
    ds = real_dataset
    r = records(ds, 15)
    t_from, t_to = _busiest_window(r)
    got = ds.client.get(f"/v1/reports/{ds.code}/pulls/15/events?t_from_ms={t_from}&t_to_ms={t_to}").json()
    assert got["total"] > EVENT_ROW_CAP
    assert got["truncated"] is True
    assert len(got["rows"]) == EVENT_ROW_CAP
    assert got["note"]


def test_events_filters(dataset, client):
    fight = dataset.fights[0]
    r = records(dataset, fight)
    death = r.deaths[0]
    base = f"/v1/reports/{dataset.code}/pulls/{fight}/events?t_from_ms={max(0, death.t_ms - 5000)}&t_to_ms={death.t_ms}"
    by_type = client.get(base + "&types=death&types=damage").json()
    assert by_type["rows"] and {row["type"] for row in by_type["rows"]} <= {"death", "damage"}
    by_actor = client.get(base + f"&actor={quote(death.name)}").json()
    assert by_actor["rows"] and all(death.name in (row.get("source"), row.get("target")) for row in by_actor["rows"])
    by_id = client.get(base + f"&actor={death.actor_id}").json()
    assert by_id["total"] == by_actor["total"]
    by_target = client.get(base + f"&target={death.actor_id}").json()
    assert by_target["rows"] and {row.get("target") for row in by_target["rows"]} == {death.name}
    assert by_target["total"] <= by_actor["total"]
    assert_error(client.get(base + "&target=Nobody%20Here"), 400, "unknown_actor")
    if death.top_hits and death.top_hits[0].ability_id is not None:
        ability = death.top_hits[0].ability_id
        by_ability = client.get(base + f"&ability_id={ability}").json()
        assert by_ability["rows"] and {row["ability_id"] for row in by_ability["rows"]} == {ability}
    none = client.get(base + "&types=no_such_type").json()
    assert none["rows"] == [] and none["total"] == 0 and "Types present" in none["note"]


def test_events_rejects_bad_windows(dataset, client):
    base = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/events"
    assert_error(client.get(f"{base}?t_from_ms=0&t_to_ms={MAX_EVENT_WINDOW_MS + 1}"), 400, "bad_window")
    assert_error(client.get(f"{base}?t_from_ms=5000&t_to_ms=4000"), 400, "bad_window")
    assert client.get(f"{base}?t_from_ms=0&t_to_ms={MAX_EVENT_WINDOW_MS}").status_code == 200


def test_events_unknown_actor(dataset, client):
    base = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/events?t_from_ms=0&t_to_ms=1000"
    assert_error(client.get(base + "&actor=Nobody%20Here"), 400, "unknown_actor")


# ===========================================================================
# Evidence
# ===========================================================================


def _one_ref_per_kind(r) -> dict[str, str]:
    refs = {"pull": f"ev:{r.pull.pull_key}:pull", "death": r.deaths[0].ref, "mech": r.mechanics[0].ref}
    refs["cd"] = r.cooldowns[0].ref
    refs["win"] = r.windows[0].ref
    seq = r.annotated.frame["seq"][0]
    refs["event"] = f"ev:{r.pull.pull_key}:event:{seq}"
    return refs


def test_every_ref_kind_resolves(dataset, client):

    data = dataset.encounter_data()
    r = next(records(dataset, f) for f in dataset.fights if (x := records(dataset, f)).cooldowns and x.windows)
    for kind, ref in _one_ref_per_kind(r).items():
        response = evidence(client, ref)
        assert response.status_code == 200, (kind, response.text)
        body = response.json()
        assert body == {"ref": ref, "kind": kind, "record": data.resolve(ref)}


def test_plan_refs_are_not_implemented(client):
    assert_error(evidence(client, "plan:abc:3"), 501, "plan_refs_unavailable")


def test_unknown_burn_occurrence(dataset, client):
    assert_error(evidence(client, f"ev:{dataset.code}:{dataset.fights[0]}:burn:any_burn:1"), 404, "unresolvable_ref")


def test_unresolvable_refs(dataset, client):
    fight = dataset.fights[0]
    for ref in (
        "nonsense",
        f"ev:{dataset.code}:{fight}:bogus:1",
        f"ev:{dataset.code}:{fight}:death:9999",
        f"ev:{dataset.code}:{fight}:mech:no_such_mechanic",
        "ev:NOPE:1:pull",
        "ev:bad*code:1:pull",
    ):
        assert_error(evidence(client, ref), 404, "unresolvable_ref")


@pytest.mark.parametrize("path", ["/v1/health", "/v1/reports"])
def test_only_get_is_served(client, path):
    assert client.post(path).status_code == 405


def test_every_ref_of_the_long_fixture_pull_resolves_to_its_typed_record(real_dataset):
    """
    Every ref on H7z1fqDXjRTFnbtg:15 answers a typed record. Events are sampled over HTTP, and one event of every
    shape (type, failure flag and set of non-null fields) is checked against the model directly.
    """
    from khadbot.encounter.evidence import RECORD_MODELS, event_row

    ds = real_dataset
    r = records(ds, 15)
    key = r.pull.pull_key
    refs = [f"ev:{key}:pull", *(d.ref for d in r.deaths), *(m.ref for m in r.mechanics)]
    refs += [c.ref for c in r.cooldowns] + [w.ref for w in r.windows] + [b.ref for b in r.burns]
    seqs = r.annotated.frame["seq"].to_list()
    refs += [f"ev:{key}:event:{seq}" for seq in seqs[:: max(1, len(seqs) // 40)]]
    data = ds.encounter_data()
    seen = set()
    for ref in refs:
        response = evidence(ds.client, ref)
        assert response.status_code == 200, (ref, response.text)
        body = response.json()
        assert body["ref"] == ref and body["record"] == data.resolve(ref)
        model = RECORD_MODELS[body["kind"]]
        assert model.model_validate(body["record"]).model_dump(mode="json") == body["record"]
        seen.add(body["kind"])
    assert seen == set(RECORD_MODELS)
    event_model = RECORD_MODELS["event"]
    shapes: dict[tuple, dict] = {}
    for row in r.annotated.frame.iter_rows(named=True):
        shapes.setdefault((row["type"], bool(row.get("is_failure")), *(v is None for v in row.values())), row)
    assert len(shapes) > 10
    for row in shapes.values():
        shown = event_row(r, row)
        assert event_model.model_validate(shown).model_dump(mode="json") == shown


def test_death_evidence_names_the_killer(real_dataset):
    ds = real_dataset
    r = records(ds, 15)
    death = next(d for d in r.deaths if d.killer_id is not None)
    record = evidence(ds.client, death.ref).json()["record"]
    assert (record["killer_id"], record["killer_name"]) == (death.killer_id, death.killer_name)


def test_a_pull_keeps_the_label_the_log_search_gives_it(real_dataset):
    """Numbered among every pull in the report's cached metadata, not among the loaded ones (P8 stays P8)."""
    body = real_dataset.client.get(f"/v1/reports/{MULTI_GROUP_REPORT}").json()
    lookup = real_dataset.ordinals(MULTI_GROUP_REPORT)
    rows = [p for g in body["groups"] for p in g["pulls"]]
    assert rows and all(p["ordinal"] == lookup[p["fight"]] and p["label"] == f"P{lookup[p['fight']]}" for p in rows)
    places = [i for g in body["groups"] for i, _ in enumerate(g["pulls"], start=1)]
    assert [p["ordinal"] for p in rows] != places  # the fixture loads only some pulls, so the two numberings differ


def test_labels_fall_back_to_the_loaded_pulls_without_cached_metadata():
    from khadbot.api.night import numbered

    class F:
        def __init__(self, fight_id):
            self.fight_id = fight_id

    pulls = [F(4), F(9)]
    assert [n for n, _ in numbered(pulls, {4: 2, 9: 5})] == [2, 5]
    assert [n for n, _ in numbered(pulls, {4: 2})] == [1, 2]  # one pull unknown: the whole group falls back
    assert [n for n, _ in numbered(pulls, None)] == [1, 2]


# ===========================================================================
# Player health
# ===========================================================================


def test_pull_health_gives_the_raid_per_second(dataset, client):
    base = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}"
    duration_ms = client.get(base).json()["duration_ms"]
    body = client.get(f"{base}/health").json()
    assert body["kind"] == "raid"
    assert len(body["avg_pct"]) == len(body["alive"]) == duration_ms // 1000 + 1
    assert all(v is None or 0 <= v <= 100 for v in body["avg_pct"])
    assert all(0 <= n <= body["players"] for n in body["alive"])


def test_pull_health_lows_and_readings_agree(dataset, client):
    base = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/health?t_from_ms=0&t_to_ms=30000"
    lows = client.get(base).json()
    assert lows["kind"] == "lows"
    player = next(p for p in lows["players"] if p["pct"] is not None and not p["dead"])

    one = client.get(f"{base}&actor={quote(player['name'])}").json()
    assert (one["kind"], one["actor_id"]) == ("readings", player["actor_id"])
    assert min(one["pct"]) == player["pct"]
    assert one["t_ms"] == sorted(one["t_ms"])
    row = client.get(f"/v1/evidence/{quote(player['ref'], safe='')}").json()["record"]
    assert round(row["hp_pct"], 1) == player["pct"]


def test_pull_health_revalidates_by_etag(dataset, client):
    url = f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/health"
    first = client.get(url)
    assert first.headers["cache-control"] == "private, no-cache"
    again = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")


@pytest.mark.parametrize(
    "query",
    [
        "t_from_ms=0",
        "t_to_ms=0",
        "actor=1",
        "t_from_ms=5000&t_to_ms=4000",
        f"t_from_ms=0&t_to_ms={MAX_EVENT_WINDOW_MS + 1}",
    ],
)
def test_pull_health_rejects_bad_windows(dataset, client, query):
    assert_error(client.get(f"/v1/reports/{dataset.code}/pulls/{dataset.fights[0]}/health?{query}"), 400, "bad_window")


def test_pull_health_errors(dataset, client):
    base = f"/v1/reports/{dataset.code}/pulls"
    assert_error(
        client.get(f"{base}/{dataset.fights[0]}/health?t_from_ms=0&t_to_ms=1000&actor=Nobody"), 400, "unknown_actor"
    )
    assert_error(client.get(f"{base}/999/health"), 404, "pull_not_found")
    assert_error(client.get("/v1/reports/NOPE/pulls/1/health"), 404, "report_not_found")
