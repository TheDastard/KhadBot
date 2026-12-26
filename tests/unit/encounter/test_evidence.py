"""
tests/unit/encounter/test_evidence.py

Evidence refs: parsing, resolution of every ref kind on SYNTH01 (burn refs with a burn window added to its file), malformed and stale refs,
the in-process records cache, and number extraction and matching for the verify step.
"""

from __future__ import annotations

import dataclasses
import re

import polars as pl
import pytest
import yaml
from helpers.encounter.synth import (
    SYNTH_ENCOUNTER_FILE,
    SYNTH_FRIENDLY_DAMAGE,
    SYNTH_OFFENSIVE_COOLDOWNS_FILE,
    SYNTH_UTILITY_COOLDOWNS_FILE,
    add_friendly_damage,
    install_synth_encounter,
)

from khadbot.encounter.config_files import parse_friendly_damage
from khadbot.encounter.digest import render_digest
from khadbot.encounter.evidence import (
    RECORD_MODELS,
    EncounterData,
    MechanicRecord,
    UnresolvableRef,
    claim_numbers,
    extract_numbers,
    mechanic_detail,
    number_supported,
    numeric_values,
    parse_ref,
    resolve,
)
from khadbot.encounter.ingest.normalize import events_hash

# ===========================================================================
# Parsing
# ===========================================================================


def test_parse_every_kind():
    assert parse_ref("ev:ABC:7:death:3").n == 3
    assert parse_ref("ev:ABC:7:death:3").pull_key == "ABC:7"
    assert parse_ref("ev:ABC:7:mech:swirl").key == "swirl"
    cd = parse_ref("ev:ABC:7:cd:98008:2")
    assert (cd.kind, cd.spell_id, cd.n) == ("cd", 98008, 2)
    win = parse_ref("ev:ABC:7:win:big_aoe:1")
    assert (win.kind, win.key, win.n) == ("win", "big_aoe", 1)
    burn = parse_ref("ev:ABC:7:burn:heart:3")
    assert (burn.kind, burn.key, burn.n) == ("burn", "heart", 3)
    assert parse_ref("ev:ABC:7:event:0").n == 0
    assert parse_ref("ev:ABC:7:pull").kind == "pull"
    plan = parse_ref("plan:p1:0")
    assert (plan.kind, plan.key, plan.n, plan.pull_key) == ("plan", "p1", 0, None)


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "ev",
        "ev:ABC:7",
        "foo:ABC:7:pull",
        "ev::7:pull",
        "ev:ABC:x:pull",
        "ev:ABC:7:bogus:1",
        "ev:ABC:7:death",
        "ev:ABC:7:death:0",
        "ev:ABC:7:death:abc",
        "ev:ABC:7:death:1:2",
        "ev:ABC:7:cd:98008",
        "ev:ABC:7:win:big_aoe:0",
        "ev:ABC:7:burn:heart:0",
        "ev:ABC:7:burn:heart",
        "ev:ABC:7:burn::1",
        "ev:ABC:7:event:-1",
        "ev:ABC:7:mech:",
        "ev:ABC:7:pull:1",
        "plan:p1",
    ],
)
def test_malformed_refs_raise(ref):
    with pytest.raises(UnresolvableRef):
        parse_ref(ref)


# ===========================================================================
# Resolution on SYNTH01
# ===========================================================================


def test_resolve_every_kind(synth_data):
    death = synth_data.resolve("ev:SYNTH01:1:death:1")
    assert (death["name"], death["t_ms"], death["killing_ability_name"]) == ("Alphadps", 8000, "Synth Swirl")

    mech = synth_data.resolve("ev:SYNTH01:1:mech:swirl")
    assert (mech["failures"], mech["clusters"], len(mech["cluster_rows"])) == (8, 8, 8)
    assert mech["cluster_rows"][1] == {
        "cluster": 2,
        "event_ref": "ev:SYNTH01:1:event:65",  # the Swirl hit at 8 s, after 21 hits the raid dealt to NPCs
        "t_ms": 8000,
        "end_ms": 8000,
        "phase_id": "p1",
        "hits": 1,
        "players": 1,
        "damage": 100000,
        "failures": 1,
        "failed_players": ["Alphadps"],
    }

    cd = synth_data.resolve("ev:SYNTH01:2:cd:900301:2")
    assert (cd["caster"], cd["t_ms"]) == ("Healz", 44000)

    win = synth_data.resolve("ev:SYNTH01:1:win:cataclysm:2")
    assert (win["t_ms"], win["covered"], win["defensive_cooldowns_active"]) == (40000, False, [])

    event = synth_data.resolve("ev:SYNTH01:1:event:9")
    assert event == {
        "ref": "ev:SYNTH01:1:event:9",
        "seq": 9,  # after the raid's three hits on the boss at 0.5, 1 and 1.5 s
        "t_ms": 1800,
        "type": "cast",
        "source": "Betadps",
        "ability": "Synth Strike A",
        "ability_id": 900001,
        "phase_id": "p1",
    }

    pull = synth_data.resolve("ev:SYNTH01:1:pull")
    assert pull["outcome"] == "wipe"
    assert (pull["deaths"], pull["deaths_before_cutoff"], pull["cutoff_ms"]) == (4, 3, 41000)
    assert pull["aggro"] == [
        {
            "npc": "Synthetic Boss",
            "swings": 32,
            "targets": [
                {"name": "Tankyboi", "swings": 31, "share_pct": 96.9},
                {"name": "Alphadps", "swings": 1, "share_pct": 3.1},
            ],
            "taunts": {"Alphadps": 1},
        }
    ]


# The synthetic file plus a burn window on Synth Cataclysm (900201), limited to the second phase in one variant.
def _install_burn(root, **extra) -> None:
    data = yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))
    burn = {"id": "onslaught", "name": "Synth Onslaught", "difficulties": ["mythic"], "ability_ids": [900201]}
    data["burn_windows"] = [{**burn, "stakes": "optimal", "cluster_window_ms": 3000, **extra}]
    install_synth_encounter(root, yaml.safe_dump(data, sort_keys=False))


def test_burn_refs_resolve_to_occurrence_spans(synth_data, synth_enc_root):
    _install_burn(synth_enc_root)
    # The cast a millisecond before the hits starts each occurrence; the begincasts 2 s earlier don't mark it.
    assert [(b.occurrence, b.start_ms, b.end_ms) for b in synth_data.records("SYNTH01:1").burns] == [
        (1, 19_999, 20_000),
        (2, 39_999, 40_000),
    ]
    # Gammadps knows Fury from a talent and never casts it in fight 2; the healer's Battle Cry (cast at 3 s, aura to
    # 43 s) is still on cooldown at the start under its shortest recovery (300 s).
    assert synth_data.resolve("ev:SYNTH01:2:burn:onslaught:2") == {
        "ref": "ev:SYNTH01:2:burn:onslaught:2",
        "burn_id": "onslaught",
        "occurrence": 2,
        "start_ms": 44_999,
        "end_ms": 45_000,
        "stakes": "optimal",
        "offensives_used": [],
        "held": [{"player": "Gammadps", "spell_id": 902002, "spell_name": "Synth Fury", "known_by": "talent"}],
        "spent_before": [
            {
                "player": "Healz",
                "spell_id": 902001,
                "spell_name": "Synth Battle Cry",
                "cast_ref": "ev:SYNTH01:2:cd:902001:1",
                "before_ms": 41_999,
                "certainty": "exact",
            }
        ],
    }
    # Battle Cry's aura and Fury's (5 s, 20 s registry duration) cover fight 1's first occurrence: both are used.
    first = synth_data.resolve("ev:SYNTH01:1:burn:onslaught:1")
    assert [(u["player"], u["spell_id"], u["t_ms"]) for u in first["offensives_used"]] == [
        ("Healz", 902001, 3_000),
        ("Gammadps", 902002, 5_000),
    ]
    assert (first["held"], first["spent_before"]) == ([], [])
    for ref in ("ev:SYNTH01:1:burn:onslaught:3", "ev:SYNTH01:1:burn:nothing:1"):
        with pytest.raises(UnresolvableRef):
            synth_data.resolve(ref)


def test_aura_burn_window_spans_enemy_buffs(synth_data, synth_enc_root):
    # Synth Enrage (900711) on the boss from 50 s with a second stack and no remove: up until the wipe ends.
    # Synth Shield (900712) on the add, 25 s to 28 s, counts only with the add's game ID.
    _install_burn(synth_enc_root, ability_ids=[], aura_ids=[900711, 900712], npc_game_id=900900)
    a = synth_data.records("SYNTH01:1").annotated
    assert [(b.ref, b.start_ms, b.end_ms) for b in synth_data.records("SYNTH01:1").burns] == [
        ("ev:SYNTH01:1:burn:onslaught:1", 50_000, a.pull.duration_ms)
    ]
    resolved = synth_data.resolve("ev:SYNTH01:1:burn:onslaught:1")
    assert (resolved["start_ms"], resolved["end_ms"]) == (50_000, a.pull.duration_ms)
    tagged = a.frame.filter(pl.col("burn_id") == "onslaught")
    assert tagged["type"].cast(pl.Utf8).to_list() == ["applybuff", "applybuffstack"]
    assert set(tagged["burn_occurrence"].to_list()) == {1}


def test_aura_burn_window_on_any_holder(synth_data, synth_enc_root):
    _install_burn(synth_enc_root, ability_ids=[], aura_ids=[900712], cluster_window_ms=1000)
    assert [(b.occurrence, b.start_ms, b.end_ms) for b in synth_data.records("SYNTH01:2").burns] == [
        (1, 25_000, 29_000)
    ]


def test_burn_window_phases_limit_its_occurrences(synth_data, synth_enc_root):
    _install_burn(synth_enc_root, phases=["p2"])
    spans = synth_data.records("SYNTH01:1").burns
    assert [(b.ref, b.start_ms, b.end_ms) for b in spans] == [("ev:SYNTH01:1:burn:onslaught:1", 39_999, 40_000)]


@pytest.mark.parametrize("fight", [1, 2])
def test_every_resolved_record_dumps_back_through_its_model(synth_data, synth_enc_root, fight):
    _install_burn(synth_enc_root)
    r = synth_data.records(f"SYNTH01:{fight}")
    refs = [f"ev:SYNTH01:{fight}:pull", *(d.ref for d in r.deaths), *(m.ref for m in r.mechanics)]
    refs += [c.ref for c in r.cooldowns] + [w.ref for w in r.windows] + [b.ref for b in r.burns]
    refs += [f"ev:SYNTH01:{fight}:event:{seq}" for seq in r.annotated.frame["seq"].to_list()]
    kinds = set()
    for ref in refs:
        kind = parse_ref(ref).kind
        record = synth_data.resolve(ref)
        assert RECORD_MODELS[kind].model_validate(record).model_dump(mode="json") == record, ref
        kinds.add(kind)
    assert kinds == set(RECORD_MODELS)


def test_record_models_reject_a_field_they_do_not_know(synth_data):
    from pydantic import ValidationError

    for kind, ref in (
        ("event", "ev:SYNTH01:1:event:9"),
        ("pull", "ev:SYNTH01:1:pull"),
        ("mech", "ev:SYNTH01:1:mech:swirl"),
    ):
        with pytest.raises(ValidationError):
            RECORD_MODELS[kind].model_validate({**synth_data.resolve(ref), "surprise": 1})


def test_mechanic_with_no_hits_resolves(synth_data):
    curse = synth_data.resolve("ev:SYNTH01:1:mech:curse")
    assert (curse["hits"], curse["failures"], curse["cluster_rows"]) == (0, 1, [])
    # Its one failure is no hit, so it is a failure row with the event ref of its own log row.
    [row] = curse["failure_rows"]
    assert row["failure"] == 1 and row["event_ref"].startswith("ev:SYNTH01:1:event:")
    event = synth_data.resolve(row["event_ref"])
    assert (event["t_ms"], event["mechanic_id"], event["failure"]) == (row["t_ms"], "curse", True)
    assert row["player"] == event.get("blamed")


def test_mechanic_ref_carries_the_encounter_files_description(synth_data):
    mech = synth_data.resolve("ev:SYNTH01:1:mech:swirl")
    enc = synth_data.records("SYNTH01:1").enc
    assert mech["description"] == next(m.description for m in enc.mechanics if m.id == "swirl")
    assert MechanicRecord.model_validate(mech).model_dump(mode="json") == mech


def test_mechanic_ref_without_a_description_leaves_it_out(synth_data):
    r = synth_data.records("SYNTH01:1")
    bare = r.enc.model_copy(update={"mechanics": [m.model_copy(update={"description": None}) for m in r.enc.mechanics]})
    stat = next(m for m in r.mechanics if m.mechanic_id == "swirl")
    detail = mechanic_detail(dataclasses.replace(r, enc=bare), stat)
    assert "description" not in detail
    assert MechanicRecord.model_validate(detail).model_dump(mode="json") == detail


def test_cluster_rows_count_only_hit_failures(synth_data):
    # The missed Shadow Bolt is a failure on the enemy cast row, which belongs to no cluster.
    bolt = synth_data.resolve("ev:SYNTH01:1:mech:shadow_bolt")
    assert (bolt["failures"], bolt["hits"]) == (1, 1)
    assert bolt["failures_by_player"] == {}  # an enemy cast row is charged to no player
    assert [(c["hits"], c["failures"]) for c in bolt["cluster_rows"]] == [(1, 0)]


@pytest.mark.parametrize("fight", [1, 2])
def test_cluster_event_refs_resolve_to_the_clusters_first_hit(synth_data, fight):
    r = synth_data.records(f"SYNTH01:{fight}")
    rows = [(m.mechanic_id, c) for m in r.mechanics for c in synth_data.resolve(m.ref)["cluster_rows"]]
    assert rows
    for mechanic_id, c in rows:
        event = synth_data.resolve(c["event_ref"])
        assert (event["mechanic_id"], event["t_ms"], event["phase_id"]) == (mechanic_id, c["t_ms"], c["phase_id"])
        assert event["type"] == "damage"


def test_event_rows_mark_failures_and_round_hp(synth_data):
    frame = synth_data.records("SYNTH01:1").annotated.frame
    seq = frame.filter(pl.col("is_failure") & pl.col("hp_pct").is_not_null())["seq"][0]
    row = synth_data.resolve(f"ev:SYNTH01:1:event:{seq}")
    assert row["failure"] is True
    assert row["blamed"] == row["target"]
    assert row["mechanic_id"] == "swirl"
    assert row["hp_pct"] == round(row["hp_pct"], 1)
    assert "source_id" not in row and "target_id" not in row


@pytest.mark.parametrize("fight", [1, 2])
def test_every_digest_ref_resolves_to_its_record(synth_data, fight):
    digest = synth_data.digest(f"SYNTH01:{fight}")
    refs = re.findall(r"ev:[^\s\]]+", render_digest(digest))
    assert refs
    for ref in refs:
        assert synth_data.resolve(ref)["ref"] == ref
    for record in [*digest.deaths, *digest.defensive_cooldowns, *digest.coverage_windows]:
        assert synth_data.resolve(record.ref) == record.model_dump(mode="json")
    for stat in digest.mechanics:
        resolved = synth_data.resolve(stat.ref)
        assert {k: resolved[k] for k in stat.model_dump()} == stat.model_dump(mode="json")


@pytest.fixture
def friendly_data(synth_ingested, synth_enc_root, synth_defensive):
    """EncounterData over SYNTH01 with friendly damage added to fight 1 and the synthetic friendly registry."""
    add_friendly_damage(synth_ingested)
    friendly = parse_friendly_damage(SYNTH_FRIENDLY_DAMAGE)
    return EncounterData(synth_ingested, enc_root=synth_enc_root, defensive=synth_defensive, friendly=friendly)


def test_pull_ref_resolves_friendly_and_unregistered_damage(friendly_data):
    digest = friendly_data.digest("SYNTH01:1")
    pull = friendly_data.resolve("ev:SYNTH01:1:pull")
    assert pull["friendly_damage"] == digest.friendly_damage.model_dump(mode="json")
    assert pull["unregistered"] == [u.model_dump(mode="json") for u in digest.unregistered]


def test_every_friendly_damage_number_resolves_through_the_pull_ref(friendly_data):
    text = render_digest(friendly_data.digest("SYNTH01:1"))
    lines = text.splitlines()
    # SELF DAMAGE, UNREGISTERED DAMAGE and UNCLASSIFIED FRIENDLY DAMAGE run from the SELF DAMAGE line to ANOMALIES.
    start = next(i for i, ln in enumerate(lines) if ln.startswith("SELF DAMAGE"))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("ANOMALIES"))
    section = lines[start:end]
    assert section[-2:] == ["UNCLASSIFIED FRIENDLY DAMAGE", "- 901003 unknown: 4,000 (0.4%)"]
    values = numeric_values(friendly_data.resolve("ev:SYNTH01:1:pull"))
    numbers = [n for ln in section for n in claim_numbers(ln)]
    assert len(numbers) >= 15
    assert [n.text for n in numbers if not number_supported(n, values)] == []


def test_death_ref_resolves_window_self_damage(friendly_data):
    death = friendly_data.resolve("ev:SYNTH01:1:death:1")
    assert death["window_self_damage"] == 2_000
    assert "self-inflicted 2,000" in render_digest(friendly_data.digest("SYNTH01:1"))


def test_refs_beyond_digest_caps_still_resolve(synth_ingested, synth_enc_root, synth_defensive, monkeypatch):
    from khadbot.encounter import digest as digest_mod

    monkeypatch.setattr(digest_mod, "DEATH_CAP", 1)
    data = EncounterData(synth_ingested, enc_root=synth_enc_root, defensive=synth_defensive)
    assert len(data.digest("SYNTH01:1").deaths) == 1
    assert data.resolve("ev:SYNTH01:1:death:4")["name"] == "Tankyboi"


@pytest.mark.parametrize(
    "ref",
    [
        "ev:SYNTH01:1:death:5",
        "ev:SYNTH01:1:mech:nope",
        "ev:SYNTH01:1:cd:900301:2",
        "ev:SYNTH01:1:cd:123:1",
        "ev:SYNTH01:1:win:cataclysm:3",
        "ev:SYNTH01:1:win:nope:1",
        "ev:SYNTH01:1:event:999999",
        "ev:SYNTH01:9:pull",
        "ev:NOPE:1:pull",
        "plan:p1:0",
        "ev:SYNTH01:1:death",
    ],
)
def test_stale_or_unknown_refs_raise(synth_data, ref):
    with pytest.raises(UnresolvableRef):
        synth_data.resolve(ref)


def test_module_resolve_accepts_data_or_store(synth_data, synth_ingested):
    assert resolve("ev:SYNTH01:1:death:1", synth_data)["name"] == "Alphadps"
    # A bare store uses config/ files: no synthetic encounter file, but deaths still resolve.
    assert resolve("ev:SYNTH01:1:death:1", synth_ingested)["name"] == "Alphadps"


# ===========================================================================
# Records cache
# ===========================================================================


def test_records_are_cached_until_events_change(synth_data, synth_ingested):
    first = synth_data.records("SYNTH01:1")
    assert synth_data.records("SYNTH01:1") is first

    pull = next(p for p in synth_ingested.pulls("SYNTH01") if p.fight_id == 1)
    df = synth_ingested.events(pull.pull_key).filter(pl.col("t_ms") < 30_000)
    synth_ingested.write_pull(pull, df, events_hash(df))

    rebuilt = synth_data.records("SYNTH01:1")
    assert rebuilt is not first
    with pytest.raises(UnresolvableRef):
        synth_data.resolve("ev:SYNTH01:1:death:3")  # the 41 s death is gone


def test_records_rebuild_when_a_version_or_the_cutoff_fraction_changes(synth_ingested, synth_enc_root, monkeypatch):
    from khadbot.encounter import digest as digest_mod

    data = EncounterData(synth_ingested, enc_root=synth_enc_root)
    first = data.records("SYNTH01:1")
    assert data.records("SYNTH01:1") is first
    produced = first.digest.produced_from
    assert {produced["annotation_version"], produced["records_version"], produced["cutoff_fraction"]} <= set(
        produced.values()
    )

    monkeypatch.setattr(digest_mod, "RECORDS_VERSION", digest_mod.RECORDS_VERSION + 1)
    after_records = data.records("SYNTH01:1")
    assert after_records is not first

    monkeypatch.setattr(digest_mod, "ANNOTATION_VERSION", digest_mod.ANNOTATION_VERSION + 1)
    after_annotation = data.records("SYNTH01:1")
    assert after_annotation is not after_records

    data.cutoff_fraction = 0.4
    after_cutoff = data.records("SYNTH01:1")
    assert after_cutoff is not after_annotation
    assert after_cutoff.digest.produced_from["cutoff_fraction"] == "0.4"


def test_placement_samples_change_the_annotation_sidecar_and_the_findings_key(
    synth_ingested, synth_enc_root, tmp_path, monkeypatch
):
    # Annotation keeps the samples its position rules measured from (range_x, blame_x and their kin), and version 15
    # no longer reads a Demon Hunter's souls as signs of life. One cached by version 14, and findings keyed on it, must
    # both miss.
    import hashlib

    from khadbot.encounter import digest as digest_mod
    from khadbot.encounter.analyst.review_graph import pull_cache_key
    from khadbot.encounter.annotate import AnnotationCache
    from khadbot.encounter.annotate import cache as cache_mod
    from khadbot.encounter.annotate.frame import ANNOTATION_COLUMNS, ANNOTATION_VERSION

    assert ANNOTATION_VERSION == 15
    assert {"range_x", "range_y", "range_map_id", "range_pos_age_ms", "blame_x", "blame_y", "blame_map_id"} <= set(
        ANNOTATION_COLUMNS
    )
    cache = AnnotationCache(tmp_path / "annotated")

    def sidecar() -> bytes:
        [meta] = [k for k in cache.blobs.list(cache.prefix) if k.endswith(".json")]
        data = cache.blobs.get(meta)
        assert data is not None
        return data

    def key(data: EncounterData) -> str:
        return pull_cache_key(data, "SYNTH01:1", model_id="m", version="v", depth="standard")

    with monkeypatch.context() as m:
        m.setattr(cache_mod, "ANNOTATION_VERSION", 14)
        m.setattr(digest_mod, "ANNOTATION_VERSION", 14)
        before = EncounterData(synth_ingested, enc_root=synth_enc_root, cache=cache)
        before.records("SYNTH01:1")
        old_sidecar, old_key = sidecar(), key(before)

    after = EncounterData(synth_ingested, enc_root=synth_enc_root, cache=cache)
    assert "range_x" in after.records("SYNTH01:1").annotated.frame.columns
    new_sidecar, new_key = sidecar(), key(after)
    assert b'"annotation_version":14' in old_sidecar and b'"annotation_version":15' in new_sidecar
    assert hashlib.sha256(old_sidecar).hexdigest() != hashlib.sha256(new_sidecar).hexdigest()
    assert old_key != new_key


def test_records_and_findings_key_miss_when_the_stored_pull_changes(synth_ingested, synth_enc_root):
    from khadbot.encounter.analyst.review_graph import pull_cache_key

    data = EncounterData(synth_ingested, enc_root=synth_enc_root)
    first = data.records("SYNTH01:1")
    key = pull_cache_key(data, "SYNTH01:1", model_id="m", version="v", depth="standard")

    # What a --refresh-meta does: rewrite the stored pull with a changed report-query field, same events.
    pull = next(p for p in synth_ingested.pulls("SYNTH01") if p.fight_id == 1)
    changed = pull.model_copy(update={"boss_hp_pct": 12.5})
    synth_ingested.write_pull(changed, synth_ingested.events(pull.pull_key), synth_ingested.events_hash(pull.pull_key))

    rebuilt = data.records("SYNTH01:1")
    assert rebuilt is not first
    assert rebuilt.digest.produced_from["pull_hash"] != first.digest.produced_from["pull_hash"]
    assert pull_cache_key(data, "SYNTH01:1", model_id="m", version="v", depth="standard") != key


def test_records_rebuild_when_a_registry_on_disk_changes(synth_ingested, synth_enc_root, tmp_path, monkeypatch):
    # Registries not passed in are reread from disk on every lookup, so an edit rebuilds the records.
    from khadbot.encounter import config_files

    path = tmp_path / "friendly_damage.yaml"
    path.write_text(yaml.safe_dump(SYNTH_FRIENDLY_DAMAGE), encoding="utf-8")
    monkeypatch.setattr(config_files, "DEFAULT_FRIENDLY_DAMAGE_PATH", path)
    data = EncounterData(synth_ingested, enc_root=synth_enc_root)
    first = data.records("SYNTH01:1")
    assert data.records("SYNTH01:1") is first

    edited = {"abilities": [{**SYNTH_FRIENDLY_DAMAGE["abilities"][0], "verified": False}]}
    path.write_text(yaml.safe_dump(edited), encoding="utf-8")
    rebuilt = data.records("SYNTH01:1")
    assert rebuilt is not first
    assert rebuilt.digest.produced_from["friendly_damage_hash"] != first.digest.produced_from["friendly_damage_hash"]


def test_records_rebuild_when_the_offensive_registry_on_disk_changes(
    synth_ingested, synth_enc_root, synth_defensive, synth_cooldown_builds, tmp_path, monkeypatch
):
    from khadbot.encounter import config_files

    path = tmp_path / "offensive_cooldowns.yaml"
    data = yaml.safe_load(SYNTH_OFFENSIVE_COOLDOWNS_FILE.read_text(encoding="utf-8"))
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(config_files, "DEFAULT_OFFENSIVE_COOLDOWNS_PATH", path)
    # The shipped cooldown-builds file names spells the synthetic registry lacks, so the synthetic one is passed.
    encounter_data = EncounterData(
        synth_ingested, enc_root=synth_enc_root, defensive=synth_defensive, cooldown_builds=synth_cooldown_builds
    )
    first = encounter_data.records("SYNTH01:1")
    assert encounter_data.records("SYNTH01:1") is first

    data["cooldowns"][1]["verified"] = True
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    rebuilt = encounter_data.records("SYNTH01:1")
    assert rebuilt is not first
    assert (
        rebuilt.digest.produced_from["offensive_cooldowns_hash"]
        != (first.digest.produced_from["offensive_cooldowns_hash"])
    )


def test_records_rebuild_when_the_utility_registry_on_disk_changes(
    synth_ingested, synth_enc_root, synth_defensive, synth_offensive, synth_cooldown_builds, tmp_path, monkeypatch
):
    from khadbot.encounter import config_files

    path = tmp_path / "utility_cooldowns.yaml"
    data = yaml.safe_load(SYNTH_UTILITY_COOLDOWNS_FILE.read_text(encoding="utf-8"))
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(config_files, "DEFAULT_UTILITY_COOLDOWNS_PATH", path)
    encounter_data = EncounterData(
        synth_ingested,
        enc_root=synth_enc_root,
        defensive=synth_defensive,
        offensive=synth_offensive,
        cooldown_builds=synth_cooldown_builds,
    )
    first = encounter_data.records("SYNTH01:1")
    assert encounter_data.records("SYNTH01:1") is first

    data["cooldowns"][1]["verified"] = True
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    rebuilt = encounter_data.records("SYNTH01:1")
    assert rebuilt is not first
    assert (
        rebuilt.digest.produced_from["utility_cooldowns_hash"] != first.digest.produced_from["utility_cooldowns_hash"]
    )


def test_utility_cast_refs_resolve(synth_data):
    cd = synth_data.resolve("ev:SYNTH01:1:cd:903002:3")
    assert (cd["spell_name"], cd["category"], cd["t_ms"]) == ("Synth Sprint", "utility", 40_000)


def test_records_cache_is_bounded(synth_ingested, synth_enc_root, synth_defensive):
    data = EncounterData(synth_ingested, enc_root=synth_enc_root, defensive=synth_defensive, max_cached=1)
    first = data.records("SYNTH01:1")
    data.records("SYNTH01:2")
    assert data.records("SYNTH01:1") is not first


def test_records_unknown_pull(synth_data):
    with pytest.raises(KeyError):
        synth_data.records("SYNTH01:9")
    assert synth_data.pull("garbage") is None


# ===========================================================================
# Numbers in claims
# ===========================================================================


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("took 1,234 damage", ["1,234"]),
        ("died at 12.4s", ["12.4s"]),
        ("died 12.4 seconds in", ["12.4 seconds"]),
        ("a 45% wipe", ["45%"]),
        ("Healbot2 and p2 and 3rd", []),
        ("at 2:14 into the pull", ["2:14"]),
        ("hit for 1.2k then 3M", ["1.2k", "3M"]),
        ("lasted 250ms", ["250ms"]),
        ("see ev:SYNTH01:1:death:2 for 8 hits", ["8"]),
        ("values 3,4 and 1,234,567.", ["3", "4", "1,234,567"]),
        ("v1.2 build", []),
        ("overkill -5", ["-5"]),
    ],
)
def test_extract_numbers(text, expected):
    assert extract_numbers(text) == expected


def test_claim_number_units():
    by_text = {n.text: n for n in claim_numbers("1,234 at 12.4s, 2:14, 45%, 1.2k, 3m, 250ms, 7 secs")}
    assert (by_text["1,234"].value, by_text["1,234"].unit, by_text["1,234"].decimals) == (1234, "", 0)
    assert (by_text["12.4s"].value, by_text["12.4s"].unit, by_text["12.4s"].decimals) == (12.4, "s", 1)
    assert (by_text["2:14"].value, by_text["2:14"].unit) == (134, "s")
    assert by_text["45%"].unit == "%"
    assert (by_text["1.2k"].value, by_text["1.2k"].unit) == (1.2, "k")
    assert by_text["3m"].unit == "m"
    assert by_text["250ms"].unit == "ms"
    assert (by_text["7 secs"].value, by_text["7 secs"].unit) == (7, "s")


def test_numeric_values_walks_records():
    record = {"a": 1, "b": [2.5, {"c": 3}], "flag": True, "none": None, "name": "Healbot2", "ref": "ev:X:7:death:3"}
    assert numeric_values(record) == {1.0, 2.5, 3.0, 2.0, 7.0}


@pytest.mark.parametrize(
    ("claim", "values", "ok"),
    [
        ("took 114,000", {114000}, True),
        ("took 114,001", {114000}, False),
        ("died at 23.0s", {23000}, True),
        ("died at 23s", {23400}, True),  # rounds to the claim's precision
        ("died at 23.4s", {23000}, False),
        ("died at 8.9s", {8900}, True),
        ("a 10s window", {10}, True),  # already in seconds
        ("35.0% boss health", {35.0}, True),
        ("9.9% of damage", {9.94}, True),
        ("9.9% of damage", {9.96}, False),
        ("114k damage", {114000}, True),
        ("1.2m damage", {1_150_000}, True),
        ("1.2m damage", {1_100_000}, False),
        ("at 0:08", {8000}, True),
        ("lasted 250ms", {250}, True),
        ("lasted 250ms", {250000}, False),
    ],
)
def test_number_supported(claim, values, ok):
    (number,) = claim_numbers(claim)
    assert number_supported(number, {float(v) for v in values}) is ok
