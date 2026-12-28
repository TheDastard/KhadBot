"""
tests/unit/encounter/scene/test_drops.py

``encounter.scene``'s drops on made-up rows: what ends a debuff, where its carrier stood, and the encounter file's
``then`` as the switch.
"""

from __future__ import annotations

from helpers.encounter.scene_rows import ADD, ALICE, BOB, BOSS, PULL_MS, _row, scene

from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.annotate.failures import BLAME_POSITION_MAX_AGE_MS
from khadbot.encounter.config_files import ReplayOutcome, ReplayView, ReplayViewDebuff
from khadbot.encounter.scene import PullScene
from khadbot.encounter.scene.models import Spot

ROT = 900_801


def _view(*when: str, effect: str = "drop") -> ReplayView:
    then = ReplayOutcome(effect=effect, when=list(when), label="Drops rot")  # type: ignore[arg-type]
    debuff = ReplayViewDebuff(
        mechanic_id="rot",
        name="Rot",
        dispellable=True,
        lasts_ms=10_000,
        no_fixed_length=False,
        then=then,
        radius=None,
        stack_limit=None,
        tank_stacks=None,
    )
    return ReplayView(debuffs={ROT: debuff})


def _on(t: int, player: int = ALICE) -> dict:
    return _row(t, "Debuffs", "applydebuff", BOSS, player, ROT)


def _off(t: int, player: int = ALICE) -> dict:
    return _row(t, "Debuffs", "removedebuff", BOSS, player, ROT)


def _dispel(t: int, player: int = ALICE) -> dict:
    return _row(t, "Dispels", "dispel", BOB, player, 900_802, extra_ability_id=ROT)


def _died(t: int, player: int = ALICE) -> dict:
    return _row(t, "Deaths", "death", None, player, None)


AT = [(9_900, ALICE, None, 12_345, -6_789, 7), (0, BOSS, None, 0, 0, 7), (0, ADD, 1, 0, 0, 7)]


def _drops(*rows: dict, view: ReplayView | None = None) -> PullScene:
    return scene(*rows, positions=AT, replay=view or _view("expiry"))


def test_a_removal_drops_where_the_carrier_stood():
    [drop] = _drops(_on(1_000), _off(10_000)).drops
    assert (drop.t_ms, drop.player_id, drop.ability_id, drop.mechanic_id, drop.by) == (
        10_000,
        ALICE,
        ROT,
        "rot",
        "expiry",
    )
    x, y = to_world(12_345, -6_789)
    assert drop.at == Spot(x=round(x, 1), y=round(y, 1), uimap_id=7)
    assert drop.event_ref == "ev:MADEUP01:1:event:1"


def test_a_position_too_old_places_nothing():
    [drop] = _drops(_on(1_000), _off(30_000)).drops
    assert drop.at is None


def test_the_carriers_place_is_their_latest_sample_up_to_the_blame_age():
    # The limit is the one blame positions use, longer than a marker's; of two samples at one moment the later row wins.
    positions = [(9_900, ALICE, None, 100, 100, 7), (9_900, ALICE, None, 200, 100, 7), *AT[1:]]

    def places(removed_ms: int) -> Spot | None:
        [drop] = scene(_on(1_000), _off(removed_ms), positions=positions, replay=_view("expiry")).drops
        return drop.at

    x, y = to_world(200, 100)
    assert places(9_900 + BLAME_POSITION_MAX_AGE_MS) == Spot(x=round(x, 1), y=round(y, 1), uimap_id=7)
    assert places(9_901 + BLAME_POSITION_MAX_AGE_MS) is None


def test_a_dispel_drops_only_when_the_file_says_it_does():
    rows = [_on(1_000), _off(4_000), _dispel(4_000)]
    assert _drops(*rows).drops == []
    assert [d.by for d in _drops(*rows, view=_view("expiry", "dispel")).drops] == ["dispel"]
    assert [d.by for d in _drops(*rows, view=_view("dispel")).drops] == ["dispel"]
    assert _drops(_on(1_000), _off(10_000), view=_view("dispel")).drops == []


def test_a_dispel_of_another_player_or_at_another_time_is_not_this_ones():
    rows = [_on(1_000), _off(4_000), _dispel(4_000, BOB), _dispel(8_000)]
    assert [d.by for d in _drops(*rows).drops] == ["expiry"]


def test_a_carrier_that_died_and_a_debuff_still_on_give_no_drop():
    assert _drops(_on(1_000), _off(5_000), _died(5_100)).drops == []
    assert _drops(_on(1_000)).drops == []
    assert _drops(_on(50_000), _off(PULL_MS)).drops == []  # the pull's end took it off
    assert [d.player_id for d in _drops(_on(1_000), _off(5_000), _died(9_000)).drops] == [ALICE]


def test_one_gone_early_or_put_straight_back_on_drops_all_the_same():
    assert [d.t_ms for d in _drops(_on(1_000), _off(4_000), _on(4_050), _off(14_050)).drops] == [4_000, 14_050]


def test_rows_cut_short_still_give_the_drops_the_log_shows():
    body = scene(_on(1_000), _off(10_000), positions=AT, replay=_view("expiry"), truncated=["Debuffs", "Dispels"])
    assert [d.by for d in body.drops] == ["expiry"]


def test_a_debuff_that_leaves_nothing_behind_gives_no_drop():
    assert _drops(_on(1_000), _off(10_000), view=_view("expiry", effect="explode")).drops == []
    assert scene(_on(1_000), _off(10_000)).drops == []


def test_rows_cut_short_are_a_gap():
    gaps = scene(truncated=["Debuffs"]).gaps
    assert [(g.reason, g.partial) for g in gaps if g.section == "drops"] == [("truncated", False)]
