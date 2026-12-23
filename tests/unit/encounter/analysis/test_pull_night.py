"""
tests/unit/encounter/analysis/test_pull_night.py

What a night view keeps of one pull, over the example night: the short cause of each pull, and Malignance counted
pull by pull from its casts. The golden pins both beside ``NIGHT_VERSION``, so a change to the wipe rule or the
occurrence rules that reaches them has to bump it.

After an intended change: bump ``NIGHT_VERSION``, then ``uv run pytest tests/unit/encounter/analysis/test_pull_night.py
--update-goldens``.
"""

from __future__ import annotations

import orjson
import pytest
from helpers.db.read_models import project_night
from helpers.encounter.example_night import NightPull, example_night
from helpers.encounter.synth import GOLDEN

from khadbot.api.night_mechanics import boss_mechanics
from khadbot.encounter.analysis import night
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.analysis.pull_cause import PullCause, pull_cause
from khadbot.encounter.analysis.pull_story import pull_story
from khadbot.encounter.config_files import load_cooldowns, load_encounter_view

GOLDEN_FILE = GOLDEN / "night" / "example_night.json"
VASHNIK, MYTHIC = 3455, 5


def short_cause(n: NightPull) -> str:
    r, facts = n.pull_records(), n.facts()
    cause = PullCause() if n.pull.kill else pull_cause(facts)
    return pull_story(r, facts, cause, load_cooldowns("defensive")).short


def built(n: NightPull) -> night.PullNight:
    """The pull's night data from the fixture: occurrences of the mechanics judged on casts, which it can tell."""
    return night.PullNight(
        key="k",
        cause=night.ShortCause(short_cause(n), "cause", True, None, ()),
        players=tuple(night.NightPlayer(p.actor_id, p.name, p.class_name, p.role) for p in n.players),
        occurrences=tuple(mechanic_occurrences(n.cast_records())),
    )


@pytest.fixture(scope="module")
def pulls() -> list[tuple[NightPull, night.PullNight]]:
    return [(n, built(n)) for n in example_night()]


@pytest.fixture(scope="module")
def boss(pulls):
    rows = [project_night(n.pull, n.pull_records(), data) for n, data in pulls]
    return boss_mechanics(
        VASHNIK,
        MYTHIC,
        load_encounter_view(VASHNIK, MYTHIC),
        [(i, x.pull, "ready") for i, x in enumerate(rows, start=1)],
        [p for x in rows for p in x.players],
        [o for x in rows for o in x.occurrences],
    )


def test_malignance_went_off_in_10_of_16_wipes_and_never_on_the_kill(boss):
    (m,) = [m for m in boss.mechanics if m.mechanic_id == "malignance"]
    assert sum(p.outcome == "wipe" for p in boss.pulls) == 16
    assert (m.wipes_failed, m.wipes_failed_after_wipe, m.kills_failed) == (10, 0, 0)
    assert (m.basis, m.charges) == ("all", False)
    assert all(t.chances is None for t in m.players)


def test_its_totals_are_the_records_own(pulls):
    for n, data in pulls:
        found = [o for o in data.occurrences if o.mechanic_id == "malignance" and o.part == "judged"]
        stat = next((s for s in n.records.mechanics if s.mechanic_id == "malignance"), None)
        assert sum(o.failures for o in found) == (stat.failures if stat else 0), n.pull.pull_key


def test_golden(pulls, update_goldens):
    seen = {
        "night_version": night.NIGHT_VERSION,
        "pulls": {
            str(n.pull.fight_id): {
                "cause": data.cause.short,
                "malignance": [
                    f"{o.outcome} {int(o.measured or 0)}/{o.started}{' after' if o.after_wipe else ''}"
                    for o in data.occurrences
                    if o.mechanic_id == "malignance" and o.part == "judged"
                ],
            }
            for n, data in pulls
        },
    }
    if update_goldens:
        GOLDEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN_FILE.write_bytes(orjson.dumps(seen, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE))
    assert seen == orjson.loads(GOLDEN_FILE.read_bytes()), "a changed answer needs a new NIGHT_VERSION"


# ---------------------------------------------------------------------------
# The key
# ---------------------------------------------------------------------------


def test_the_key_moves_with_what_decides_the_answer(monkeypatch):
    key = night.night_key("a", "b")
    assert night.night_key("a", "b") == key
    assert night.night_key("a", "c") != key
    monkeypatch.setattr(night, "NIGHT_VERSION", night.NIGHT_VERSION + 1)
    assert night.night_key("a", "b") != key
