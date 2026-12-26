"""
tests/unit/scripts/data/test_measure_debuffs.py

The debuff figures: which debuffs count as undisturbed, the length they share, and the stacks a player had before a hit.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest
from helpers.scripts import load_script

from khadbot.encounter.models import Pull
from khadbot.encounter.store import EVENT_SCHEMA
from khadbot.storage import LocalBlobStore

script = load_script("data", "measure_debuffs")

AURA, HIT = 900_901, 900_902


def pull() -> Pull:
    return Pull(
        report_code="MADEUP",
        fight_id=1,
        encounter_id=1,
        encounter_name="Made up",
        difficulty=4,
        kill=False,
        last_phase=None,
        boss_pct=None,
        start_ms=0,
        end_ms=60_000,
        duration_ms=60_000,
        friendly_player_ids=[1, 2, 3, 4, 5],
    )


def table(*rows: dict[str, Any]) -> pl.DataFrame:
    blank = dict.fromkeys(EVENT_SCHEMA)
    return pl.DataFrame([blank | {"seq": i} | row for i, row in enumerate(rows)], schema=EVENT_SCHEMA, orient="row")


def aura(t: int, kind: str, player: int, stack: int | None = None) -> dict[str, Any]:
    return {
        "t_ms": t,
        "type": kind,
        "data_type": "Debuffs",
        "source_id": 90,
        "target_id": player,
        "target_friendly": True,
        "ability_id": AURA,
        "stack": stack,
    }


def hit(t: int, player: int, before: int, taken: int) -> dict[str, Any]:
    return {
        "t_ms": t,
        "type": "damage",
        "data_type": "DamageTaken",
        "source_id": 90,
        "target_id": player,
        "target_friendly": True,
        "ability_id": HIT,
        "unmitigated": before,
        "amount": taken,
        "hit_type": 1,
    }


def test_only_a_debuff_nothing_touched_is_undisturbed() -> None:
    events = table(
        aura(1_000, "applydebuff", 1),
        aura(1_000, "applydebuff", 2),
        aura(1_000, "applydebuff", 3),
        aura(3_000, "refreshdebuff", 2),
        {"t_ms": 4_000, "type": "death", "data_type": "Deaths", "target_id": 3, "target_friendly": True},
        aura(4_000, "removedebuff", 3),
        aura(6_000, "removedebuff", 1),
        aura(8_000, "removedebuff", 2),
        aura(58_000, "applydebuff", 4),
    )

    found = script.lengths(pull(), events, [AURA])

    assert sorted((f.ended, f.ms) for f in found) == [
        ("died", 3_000),
        ("pull ended", 2_000),
        ("refreshed", 7_000),
        ("undisturbed", 5_000),
    ]


def test_a_shared_length_leaves_out_the_odd_ones() -> None:
    assert script.shared_length([5_000, 5_010, 5_005, 1_200, 9_000]) == (5_005, 3)


def test_a_length_too_few_share_says_so() -> None:
    few = [script.Length(AURA, script.UNDISTURBED, 5_000)] * (script.ENOUGH - 1)

    assert "TOO FEW" in script.length_line(few)
    assert "TOO FEW" not in script.length_line([*few, few[0]])
    assert script.length_line([script.Length(AURA, "dispelled", 900)]) == "none undisturbed | 1 dispelled"


def test_the_debuff_a_hit_applies_is_not_one_the_player_had() -> None:
    events = table(
        hit(1_000, 1, 100, 50),
        aura(1_001, "applydebuff", 1),
        aura(4_950, "applydebuffstack", 1, 2),
        hit(5_000, 1, 100, 200),
    )

    found = script.hits(pull(), events, [(AURA, HIT)])

    assert [(h.stacks, h.before, h.taken) for h in found] == [(0, 100, 50), (1, 100, 200)]
    assert script.hit_line(found) == "without: 1 hits, 0.50 taken | at 1: 1 hits, 1.00x before, 2.00 taken"


def test_a_pull_in_two_data_folders_counts_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    raid = tmp_path / "raid"
    raid.mkdir()
    (raid / "boss.yaml").write_text(f"encounter_id: {pull().encounter_id}\n", encoding="utf-8")
    second = pull().model_copy(update={"fight_id": 9})

    def store(pulls: list[Pull]) -> SimpleNamespace:
        return SimpleNamespace(reports=lambda: ["R"], pulls=lambda code: pulls, events=lambda key: table())

    stores = iter([store([pull()]), store([pull(), second])])
    monkeypatch.setattr(script.wiring, "event_store", lambda blobs: next(stores))
    monkeypatch.setattr(script.wiring, "blob_store", lambda: LocalBlobStore(tmp_path / "data"))
    monkeypatch.setattr(script, "load_encounter_view", lambda *_: SimpleNamespace())
    found = [(p.pull_key, day) for p, _, _, day in script.pulls_of(raid, None, [tmp_path / "other"])]
    assert found == [("MADEUP:1", ""), ("MADEUP:9", "")]
