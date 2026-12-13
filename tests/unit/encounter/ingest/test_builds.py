"""
tests/unit/encounter/ingest/test_builds.py

Players' builds (CombatantInfo) through fetch, normalize, the store and ingest: the spec and its batching, the
``PlayerBuild`` mapping, the events frame left as it was, the store round trip (absent is not empty), splitting the
recorded batch stream by fight, offline ingest of a cache without the spec, and the builds of a recorded fixture pull
(skipped when the Git LFS pages are not pulled).
"""

from __future__ import annotations

import shutil

import orjson
import pytest
from helpers.encounter.events import make_pull
from helpers.encounter.real_fixtures import REAL_REPORTS, WCL_FIXTURES
from helpers.encounter.synth import FIXTURES

from khadbot.config import EncounterConfig
from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import (
    BATCHED_SPEC_KEYS,
    DEFAULT_SPECS,
    OFFLINE_OPTIONAL_SPEC_KEYS,
    RawPageCache,
    fetch_batch,
    specs_for,
)
from khadbot.encounter.ingest.normalize import (
    BUILDS_SPEC_KEY,
    events_hash,
    normalize_builds,
    normalize_pull,
    parse_report_meta,
)
from khadbot.encounter.models import AuraAtStart, FetchSpec, PlayerBuild
from khadbot.encounter.store import ParquetEventStore, builds_hash, empty_events

CODE = "SYNTH01"
BUILDS_SPEC = FetchSpec(data_type="CombatantInfo")


def _info(actor: int, **kw) -> dict:
    return {"timestamp": 1_000, "type": "combatantinfo", "fight": 1, "sourceID": actor, **kw}


# ===========================================================================
# The spec
# ===========================================================================


def test_combatant_info_is_fetched_unfiltered_batched_and_offline_optional():
    assert BUILDS_SPEC in DEFAULT_SPECS
    assert BUILDS_SPEC_KEY == BUILDS_SPEC.key == "CombatantInfo"
    assert BUILDS_SPEC.key in BATCHED_SPEC_KEYS and BUILDS_SPEC.key in OFFLINE_OPTIONAL_SPEC_KEYS
    spec = next(s for s in specs_for([1], [2], [3]) if s.key == "CombatantInfo")
    assert spec.filter_expression is None and spec.hostility == "Friendlies"


# ===========================================================================
# normalize_builds
# ===========================================================================


def test_builds_map_talents_sets_and_auras_per_player():
    page = {
        "data": [
            _info(
                7,
                specID=73,
                talentTree=[{"id": 112188, "rank": 1, "nodeID": 90261}, {"id": 5, "rank": 2, "nodeID": 6}],
                gear=[{"id": 1, "setID": 2067}, {"id": 2, "setID": 2067}, {"id": 3}, {"id": 4, "setID": 2070}],
                # An external buff from player 3, the player's own twice (one aura, two entries), and no source.
                auras=[
                    {"source": 7, "ability": 6673, "stacks": 1},
                    {"source": 3, "ability": 1126, "stacks": 1},
                    {"source": 7, "ability": 6673, "stacks": 1},
                    {"ability": 999},
                ],
            ),
            _info(2, specID=None),  # no talents, gear or auras: an empty build, not a missing one
            _info(7, specID=1),  # a second event for the same player: the first is kept
            {"timestamp": 1_000, "type": "cast", "sourceID": 9, "abilityGameID": 1},  # not a build
        ]
    }
    builds = normalize_builds([page])
    assert [b.actor_id for b in builds] == [2, 7]
    assert builds[0] == PlayerBuild(actor_id=2, spec_id=None)
    assert builds[1] == PlayerBuild(
        actor_id=7,
        spec_id=73,
        talents={5: 2, 112188: 1},
        sets={2067: 2, 2070: 1},
        auras_at_start=[
            AuraAtStart(spell_id=999, source_id=None),
            AuraAtStart(spell_id=1126, source_id=3),
            AuraAtStart(spell_id=6673, source_id=7),
        ],
    )


def test_no_pages_or_rows_give_no_builds():
    assert normalize_builds([]) == []
    assert normalize_builds([{"data": [], "nextPageTimestamp": None}]) == []


def test_builds_never_enter_the_events_frame():
    meta = RawPageCache(FIXTURES / "wcl").report_meta(CODE)
    assert meta is not None
    pulls, actors = parse_report_meta(CODE, meta)
    pull = pulls[0]
    info = {"data": [_info(1, specID=9001, timestamp=pull.start_ms)]}
    assert normalize_pull(pull, actors, {"CombatantInfo": [info]}).equals(empty_events())
    damage = {"data": [{"timestamp": pull.start_ms + 5, "type": "damage", "sourceID": 10, "targetID": 1}]}
    alone = normalize_pull(pull, actors, {"DamageTaken": [damage]})
    assert events_hash(normalize_pull(pull, actors, {"DamageTaken": [damage], "CombatantInfo": [info]})) == (
        events_hash(alone)
    )


# ===========================================================================
# The store
# ===========================================================================


class TestStore:
    def test_round_trip_and_hash(self, tmp_path):
        store = ParquetEventStore(tmp_path / "events")
        pull = make_pull()
        builds = [PlayerBuild(actor_id=5, spec_id=1, talents={3: 1}), PlayerBuild(actor_id=2, spec_id=None)]
        store.write_pull(pull, empty_events(), "h", builds=builds)
        assert store.builds(pull.pull_key) == sorted(builds, key=lambda b: b.actor_id)
        assert store.builds_hash(pull.pull_key) == builds_hash(builds) == builds_hash(list(reversed(builds)))
        assert store.stored_pull(pull.pull_key).builds_hash == builds_hash(builds)

    def test_absent_builds_read_as_none_and_empty_as_empty(self, tmp_path):
        store = ParquetEventStore(tmp_path / "events")
        pull = make_pull()
        store.write_pull(pull, empty_events(), "h", builds=[])
        assert store.builds(pull.pull_key) == [] and store.builds_hash(pull.pull_key) is not None
        # Rewritten from a fetch without CombatantInfo: the stale builds object goes too.
        store.write_pull(pull, empty_events(), "h")
        assert store.builds(pull.pull_key) is None and store.builds_hash(pull.pull_key) is None
        assert not list((tmp_path / "events").rglob("builds/*.json"))
        assert store.builds("NOPE:1") is None

    def test_a_record_stored_before_builds_has_none(self, tmp_path):
        store = ParquetEventStore(tmp_path / "events")
        pull = make_pull()
        store.write_pull(pull, empty_events(), "h", builds=[PlayerBuild(actor_id=1, spec_id=1)])
        pulls_json = next((tmp_path / "events").rglob("pulls.json"))
        records = orjson.loads(pulls_json.read_bytes())
        for rec in records:
            del rec["builds_hash"]
        pulls_json.write_bytes(orjson.dumps(records))
        assert store.builds_hash(pull.pull_key) is None and store.builds(pull.pull_key) is None


# ===========================================================================
# Ingest
# ===========================================================================


async def test_synth_ingest_stores_each_players_build(synth_ingested):
    builds = synth_ingested.builds(f"{CODE}:1")
    assert builds is not None and [b.actor_id for b in builds] == [1, 2, 3, 4, 5]
    healer = builds[1]
    # The healer's talents grant the raid defensive Link Totem (900301) and the offensive Battle Cry (902001).
    assert {910301, 912001} <= set(healer.talents) and healer.sets == {9100: 4}
    assert healer.auras_at_start == [AuraAtStart(spell_id=900020, source_id=2)]


async def test_a_repeat_ingest_writes_nothing_and_dropping_the_spec_drops_the_builds(synth_ingest_kwargs, tmp_path):
    first = await ingest_report(CODE, **synth_ingest_kwargs)
    assert first.failed == {} and len(first.pulls) == 2
    again = await ingest_report(CODE, **synth_ingest_kwargs)
    assert again.pulls == [] and len(again.skipped) == 2

    # The same cache without CombatantInfo (a pull recorded before the spec existed) still ingests offline, and the
    # stored pulls lose their builds while their events stay the same.
    store = synth_ingest_kwargs["store"]
    hashes = {p.pull_key: store.events_hash(p.pull_key) for p in store.pulls(CODE)}
    for fight in (1, 2):
        shutil.rmtree(tmp_path / "raw" / CODE / str(fight) / "CombatantInfo")
    third = await ingest_report(CODE, **synth_ingest_kwargs)
    assert third.failed == {} and sorted(third.pulls) == sorted(hashes)
    for key, events in hashes.items():
        assert store.builds(key) is None and store.events_hash(key) == events


async def test_offline_ingest_without_the_spec_stores_no_builds(synth_ingest_kwargs, tmp_path):
    for fight in (1, 2):
        shutil.rmtree(tmp_path / "raw" / CODE / str(fight) / "CombatantInfo")
    result = await ingest_report(CODE, **synth_ingest_kwargs)
    assert result.failed == {}
    store = synth_ingest_kwargs["store"]
    assert [store.builds(key) for key in result.pulls] == [None, None]


# ===========================================================================
# Recorded fixtures
# ===========================================================================

BATCHED_REAL = "H7z1fqDXjRTFnbtg"
needs_lfs = pytest.mark.skipif(BATCHED_REAL not in REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")


@needs_lfs
async def test_the_recorded_batch_stream_splits_into_each_fights_recording(tmp_path):
    """The batch stream for fights 10 and 15, split by ``fight``, holds the rows each fight's own recording holds."""
    fixtures = RawPageCache(WCL_FIXTURES)
    meta = fixtures.report_meta(BATCHED_REAL)
    assert meta is not None
    pulls = [p for p in parse_report_meta(BATCHED_REAL, meta)[0] if p.fight_id in (10, 15)]
    cache = RawPageCache(tmp_path / "raw")
    for index, page in enumerate(fixtures.batch_pages(BATCHED_REAL, BUILDS_SPEC, [10, 15])):
        cache.write_batch_page(BATCHED_REAL, BUILDS_SPEC, [10, 15], index, page)
    cache.mark_batch_complete(BATCHED_REAL, BUILDS_SPEC, [10, 15])

    # The stream is complete, so no request is made and no client is needed.
    client = None
    truncated = await fetch_batch(
        client,  # type: ignore[arg-type]
        cache,
        BATCHED_REAL,
        pulls,
        BUILDS_SPEC,
        cfg=EncounterConfig(),
        max_retries=0,
    )
    assert truncated == {10: False, 15: False}
    for pull in pulls:
        split = normalize_builds(cache.pages(BATCHED_REAL, pull.fight_id, BUILDS_SPEC))
        recorded = normalize_builds(fixtures.pages(BATCHED_REAL, pull.fight_id, BUILDS_SPEC))
        assert split == recorded and len(split) == len(pull.friendly_player_ids)


@pytest.mark.skipif("trMgApZCVYkv3jdq" not in REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")
def test_a_recorded_pull_has_every_players_build(real_events):
    store = ParquetEventStore(real_events / "events")
    pull = next(p for p in store.pulls("trMgApZCVYkv3jdq") if p.fight_id == 18)
    builds = store.builds(pull.pull_key)
    assert builds is not None and sorted(b.actor_id for b in builds) == sorted(pull.friendly_player_ids)
    # A Protection Warrior (spec 73) with Rallying Cry's talent node entry, wearing four pieces of one set.
    warrior = next(b for b in builds if b.actor_id == 56)
    assert warrior.spec_id == 73 and warrior.talents[112188] == 1 and warrior.sets[2067] == 4
    # Battle Shout, cast by that warrior, is up on another player when the pull starts.
    mage = next(b for b in builds if b.actor_id == 60)
    assert AuraAtStart(spell_id=6673, source_id=56) in mage.auras_at_start
