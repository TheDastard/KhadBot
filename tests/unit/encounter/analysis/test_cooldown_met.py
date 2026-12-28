"""
tests/unit/encounter/analysis/test_cooldown_met.py

What a personal, external or offensive cast was up for, over made-up casts and windows: only what the log shows, silence
where it shows nothing, and never a word that grades the cast.
"""

from __future__ import annotations

import re

import pytest

from khadbot.encounter.analysis.cooldown_met import cooldown_met
from khadbot.encounter.analysis.cooldowns import CastSpan
from khadbot.encounter.models import BurnWindowUse, CooldownUse, UsedCooldown, WindowCoverage

CUTOFF = 90_000


def use(t_ms: int, category: str = "defensive") -> CooldownUse:
    return CooldownUse.model_validate(
        {
            "ref": f"ev:A:1:cd:7:{t_ms}",
            "spell_id": 7,
            "spell_name": "Wall",
            "category": category,
            "caster": "Cal",
            "t_ms": t_ms,
            "phase_id": None,
        }
    )


def span(target: str = "personal", up_to: int | None = None, *, end: int | None = None, on: str | None = None):
    return CastSpan(target, None, up_to if end is None else end, on, up_to_ms=up_to)  # type: ignore[arg-type]


def window(t_ms: int, n: int = 1, name: str = "nova", end_ms: int | None = None) -> WindowCoverage:
    return WindowCoverage(
        ref=f"ev:A:1:win:{name}:{n}",
        window_id=name,
        occurrence=n,
        t_ms=t_ms,
        end_ms=t_ms if end_ms is None else end_ms,
        defensive_cooldowns_active=[],
        covered=False,
        expected_defensive_cooldowns=1,
    )


def burn(start_ms: int, n: int = 1, *casts: CooldownUse, name: str = "adds") -> BurnWindowUse:
    used = [UsedCooldown(player=c.caster, spell_id=7, spell_name="Wall", cast_ref=c.ref, t_ms=c.t_ms) for c in casts]
    return BurnWindowUse(
        ref=f"ev:A:1:burn:{name}:{n}",
        burn_id=name,
        occurrence=n,
        start_ms=start_ms,
        end_ms=start_ms + 5_000,
        stakes="optimal",
        offensives_used=used,
    )


def met(c: CooldownUse, s: CastSpan, windows=(), burns=(), cutoff: int | None = CUTOFF) -> str | None:
    return cooldown_met([c], {c.ref: s}, windows, burns, None, cutoff).get(c.ref)


def test_a_personal_names_the_windows_whose_first_hit_it_was_up_for():
    windows = [window(20_000, 2), window(15_000, 1), window(15_000, 1, "blast"), window(40_000, 3)]
    # In time order, then by window; a window's first hit counts at both ends.
    assert met(use(15_000), span(up_to=20_000), windows) == "up for blast #1 and nova #1 and nova #2"
    assert met(use(15_001), span(up_to=19_999), windows) is None


def test_a_cast_after_the_first_hit_of_a_long_window_says_nothing():
    assert met(use(16_000), span(up_to=24_000), [window(15_000, end_ms=30_000)]) is None


def test_the_buff_the_log_shows_decides_not_the_usual_length():
    assert met(use(10_000), span(up_to=12_000, end=70_000), [window(30_000)]) is None
    assert met(use(10_000), span(up_to=32_000, end=18_000), [window(30_000)]) == "up for nova #1"


def test_a_cast_whose_end_is_not_known_says_nothing_of_windows():
    assert met(use(10_000), span(), [window(10_000)]) is None
    assert met(use(10_000), span("external", on="Ann"), [window(10_000)]) == "on Ann"
    c = use(10_000, "offensive")
    assert met(c, span(), burns=[burn(9_000, 1, c)]) is None
    assert met(c, span(), burns=[burn(50_000)]) is None


def test_an_external_says_who_it_was_on_first():
    windows = [window(12_000)]
    assert met(use(10_000), span("external", 15_000, on="Ann"), windows) == "on Ann, up for nova #1"
    assert met(use(10_000), span("external", 11_000, on="Ann"), windows) == "on Ann"
    assert met(use(10_000), span("external", 15_000), windows) == "up for nova #1"


def test_an_offensive_goes_by_the_records_burn_windows():
    c, other = use(10_000, "offensive"), use(30_000, "offensive")
    burns = [burn(14_000, 2, c), burn(8_000, 1, c), burn(29_000, 3, other)]
    assert met(c, span(end=20_000), burns=burns) == "up for adds #1 and adds #2"
    assert met(use(60_000, "offensive"), span(end=65_000), burns=burns) == "between burn windows"
    assert met(c, span(end=20_000), [window(12_000)]) is None  # no burn windows: nothing to be between


def test_nothing_after_the_cutoff_is_named():
    late = use(CUTOFF + 1)
    assert met(late, span(up_to=99_000), [window(95_000)]) == "after the wipe was decided"
    assert met(late, span("raid", end=99_000)) == "after the wipe was decided"
    assert met(use(CUTOFF), span(up_to=99_000), [window(CUTOFF), window(95_000, 2)]) == "up for nova #1"
    c = use(80_000, "offensive")
    assert met(c, span(end=99_000), burns=[burn(95_000, 1, c)]) is None
    assert met(c, span(end=99_000), burns=[burn(95_000, 1, c)], cutoff=None) == "up for adds #1"


def test_a_raid_cooldown_and_a_utility_one_are_not_told_here():
    assert met(use(10_000), span("raid", end=20_000), [window(12_000)]) is None
    assert met(use(CUTOFF + 1, "utility"), span("enemy", end=99_000)) is None


@pytest.mark.parametrize("target", ["personal", "external"])
@pytest.mark.parametrize("category", ["defensive", "offensive"])
def test_no_words_grade_a_cast(category, target):
    casts = [use(t, category) for t in range(0, 100_000, 7_000)]
    spans = {c.ref: span(target, c.t_ms + 8_000, on="Ann" if target == "external" else None) for c in casts}
    burns = [burn(20_000, 1, casts[3]), burn(60_000, 2)]
    told = cooldown_met(casts, spans, [window(16_000), window(50_000, 2, end_ms=70_000)], burns, None, CUTOFF)
    said = "after the wipe was decided|between burn windows|(on Ann)?(, )?(up for (nova|adds) #\\d)?"
    assert told and all(re.fullmatch(said, words) for words in told.values()), told
