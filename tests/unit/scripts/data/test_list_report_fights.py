"""
tests/unit/scripts/data/test_list_report_fights.py

The report summary from a hand-built metadata response: one line per boss with pulls, difficulties, kills and fights,
trash left out, phases listed, and the ingest estimate. No network.
"""

from __future__ import annotations

from helpers.scripts import load_script

script = load_script("data", "list_report_fights")


def _fight(fid: int, enc: int, name: str, kill: bool = False, minutes: float = 2) -> dict:
    return {
        "id": fid, "encounterID": enc, "name": name, "difficulty": 4, "kill": kill,
        "startTime": 0, "endTime": int(minutes * 60000), "friendlyPlayers": list(range(20)),
    }  # fmt: skip


def test_summarize_groups_pulls_by_boss() -> None:
    report = {
        "title": "PTR night",
        "zone": {"id": 60, "name": "The Worldcore (PTR)"},
        "fights": [
            _fight(1, 53540, "Azerite Elemental"),
            _fight(2, 0, "Trash"),
            _fight(3, 53540, "Azerite Elemental", kill=True, minutes=4),
            _fight(4, 53541, "Keth'rezar"),
        ],
        "phases": [{"encounterID": 53541, "phases": [{"name": "Stage One"}, {"name": "Stage Two"}]}],
    }

    assert script.summarize("ABC", report) == [
        "== ABC  'PTR night'  zone 60 'The Worldcore (PTR)'",
        "  53540 'Azerite Elemental': 2 pulls, difficulties {4: 2}, kills [3], 6.0 min, up to 20 players; fights 1,3",
        '  53541 "Keth\'rezar": 1 pulls, difficulties {4: 1}, kills -, 2.0 min, up to 20 players; fights 4',
        "  phases 53541: ['Stage One', 'Stage Two']",
        "  ingest estimate: 3 pulls x 7 = 21 points",
    ]


def test_summarize_handles_a_report_with_no_zone() -> None:
    assert script.summarize("X", {"title": "t", "zone": None, "fights": []}) == [
        "== X  't'  zone None None",
        "  ingest estimate: 0 pulls x 7 = 0 points",
    ]
