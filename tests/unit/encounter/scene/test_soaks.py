"""
tests/unit/encounter/scene/test_soaks.py

``encounter.scene.soaks`` on a made-up boss: who took each landing, too few, too many, and what was missed.
"""

from __future__ import annotations

from helpers.encounter.made_up_scene import RAID, aura, boss_cast, boss_file, death, hit, mechanic, source

from khadbot.encounter.scene.soaks import SceneSoak, build_soaks

CAST, ORB, BURST, SHARE, TANK, CLING = 700_001, 700_002, 700_003, 700_004, 700_005, 700_006

ORBS = mechanic("orbs", [CAST, ORB], replay={"soak": {"ability_id": ORB, "missed": "orb_burst"}})
ORB_BURST = mechanic("orb_burst", [BURST], kind="avoidable")
GROUP = mechanic("group", [SHARE], failure={"rule": "soak_count_lt", "value": 3})


def soaks(file: dict | None, *rows: dict, **more) -> list[SceneSoak]:
    return build_soaks(source(file, *rows, **more))[0]


# ---------------------------------------------------------------------------
# Orbs one player takes
# ---------------------------------------------------------------------------


def test_each_orb_is_its_own_landing_with_who_and_where():
    [soak] = soaks(
        boss_file(ORBS, ORB_BURST),
        boss_cast(10_000, CAST, "begincast"),
        boss_cast(11_000, CAST),
        hit(14_000, 1, ORB),
        hit(14_000, 2, ORB),
        hit(18_000, 1, ORB, overkill=500),
        at=[(13_900, 1, 5.0), (12_000, 2, 9.0), (18_000, 1, 6.0)],
    )
    assert (soak.mechanic_id, soak.shared, soak.start_ms, soak.end_ms) == ("orbs", False, 10_000, 18_000)
    assert (soak.needed, soak.max_players, soak.missed) == (None, None, [])
    taken = [(landing.t_ms, landing.players[0]) for landing in soak.landings]
    assert [(t, p.player_id, p.killed) for t, p in taken] == [(14_000, 1, False), (14_000, 2, False), (18_000, 1, True)]
    # Player 2's last sample is two seconds old, so there is no place to give.
    assert [p.at is not None for _, p in taken] == [True, False, True]
    assert not any(landing.short or landing.over_soaked for landing in soak.landings)
    assert soak.event_ref == "ev:MADEUP01:1:event:0"


def test_misses_are_counted_once_each_when_players_die_between_them():
    rows = [boss_cast(10_000, CAST), hit(12_000, 1, ORB)]
    for n, t in enumerate((20_000, 20_040, 20_900)):
        rows += [hit(t, player, BURST) for player in RAID[n * 5 :]]  # five die to each
    [soak] = soaks(boss_file(ORBS, ORB_BURST), *rows, death(20_010, 1))
    assert [m.t_ms for m in soak.missed] == [20_000, 20_040, 20_900]
    assert len(soak.landings) == 1


def test_occurrences_follow_the_casts_or_the_gaps_without_one():
    rows = [hit(t, 1, ORB) for t in (12_000, 16_000, 32_000)]
    cast = soaks(boss_file(ORBS, ORB_BURST), boss_cast(10_000, CAST), boss_cast(30_000, CAST), *rows)
    assert [(s.start_ms, len(s.landings)) for s in cast] == [(10_000, 2), (30_000, 1)]
    bare = soaks(boss_file(ORBS, ORB_BURST), *rows)
    assert [(s.start_ms, len(s.landings)) for s in bare] == [(12_000, 1), (16_000, 1), (32_000, 1)]
    assert soaks(boss_file(ORBS, ORB_BURST), boss_cast(10_000, CAST)) == []  # nothing taken or missed


def test_an_orb_that_leaves_a_debuff_counts_each_new_one():
    cling = mechanic("cling", [CLING], replay={"soak": {"ability_id": CLING, "taken_as": "debuff"}})
    [soak] = soaks(
        boss_file(cling),
        aura(10_000, 1, CLING),
        hit(10_000, 1, CLING),  # its damage over time is not another orb
        aura(11_000, 1, CLING, "applydebuffstack", 2),
        aura(11_000, 1, CLING, "refreshdebuff"),  # the same orb's
        hit(12_000, 1, CLING),
        aura(12_500, 1, CLING, "refreshdebuff"),
        aura(13_000, 1, CLING, "removedebuff"),
    )
    assert [landing.t_ms for landing in soak.landings] == [10_000, 11_000, 12_500]


# ---------------------------------------------------------------------------
# One hit shared by everyone in it
# ---------------------------------------------------------------------------


def test_a_count_rule_alone_makes_a_shared_soak_and_says_when_it_was_short():
    first = [hit(10_000 + 40 * n, player, SHARE) for n, player in enumerate(RAID[:3])]
    second = [hit(20_000, player, SHARE) for player in RAID[:2]]
    enough, short = soaks(boss_file(GROUP), *first, *second)
    assert (enough.shared, enough.needed) == (True, 3)
    assert [(len(x.players), x.short) for x in enough.landings] == [(3, False)]
    assert [(len(x.players), x.short) for x in short.landings] == [(2, True)]


def test_too_many_is_flagged_only_with_an_authored_number_and_names_no_one():
    def tank(**more) -> dict:
        return mechanic("slams", [TANK], replay={"soak": {"ability_id": TANK, "shared": True, **more}})

    rows = [hit(10_000, 1, TANK), hit(10_030, 2, TANK), hit(11_000, 1, TANK)]
    [plain] = soaks(boss_file(tank()), *rows)
    assert [x.over_soaked for x in plain.landings] == [False, False]
    [limited] = soaks(boss_file(tank(max_players=1)), *rows)
    assert limited.max_players == 1
    assert [([p.player_id for p in x.players], x.over_soaked) for x in limited.landings] == [
        ([1, 2], True),
        ([1], False),
    ]


def test_a_player_standing_in_it_unhit_is_never_a_soaker():
    slams = mechanic("slams", [TANK], replay={"soak": {"ability_id": TANK, "shared": True, "max_players": 1}})
    [soak] = soaks(boss_file(slams), hit(10_000, 1, TANK), at=[(10_000, 1, 5.0), (10_000, 2, 5.0)])
    assert [p.player_id for p in soak.landings[0].players] == [1]
    assert not soak.landings[0].over_soaked


# ---------------------------------------------------------------------------
# What is missing
# ---------------------------------------------------------------------------


def test_rows_cut_short_leave_a_gap_only_when_the_section_reads_them():
    def gaps(file: dict | None, *truncated: str, rows: tuple[dict, ...] = ()) -> list[tuple[str, bool]]:
        found = build_soaks(source(file, *rows, truncated=truncated))[1]
        return [(g.section, g.partial) for g in found]

    file = boss_file(ORBS, ORB_BURST)
    assert gaps(file, "DamageTaken") == [("soaks", False)]
    assert gaps(file, "Casts-Enemies", rows=(hit(10_000, 1, ORB),)) == [("soaks", True)]
    assert gaps(file, "Debuffs") == gaps(None, "DamageTaken") == gaps(boss_file(ORB_BURST), "DamageTaken") == []


def test_no_encounter_file_means_no_soaks():
    assert soaks(None, hit(10_000, 1, ORB)) == []
