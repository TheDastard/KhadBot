"""
tests/unit/encounter/analysis/test_debuff_waits.py

Who dispelled each debuff a mechanic limits the time of, on small hand-written pulls.
"""

from __future__ import annotations

from types import SimpleNamespace

from helpers.encounter.events import BOSS, make_actors, make_events, make_pull

from khadbot.encounter.analysis.debuff_waits import dispelled_by
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Actor

CURSE, OTHER, CLEANSE = 900_601, 900_602, 900_701
HEALER, TOTEM = 2, 20
ACTORS = [
    *make_actors(),
    Actor(actor_id=TOTEM, name="Totem", kind="pet", wcl_type="Pet", sub_type="Pet", owner_id=HEALER, game_id=9),
]


def found(rows: list[dict], rule: str = "debuff_duration_gt") -> dict[tuple[int, int], int]:
    """``dispelled_by`` of a mechanic that allows its debuff 5 s, by occurrence and player."""
    mythic = {"difficulties": ["mythic"]}
    enc = EncounterFile.model_validate(
        {
            "encounter_id": 90001,
            "name": "Synthetic Boss",
            "zone": {"id": 9000, "name": "Synthetic Citadel"},
            "file_version": 1,
            "phases": [{"id": "p1", "name": "Phase 1", "start": {"trigger": "pull"}, **mythic}],
            "mechanics": [
                {"id": "m", "name": "M", "ability_ids": [CURSE], "kind": "debuff", "description": "d",
                 "failure": {"rule": rule, "ms": 5000}, "cluster_window_ms": 1000, **mythic},
            ],
        }
    )  # fmt: skip
    pull = make_pull()
    a = annotate(pull, make_events(rows, friendly=[1, 2, 3, 4, 5, TOTEM]), enc, ACTORS)
    r = SimpleNamespace(
        pull=pull, enc=enc, actors=ACTORS, annotated=SimpleNamespace(pull=pull, frame=a.frame, cutoff_ms=None)
    )
    listed = SimpleNamespace(mechanic=enc.mechanics[0], occurrences=mechanic_occurrences(r))  # type: ignore[arg-type]
    return {(n, player): by for (_, n, player), by in dispelled_by(r, [listed]).items()}  # type: ignore[arg-type, list-item]


def on(t: int, player: int, aura: int = CURSE) -> dict:
    return {"t_ms": t, "type": "applydebuff", "source_id": BOSS, "target_id": player, "ability_id": aura}


def off(t: int, player: int, aura: int = CURSE) -> dict:
    return {**on(t, player, aura), "type": "removedebuff"}


def dispel(t: int, player: int, by: int = HEALER, aura: int = CURSE) -> dict:
    return {"t_ms": t, "type": "dispel", "data_type": "Dispels", "source_id": by, "target_id": player,
            "ability_id": CLEANSE, "extra_ability_id": aura}  # fmt: skip


def test_each_debuff_names_who_took_it_off_and_one_that_ran_out_no_one():
    rows = [on(1000, 3), on(1000, 4), dispel(4000, 3), off(4000, 3), off(9000, 4)]
    assert found(rows) == {(1, 3): HEALER}


def test_a_debuff_put_on_later_in_the_occurrence_still_has_its_dispel():
    rows = [on(1000, 3), on(1800, 4), dispel(4000, 4), off(4000, 4), off(9000, 3)]
    assert found(rows) == {(1, 4): HEALER}


def test_a_pets_dispel_is_its_owners():
    assert found([on(1000, 3), dispel(4000, 3, by=TOTEM), off(4000, 3)]) == {(1, 3): HEALER}


def test_a_dispel_of_another_aura_player_or_application_is_not_credited():
    other_aura = [on(1000, 3), on(1000, 3, OTHER), dispel(4000, 3, aura=OTHER), off(4000, 3, OTHER), off(4000, 3)]
    other_player = [on(1000, 3), dispel(4000, 4), off(4000, 3)]
    assert found(other_aura) == found(other_player) == {}
    twice = [on(1000, 3), off(4000, 3), on(20_000, 3), dispel(23_000, 3), off(23_000, 3)]
    assert found(twice) == {(2, 3): HEALER}


def test_only_a_rule_that_limits_the_time_has_dispellers():
    assert found([on(1000, 3), dispel(4000, 3), off(4000, 3)], rule="debuff_duration_lt") == {}
