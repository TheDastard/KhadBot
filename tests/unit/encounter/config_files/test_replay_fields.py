"""
tests/unit/encounter/config_files/test_replay_fields.py

A mechanic's ``replay`` block: what loads, what the replay view resolves it to per difficulty, and that it changes
nothing analysis computes, stores, fetches or sends to a model.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
import yaml
from helpers.encounter.review_fakes import P1, P2, kind_of, respond
from helpers.encounter.synth import SYNTH_ENCOUNTER_FILE, SYNTH_ENCOUNTER_ID, install_synth_encounter, synth_registries
from helpers.fake_scripts import calls, fake_model

from khadbot.encounter.analyst.query_tools import AnalystScope, get_digest_result, query_mechanic_result
from khadbot.encounter.analyst.review_graph import pull_cache_key, review
from khadbot.encounter.config_files import (
    REPLAY_LABEL_MAX_CHARS,
    ReplayView,
    encfile_hash,
    fetch_filter_inputs,
    load_replay_view,
    parse_encounter,
    pull_day,
    replay_hash,
)
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.encounter.models import AnalysisRequest
from khadbot.errors import ConfigurationError

HEROIC, MYTHIC = 4, 5


def _mechanic(ident: str = "froth", ability_ids: tuple[int, ...] = (900701, 900702), **kw: Any) -> dict:
    return {
        "id": ident,
        "name": ident.title(),
        "difficulties": ["heroic", "mythic"],
        "ability_ids": list(ability_ids),
        "kind": "debuff",
        **kw,
    }


def _file(*mechanics: dict) -> dict:
    return {
        "encounter_id": SYNTH_ENCOUNTER_ID,
        "name": "Synthetic Boss",
        "zone": {"id": 9000, "name": "Synthetic Citadel"},
        "file_version": 1,
        "phases": [{"id": "p1", "name": "P1", "difficulties": ["heroic", "mythic"], "start": {"trigger": "pull"}}],
        "mechanics": list(mechanics),
    }


def _debuff(**kw: Any) -> dict:
    return {"replay": {"debuffs": [{"ability_id": 900701, **kw}]}}


@pytest.fixture
def view_of(tmp_path):
    root = tmp_path / "encounters"

    def view(data: dict, difficulty: int | None = HEROIC) -> ReplayView:
        install_synth_encounter(root, yaml.safe_dump(data, sort_keys=False))
        return load_replay_view(SYNTH_ENCOUNTER_ID, difficulty, root)

    return view


# ---------------------------------------------------------------------------
# What the view resolves
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("authored", "heroic", "mythic"),
    [
        ({}, (None, False), (None, False)),
        ({"lasts_s": None}, (None, False), (None, False)),
        ({"lasts_s": 6}, (6000, False), (6000, False)),
        ({"lasts_s": 4.5}, (4500, False), (4500, False)),
        ({"lasts_s": {"heroic": 8, "mythic": 6}}, (8000, False), (6000, False)),
        ({"lasts_s": {"heroic": 8}}, (8000, False), (None, False)),
        ({"lasts_s": "no_fixed_length"}, (None, True), (None, True)),
        ({"lasts_s": {"heroic": 8, "mythic": "no_fixed_length"}}, (8000, False), (None, True)),
    ],
)
def test_length_is_told_apart_per_difficulty(view_of, authored, heroic, mythic):
    data = _file(_mechanic(**_debuff(**authored)))
    for difficulty, expected in ((HEROIC, heroic), (MYTHIC, mythic)):
        debuff = view_of(data, difficulty).debuffs[900701]
        assert (debuff.lasts_ms, debuff.no_fixed_length) == expected


def test_each_ability_of_one_mechanic_has_its_own_fields(view_of):
    replay = {"debuffs": [{"ability_id": 900701, "lasts_s": 2}, {"ability_id": 900702, "lasts_s": 8}]}
    debuffs = view_of(_file(_mechanic(replay=replay))).debuffs
    assert {i: d.lasts_ms for i, d in debuffs.items()} == {900701: 2000, 900702: 8000}
    assert {(d.mechanic_id, d.name, d.dispellable) for d in debuffs.values()} == {("froth", "Froth", False)}


@pytest.mark.parametrize(("kind", "says", "expected"), [("dispel", False, False), ("debuff", True, True)])
def test_a_debuff_can_differ_from_its_mechanic_on_dispels(view_of, kind, says, expected):
    replay = {"debuffs": [{"ability_id": 900701, "dispellable": says}, {"ability_id": 900702}]}
    debuffs = view_of(_file(_mechanic(kind=kind, replay=replay))).debuffs
    assert {i: d.dispellable for i, d in debuffs.items()} == {900701: expected, 900702: kind == "dispel"}


def test_outcome_sizes_and_their_sources(view_of):
    authored = _debuff(
        then={"effect": "drop", "when": ["expiry", "dispel"], "label": "Drops cyst", "mark": "Cyst"},
        radius={"yd": 4.5, "source": "the description"},
        stack_limit={"stacks": 9, "outcome": "kills", "source": "the description", "verified": True},
    )
    debuff = view_of(_file(_mechanic(kind="dispel", **authored))).debuffs[900701]
    assert debuff.dispellable
    assert debuff.then is not None
    assert (debuff.then.effect, debuff.then.when) == ("drop", ["expiry", "dispel"])
    assert (debuff.then.label, debuff.then.mark) == ("Drops cyst", "Cyst")
    assert debuff.radius is not None and debuff.stack_limit is not None
    assert (debuff.radius.yd, debuff.radius.source, debuff.radius.verified) == (4.5, "the description", False)
    assert (debuff.stack_limit.stacks, debuff.stack_limit.verified) == (9, True)
    assert debuff.tank_stacks is None


@pytest.mark.parametrize(
    ("failure", "tank", "expected"),
    [
        ({"rule": "debuff_stacks_gt", "value": 11}, {}, ("Froth", 11)),
        ({"rule": "debuff_stacks_gt", "value": 1}, {"label": "Fangs"}, ("Fangs", 1)),
        ({"rule": "any_hit"}, {}, ("Froth", None)),
        (None, {}, ("Froth", None)),
    ],
)
def test_tank_stack_limit_comes_from_the_failure_rule(view_of, failure, tank, expected):
    mechanic = _mechanic(**_debuff(tank_stacks=tank))
    if failure:
        mechanic.update(failure=failure, description="Synthetic.")
    stacks = view_of(_file(mechanic)).debuffs[900701].tank_stacks
    assert stacks is not None
    assert (stacks.label, stacks.limit) == expected


def test_soak_count_comes_from_the_rule_without_a_replay_block(view_of):
    rule = {"rule": "soak_count_lt", "value": 5, "phases": ["p1"]}
    view = view_of(_file(_mechanic(kind="soak", failure=rule, description="Synthetic."), _mechanic("other", (900703,))))
    assert {i: (s.mechanic_id, s.needed, s.phases) for i, s in view.soaks.items()} == {
        900701: ("froth", 5, ["p1"]),
        900702: ("froth", 5, ["p1"]),
    }
    assert view.debuffs == {} and view.frontals == {}


@pytest.mark.parametrize(
    ("failure", "meant_for"),
    [
        ({"rule": "hits_on_non_target", "ms": 2000}, "target"),
        ({"rule": "hits_on_non_tank", "ms": 8000}, "target"),
        ({"rule": "soak_count_lt", "value": 5}, "soakers"),
        ({"rule": "any_hit"}, None),
        (None, None),
    ],
)
def test_frontal_says_who_belongs_in_it_from_the_failure_rule(view_of, failure, meant_for):
    cone = {"angle_deg": 90, "range_yd": 40, "source": "synthetic"}
    mechanic = _mechanic(replay={"frontal": {"ability_id": 900702, "cone": cone}})
    if failure:
        mechanic.update(failure=failure, description="Synthetic.")
    frontal = view_of(_file(mechanic)).frontals[900702]
    assert frontal.meant_for == meant_for
    assert frontal.cone is not None
    assert (frontal.cone.angle_deg, frontal.cone.range_yd, frontal.cone.verified) == (90, 40, False)


def test_frontal_without_a_cone_is_still_a_frontal(view_of):
    view = view_of(_file(_mechanic(replay={"frontal": {"ability_id": 900701}})))
    assert view.frontals[900701].cone is None


@pytest.mark.parametrize("aim", ["facing", "cast_target", "melee_target", {"marked_by": 900701}, None])
def test_frontal_says_what_aims_it(view_of, aim):
    frontal = {"ability_id": 900702} | ({"aim": aim} if aim else {})
    served = view_of(_file(_mechanic(replay={"frontal": frontal}))).frontals[900702]
    assert served.model_dump()["aim"] == aim


def test_view_is_empty_without_a_file_or_entries_and_is_built_once(view_of, tmp_path):
    data = _file(_mechanic(**_debuff(lasts_s=6)))
    first = view_of(data)
    assert load_replay_view(SYNTH_ENCOUNTER_ID, HEROIC, tmp_path / "encounters") is first
    empty = ReplayView()
    for difficulty in (1, 3, None):
        assert load_replay_view(SYNTH_ENCOUNTER_ID, difficulty, tmp_path / "encounters") == empty
    assert load_replay_view(SYNTH_ENCOUNTER_ID, HEROIC, tmp_path / "nothing") == empty
    assert view_of(_file(_mechanic(**_debuff(lasts_s=10)))).debuffs[900701].lasts_ms == 10_000


# ---------------------------------------------------------------------------
# What hotfixes changed
# ---------------------------------------------------------------------------


@pytest.fixture
def on_day(tmp_path, view_of):
    def on(debuff: dict, day: date | None, difficulty: int = HEROIC):
        view_of(_file(_mechanic(replay={"debuffs": [{"ability_id": 900701, **debuff}]})))
        return load_replay_view(SYNTH_ENCOUNTER_ID, difficulty, tmp_path / "encounters", day).debuffs[900701]

    return on


TWICE = {
    "lasts_s": 4,
    "radius": {"yd": 6, "source": "now"},
    "was": [
        {"before": "2026-09-01", "lasts_s": 16, "stack_limit": {"stacks": 5, "outcome": "kills", "source": "then"}},
        {"before": "2026-10-13", "lasts_s": 12, "radius": {"yd": 8, "source": "then"}},
    ],
}


@pytest.mark.parametrize(
    ("day", "lasts_ms", "yd", "stacks"),
    [
        (date(2026, 8, 31), 16_000, 8, 5),  # both changes were still to come
        (date(2026, 9, 1), 12_000, 8, None),
        (date(2026, 10, 12), 12_000, 8, None),
        (date(2026, 10, 13), 4_000, 6, None),
        (None, 4_000, 6, None),  # a pull whose day isn't known: as it is now
    ],
)
def test_a_pull_gets_the_values_of_its_day(on_day, day, lasts_ms, yd, stacks):
    debuff = on_day(TWICE, day)
    assert (debuff.lasts_ms, debuff.radius.yd) == (lasts_ms, yd)
    assert (debuff.stack_limit.stacks if debuff.stack_limit else None) == stacks


def test_a_change_on_one_difficulty_leaves_the_others(on_day):
    changed = {"lasts_s": {"heroic": 4, "mythic": 5}, "was": [{"before": "2026-09-01", "lasts_s": {"mythic": 6}}]}
    early = date(2026, 8, 1)
    assert [on_day(changed, early, d).lasts_ms for d in (HEROIC, MYTHIC)] == [4_000, 6_000]


def test_a_null_means_the_old_value_is_not_known(on_day):
    kills = {"stack_limit": {"stacks": 10, "outcome": "kills", "source": "s"}}
    old = {"before": "2026-09-01", "stack_limit": None, "lasts_s": None}
    debuff = on_day({"lasts_s": 6, **kills, "was": [old]}, date(2026, 8, 1))
    assert (debuff.stack_limit, debuff.lasts_ms, debuff.no_fixed_length) == (None, None, False)


def test_a_limit_can_burst_now_and_have_killed_before(on_day):
    now = {"stacks": 11, "outcome": "bursts", "burst_id": 900702, "source": "s"}
    then = {"before": "2026-09-01", "stack_limit": {"stacks": 9, "outcome": "kills", "source": "s"}}
    limits = [on_day({"stack_limit": now, "was": [then]}, day).stack_limit for day in (date(2026, 8, 1), None)]
    assert [(x.stacks, x.outcome, x.burst_id) for x in limits] == [(9, "kills", None), (11, "bursts", 900702)]


def test_a_limit_by_difficulty_is_that_difficultys_alone(on_day):
    def limit(stacks: int) -> dict:
        return {"stacks": stacks, "outcome": "kills", "source": "s"}

    now = {"heroic": limit(5), "mythic": limit(3)}
    was = [
        {"before": "2026-09-01", "stack_limit": {"mythic": None}},
        {"before": "2026-10-01", "stack_limit": {"mythic": limit(4)}},
    ]

    def stacks(debuff: dict, day: date | None) -> list[int | None]:
        limits = [on_day(debuff, day, d).stack_limit for d in (HEROIC, MYTHIC)]
        return [x.stacks if x else None for x in limits]

    dated = {"stack_limit": now, "was": was}
    assert stacks(dated, None) == [5, 3]
    assert stacks(dated, date(2026, 9, 15)) == [5, 4]
    assert stacks(dated, date(2026, 8, 1)) == [5, None]  # not known then
    assert stacks({"stack_limit": {"mythic": limit(3)}}, None) == [None, 3]  # left out: not authored


def test_a_pull_after_midnight_utc_is_still_the_evening_before():
    midnight = datetime(2026, 9, 1, tzinfo=UTC).timestamp() * 1000
    assert pull_day(midnight, 3_600_000) == date(2026, 8, 31)
    assert pull_day(midnight, 20 * 3_600_000) == date(2026, 9, 1)


def test_replay_hash_follows_what_the_view_holds(view_of):
    mythic_only = _mechanic("late", (900704,), difficulties=["mythic"], replay={"debuffs": [{"ability_id": 900704}]})

    def hashed(seconds: int, fix: str, other: dict) -> str:
        return replay_hash(view_of(_file(_mechanic(fix=fix, **_debuff(lasts_s=seconds)), other)))

    base = hashed(6, "Move.", mythic_only)
    assert hashed(6, "Run.", _mechanic("late", (900704,), difficulties=["mythic"])) == base
    assert hashed(8, "Move.", mythic_only) != base


JUDGED = {"failure": {"rule": "enemy_aura_applied"}, "description": "Synthetic."}


def test_enemy_buffs_are_the_judged_rules_and_the_listed_ones(view_of):
    listed = [
        {"ability_id": 900702, "kind": "enrage", "label": "Frenzy"},
        {"ability_id": 900999, "kind": "immunity"},  # no mechanic lists it
    ]
    data = _file(
        _mechanic(**JUDGED, replay={"enemy_buffs": listed}),
        _mechanic("veil", (900704,), replay={"enemy_buffs": [{"ability_id": 900998, "kind": "shield"}]}),
        _mechanic("bare", (900705,), **JUDGED),
    )
    buffs = view_of(data).enemy_buffs
    assert {i: (b.mechanic_id, b.judged, b.kind, b.label) for i, b in buffs.items()} == {
        900701: ("froth", True, None, None),
        900702: ("froth", True, "enrage", "Frenzy"),
        900999: ("froth", False, "immunity", None),
        900998: ("veil", False, "shield", None),
        900705: ("bare", True, None, None),
    }


@pytest.mark.parametrize("other", [900701, 900999])
def test_two_mechanics_cannot_claim_one_enemy_buff(other):
    first = _mechanic(replay={"enemy_buffs": [{"ability_id": 900999, "kind": "shield"}]})
    second = _mechanic("again", (900704,), replay={"enemy_buffs": [{"ability_id": other, "kind": "shield"}]})
    with pytest.raises(ConfigurationError, match=f"enemy buff {other} is in mechanics 'froth' and 'again'"):
        parse_encounter(_file(first, second))


# ---------------------------------------------------------------------------
# Bad blocks fail at load
# ---------------------------------------------------------------------------


def _limit(**kw: Any) -> dict:
    return {"debuffs": [{"ability_id": 900701, "stack_limit": kw}]}


KILLS_AT_5 = {"stacks": 5, "outcome": "kills", "source": "s"}


@pytest.mark.parametrize(
    ("replay", "match"),
    [
        ({"debuff": []}, "Extra inputs"),
        ({"debuffs": [{"ability_id": 900999}]}, "not in its 'ability_ids'.*900999"),
        ({"frontal": {"ability_id": 900999}}, "not in its 'ability_ids'.*900999"),
        ({"frontal": {"ability_id": 900701, "aim": {"marked_by": 900999}}}, "not in its 'ability_ids'.*900999"),
        ({"frontal": {"ability_id": 900701, "aim": "tank"}}, "frontal.aim"),
        ({"frontal": {"ability_id": 900701, "aim": {"marked": 900701}}}, "frontal.aim"),
        ({"debuffs": [{"ability_id": 900701}, {"ability_id": 900701}]}, "duplicate 'ability_id'"),
        ({"enemy_buffs": [{"ability_id": 900999}]}, "enemy_buffs.0.kind"),
        ({"enemy_buffs": [{"ability_id": 900999, "kind": "buff"}]}, "shield"),
        ({"enemy_buffs": [{"ability_id": 900999, "kind": "shield", "label": "veil"}]}, "starts with a capital"),
        (
            {"enemy_buffs": [{"ability_id": 900999, "kind": "shield"}, {"ability_id": 900999, "kind": "enrage"}]},
            "duplicate 'ability_id' in 'enemy_buffs'",
        ),
        ({"debuffs": [{"ability_id": 900701, "lasts_s": 0}]}, "greater than 0"),
        ({"debuffs": [{"ability_id": 900701, "lasts_s": "varies"}]}, "no_fixed_length"),
        ({"debuffs": [{"ability_id": 900701, "lasts_s": {"mythic": -1}}]}, "greater than 0"),
        ({"debuffs": [{"ability_id": 900701, "lasts_s": {"epic": 6}}]}, "epic"),
        ({"debuffs": [{"ability_id": 900701, "lasts_s": {"normal": 6}}]}, "entry doesn't apply to: normal"),
        (_limit(normal=KILLS_AT_5), "'stack_limit' of 900701 names difficulties the entry doesn't apply to: normal"),
        (
            {
                "debuffs": [
                    {"ability_id": 900701, "was": [{"before": "2026-09-01", "stack_limit": {"lfr": KILLS_AT_5}}]}
                ]
            },
            "'stack_limit' of 900701 names difficulties the entry doesn't apply to: lfr",
        ),
        (_limit(heroic={"stacks": 5, "outcome": "kills"}), "stack_limit.by_difficulty.heroic.source: Field required"),
        ({"debuffs": [{"ability_id": 900701, "was": [{"before": "2026-09-01"}]}]}, "names no changed field"),
        ({"debuffs": [{"ability_id": 900701, "was": [{"lasts_s": 6}]}]}, "before"),
        (
            {"debuffs": [{"ability_id": 900701, "was": [{"before": "2026-09-01", "lasts_s": {"normal": 6}}]}]},
            "entry doesn't apply to: normal",
        ),
        (
            {
                "debuffs": [
                    {
                        "ability_id": 900701,
                        "was": [{"before": "2026-09-02", "lasts_s": 6}, {"before": "2026-09-01", "lasts_s": 5}],
                    }
                ]
            },
            "earliest first",
        ),
        (
            {
                "debuffs": [
                    {
                        "ability_id": 900701,
                        "lasts_s": 6,
                        "merge": {"total": 6, "starts": [3]},
                        "was": [{"before": "2026-09-01", "lasts_s": 8}],
                    }
                ]
            },
            "can't change the 'lasts_s' of a 'merge'",
        ),
        ({"debuffs": [{"ability_id": 900701, "radius": {"yd": 4}}]}, "radius.source"),
        ({"debuffs": [{"ability_id": 900701, "radius": {"yd": 0, "source": "s"}}]}, "greater than 0"),
        ({"debuffs": [{"ability_id": 900701, "radius": {"yd": 4, "source": ""}}]}, "at least 1 character"),
        ({"debuffs": [{"ability_id": 900701, "radius": {"yd": 4, "source": "a\nb"}}]}, "one line"),
        (_limit(stacks=9, outcome="kills"), r"stack_limit.every_difficulty.source: Field required \[type"),
        (_limit(stacks=0, outcome="kills", source="s"), "greater than or equal to 1"),
        (_limit(stacks=9, source="s"), r"stack_limit.every_difficulty.outcome: Field required \[type"),
        (_limit(stacks=9, outcome="bursts", source="s"), "'burst_id' goes with outcome 'bursts'"),
        (_limit(stacks=9, outcome="kills", burst_id=900702, source="s"), "'burst_id' goes with outcome 'bursts'"),
        ({"frontal": {"ability_id": 900701, "cone": {"angle_deg": 90, "range_yd": 30}}}, "cone.source"),
        ({"frontal": {"ability_id": 900701, "cone": {"angle_deg": 361, "range_yd": 30, "source": "s"}}}, "360"),
        (
            {"frontal": {"ability_id": 900701, "cone": {"angle_deg": 90, "range_yd": 0, "source": "s"}}},
            "greater than 0",
        ),
    ],
)
def test_bad_block_names_the_file_and_the_mechanic(replay, match):
    with pytest.raises(ConfigurationError, match=match) as failed:
        parse_encounter(_file(_mechanic(replay=replay)), "boss.yaml")
    assert "boss.yaml" in str(failed.value) and "mechanic 'froth'" in str(failed.value)


@pytest.mark.parametrize(
    ("outcome", "match"),
    [
        ({"effect": "vanish"}, "then.effect"),
        ({"when": []}, "then.when"),
        ({"when": ["death"]}, "then.when"),
        ({"when": ["dispel", "dispel"]}, "duplicate value in 'when'"),
        ({"label": "waves"}, "starts with a capital"),
        ({"label": "W" * (REPLAY_LABEL_MAX_CHARS + 1)}, "at most 24 characters"),
        ({"label": " Waves"}, "one line"),
        ({"mark": "Pool"}, "'mark' is allowed on effect 'drop' only"),
        ({"effect": "drop", "mark": "pool"}, "starts with a capital"),
        ({"on": ["expiry"]}, "Extra inputs"),
    ],
)
def test_bad_outcome_names_the_file_and_the_mechanic(outcome, match):
    then = {"effect": "wave", "when": ["expiry"], "label": "Waves", **outcome}
    with pytest.raises(ConfigurationError, match=match) as failed:
        parse_encounter(_file(_mechanic(**_debuff(then=then))), "boss.yaml")
    assert "boss.yaml" in str(failed.value) and "mechanic 'froth'" in str(failed.value)


MERGE = {"total": 4, "starts": [1, 2, 3], "tick_id": 900702}


@pytest.mark.parametrize(
    ("merge", "lasts_s", "match"),
    [
        ({**MERGE, "starts": []}, 28, "at least 1 item"),
        ({**MERGE, "starts": [0, 4]}, 28, "greater than or equal to 1"),
        ({**MERGE, "starts": [1, 1, 3]}, 28, "duplicate value in 'starts'"),
        ({**MERGE, "starts": [1, 2]}, 28, None),
        ({**MERGE, "total": 9}, 28, "add up to 'total' 9"),
        ({"total": 4, "starts": [1, 3]}, 28, "'tick_id' is required"),
        ({"total": 2, "starts": [1]}, 28, None),
        ({**MERGE, "tick_id": 900999}, 28, "not in its 'ability_ids'.*900999"),
        (MERGE, None, "'merge' of 900701 needs 'lasts_s' in seconds"),
        (MERGE, "no_fixed_length", "'merge' of 900701 needs 'lasts_s' in seconds"),
        (MERGE, {"heroic": 28}, "'merge' of 900701 needs 'lasts_s' in seconds"),
        (MERGE, {"heroic": 28, "mythic": 20}, None),
    ],
)
def test_a_merge_needs_starts_that_can_make_its_total_and_a_length(merge, lasts_s, match):
    data = _file(_mechanic(**_debuff(lasts_s=lasts_s, merge=merge)))
    if match is None:
        parse_encounter(data)
        return
    with pytest.raises(ConfigurationError, match=match):
        parse_encounter(data)


HEAD_COUNT = {"rule": "soak_count_lt", "value": 3}


@pytest.mark.parametrize(
    ("soak", "failure", "match"),
    [
        ({"ability_id": 900999}, None, "not in its 'ability_ids'.*900999"),
        ({"ability_id": 900701, "missed": "burst"}, None, None),
        ({"ability_id": 900701, "missed": "froth"}, None, "'missed' is 'froth', which is no other mechanic"),
        ({"ability_id": 900701, "missed": "typo"}, None, "'missed' is 'typo', which is no other mechanic"),
        ({"ability_id": 900701, "missed": "heroic_only"}, None, "mythic: .*'missed' is 'heroic_only'"),
        ({"ability_id": 900701, "max_players": 1}, None, "'max_players' needs a 'shared' soak"),
        ({"ability_id": 900701, "shared": True, "max_players": 1}, None, None),
        ({"ability_id": 900701, "max_players": 2}, HEAD_COUNT, "can't be under its 'soak_count_lt' value"),
        ({"ability_id": 900701, "max_players": 3}, HEAD_COUNT, None),
        ({"ability_id": 900701, "shared": False}, HEAD_COUNT, "makes the soak a 'shared' one"),
        ({"ability_id": 900701, "taken_as": "debuff"}, None, None),
        ({"ability_id": 900701, "taken_as": "debuff", "shared": True}, None, "not a 'shared' soak"),
        ({"ability_id": 900701, "taken_as": "debuff"}, HEAD_COUNT, "not a 'shared' soak"),
        ({"ability_id": 900701, "radius_yd": 4}, None, "Extra inputs"),  # standing near one is not soaking it
    ],
)
def test_a_soak_agrees_with_its_rule_and_names_a_mechanic_of_the_difficulty(soak, failure, match):
    more = {"failure": failure, "description": "Synthetic."} if failure else {}
    data = _file(
        _mechanic(replay={"soak": soak}, **more),
        _mechanic("burst", (900703,)),
        _mechanic("heroic_only", (900704,), difficulties=["heroic"]),
    )
    if match is None:
        parse_encounter(data)
        return
    with pytest.raises(ConfigurationError, match=match):
        parse_encounter(data)


def test_a_debuff_worsens_only_abilities_its_difficulties_list():
    other = _mechanic("strike", (900703,), difficulties=["heroic"])
    parse_encounter(_file(_mechanic(difficulties=["heroic"], **_debuff(worsens=[900703, 900702])), other))
    with pytest.raises(ConfigurationError, match=r"mythic: mechanic 'froth'.*'worsens'.*\[900703\]"):
        parse_encounter(_file(_mechanic(**_debuff(worsens=[900703])), other))
    with pytest.raises(ConfigurationError, match="at least 1 item"):
        parse_encounter(_file(_mechanic(**_debuff(worsens=[]))))


@pytest.mark.parametrize("dated", [False, True])
def test_a_burst_is_an_ability_its_difficulties_list(dated):
    limit = {"stack_limit": {"stacks": 9, "outcome": "bursts", "burst_id": 900703, "source": "s"}}
    froth = _debuff(**({"was": [{"before": "2026-09-01", **limit}]} if dated else limit))
    parse_encounter(_file(_mechanic(**froth), _mechanic("burst", (900703,))))
    with pytest.raises(ConfigurationError, match=r"mythic: mechanic 'froth'.*'burst_id'.*\[900703\]"):
        parse_encounter(_file(_mechanic(**froth), _mechanic("burst", (900703,), difficulties=["heroic"])))


def test_a_lowercase_tank_label_fails(tmp_path):
    with pytest.raises(ConfigurationError, match=r"mechanic 'froth'.*starts with a capital"):
        parse_encounter(_file(_mechanic(**_debuff(tank_stacks={"label": "fangs"}))))


def test_two_entries_of_a_difficulty_cannot_claim_one_debuff():
    data = _file(_mechanic(**_debuff(lasts_s=6)), _mechanic("again", (900701,), **_debuff(lasts_s=8)))
    with pytest.raises(ConfigurationError, match="ability 900701 is in mechanics 'froth' and 'again'"):
        parse_encounter(data)


# ---------------------------------------------------------------------------
# A replay block changes nothing that analysis computes, fetches, stores or sends to a model
# ---------------------------------------------------------------------------

MARKER = "Zzyzx"


def _with_replay(seconds: int) -> str:
    """The synthetic file with every replay field set on every mechanic, each text field carrying ``MARKER``."""
    data = yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))
    for mechanic in data["mechanics"]:
        ability = mechanic["ability_ids"][0]
        mechanic["replay"] = {
            "debuffs": [
                {
                    "ability_id": ability,
                    "lasts_s": {"mythic": seconds},
                    "dispellable": seconds > 6,
                    "then": {"effect": "drop", "when": ["expiry"], "label": f"{MARKER} drop", "mark": MARKER},
                    "radius": {"yd": seconds, "source": MARKER},
                    "stack_limit": {"stacks": seconds, "outcome": "kills", "source": MARKER},
                    "tank_stacks": {"label": f"{MARKER} stacks"},
                    "worsens": [ability],
                }
            ],
            "soak": {"ability_id": ability, "shared": True, "max_players": 20 + seconds},
            "frontal": {
                "ability_id": ability,
                "aim": {"marked_by": ability},
                "turns": "follows",
                "cone": {"angle_deg": 90, "range_yd": seconds, "source": MARKER},
            },
            "enemy_buffs": [{"ability_id": ability + 1000 + seconds, "kind": "shield", "label": f"{MARKER} buff"}],
        }
    return yaml.safe_dump(data, sort_keys=False)


def test_hashes_and_fetch_filter_ignore_the_block():
    bare = yaml.safe_load(SYNTH_ENCOUNTER_FILE.read_text(encoding="utf-8"))
    plain = parse_encounter(bare)
    assert "replay" not in plain.mechanics[0].model_dump()
    variants = [_with_replay(6), _with_replay(8)]
    for empty in (None, {}):
        variants.append(yaml.safe_dump({**bare, "mechanics": [{**m, "replay": empty} for m in bare["mechanics"]]}))

    def filters(enc):
        return fetch_filter_inputs(None, None, {enc.encounter_id: enc})

    for text in variants:
        enc = parse_encounter(yaml.safe_load(text))
        assert encfile_hash(enc) == encfile_hash(plain)
        assert encfile_hash(enc.for_difficulty("mythic")) == encfile_hash(plain.for_difficulty("mythic"))
        assert filters(enc) == filters(plain)


async def test_a_replay_block_changes_no_record_digest_tool_result_prompt_or_cache_key(
    synth_ingested, tmp_path, role_fakes
):
    root = tmp_path / "enc"
    model = fake_model(respond, model_name="model-a")
    role_fakes["analyst"] = model
    findings = SqliteFindingsStore(tmp_path / "khadbot.sqlite")
    request = AnalysisRequest(request_id="abcdef0123456789", question="What repeats?", pulls=[P1, P2])

    def data() -> EncounterData:
        return EncounterData(synth_ingested, enc_root=root, **synth_registries())

    def snapshot() -> dict:
        current = data()
        scope = AnalystScope(data=current, pulls=[P1, P2])
        out: dict = {}
        for pull in (P1, P2):
            r = current.records(pull)
            out[pull] = {
                "key": pull_cache_key(current, pull, model_id="m", version="v", depth="standard"),
                # ``produced_from`` in the digest is what keys the stored records.
                "digest": r.digest.model_dump_json(),
                "digest_tool": get_digest_result(scope, pull).model_dump_json(),
                "mechanic_tool": [
                    query_mechanic_result(scope, pull, m.mechanic_id).model_dump_json() for m in r.mechanics
                ],
                "resolved": [current.resolve(ref) for ref in (f"ev:{pull}:pull", *(m.ref for m in r.mechanics))],
            }
        return out

    install_synth_encounter(root)
    before = snapshot()
    await review(request, store=data(), findings=findings)
    install_synth_encounter(root, _with_replay(6))
    calls(model).clear()

    after = snapshot()
    await review(request, store=data(), findings=findings)

    assert load_replay_view(SYNTH_ENCOUNTER_ID, MYTHIC, root).debuffs  # the block was there to leak
    assert after == before
    assert MARKER not in repr(after)
    assert [kind_of(msgs) for _, msgs in calls(model)] == ["synthesis"]  # both pulls' findings were cached
    assert MARKER not in repr(calls(model))
