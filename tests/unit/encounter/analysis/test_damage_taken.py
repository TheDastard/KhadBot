"""
tests/unit/encounter/analysis/test_damage_taken.py

What a pull's raid cooldowns met and how it is told, over the example night and made-up pulls: each window's state is
the records' own, each cast stands to a window by the numbers served beside it, and no sentence blames anyone for what
the log can't show. The golden pins every sentence a page opens with.

After an intended change: ``uv run pytest tests/unit/encounter/analysis/test_damage_taken.py --update-goldens``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import replace

import orjson
import pytest
from helpers.encounter.events import make_events, make_pull
from helpers.encounter.example_night import NightPull, example_night, example_pull
from helpers.encounter.synth import GOLDEN

from khadbot.encounter.analysis.availability import Availability, window_availability
from khadbot.encounter.analysis.cause_limits import DEFAULT_THROUGHPUT_LIMITS as LIMITS
from khadbot.encounter.analysis.cooldowns import LATE_GRACE_MS
from khadbot.encounter.analysis.damage_taken import RaidCast, damage_facts, raid_cast, raid_spells
from khadbot.encounter.analysis.damage_text import PullDamageTaken, pull_damage
from khadbot.encounter.analysis.story_text import Sentence
from khadbot.encounter.annotate import annotate
from khadbot.encounter.config_files import DamageWindow, load_cooldown_builds, load_cooldowns
from khadbot.encounter.models import Actor, PlayerBuild, PlayerReadyCooldown, SpentCooldown, WindowCoverage, make_ref

GOLDEN_FILE = GOLDEN / "damage_taken" / "example_night.json"
NIGHT = [p.pull.fight_id for p in example_night()]
RAID = raid_spells(load_cooldowns("defensive"))
HYMN, REVIVAL, CRY = 64843, 115310, 97462
ASCENDANCE, ASCENDANCE_AURA = 114052, 294020


def night_casts(p: NightPull) -> list[RaidCast]:
    uses = {c.ref: c for c in p.records.cooldowns}
    return [raid_cast(uses[ref], caster, end_ms) for ref, caster, end_ms in p.raid_casts]


def told(p: NightPull, *, limits=LIMITS) -> PullDamageTaken:
    r, facts = p.pull_records(), p.facts()
    found = damage_facts(r, facts, night_casts(p), p.damage_per_s, p.full_health, RAID, limits=limits)
    return pull_damage(r, facts, found, limits=limits)


def sentences(d: PullDamageTaken) -> Iterator[Sentence]:
    yield d.answer
    yield from (*d.detail, *d.lanes, *([d.after_wipe.sentence] if d.after_wipe.sentence else []))
    for w in d.windows:
        yield from (w.answer, *w.detail, *w.row, *(c.question for c in w.to_check if c.question))
    for h in d.big_hits:
        yield from h.sentences


# ---------------------------------------------------------------------------
# The night
# ---------------------------------------------------------------------------


def test_golden(update_goldens):
    got = {
        str(p.pull.fight_id): {
            "answer": d.answer.text,
            "detail": [s.text for s in d.detail],
            "lanes": [s.text for s in d.lanes],
            "after_wipe": d.after_wipe.sentence.text if d.after_wipe.sentence else None,
            "windows": [[f"{w.name} #{w.occurrence}", w.state, *(s.text for s in w.row)] for w in d.windows],
            "big_hits": [[h.label, *(s.text for s in h.sentences)] for h in d.big_hits],
            "casts": [[c.name, c.note] for c in d.casts],
        }
        for p in example_night()
        for d in [told(p)]
    }
    if update_goldens:
        GOLDEN_FILE.parent.mkdir(exist_ok=True)
        GOLDEN_FILE.write_bytes(orjson.dumps(got, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE))
    assert got == orjson.loads(GOLDEN_FILE.read_bytes())


@pytest.mark.parametrize("fight", NIGHT)
def test_every_window_is_covered_as_the_records_say(fight):
    p = example_pull(fight)
    d = told(p)
    assert [w.ref for w in d.windows] == [w.ref for w in p.records.windows]
    for w, stored in zip(d.windows, p.records.windows, strict=True):
        assert (w.state == "covered") == stored.covered
        assert {c.spell_id for c in w.up} == set(stored.defensive_cooldowns_active)
        assert w.after_wipe == (p.records.digest.cutoff_ms is not None and w.t_ms > p.records.digest.cutoff_ms)
    assert [c.ref for c in d.casts] == [ref for ref, *_ in sorted(p.raid_casts, key=lambda c: d_time(p, c[0]))]


def d_time(p: NightPull, ref: str) -> tuple[int, str]:
    return next(c.t_ms for c in p.records.cooldowns if c.ref == ref), ref


@pytest.mark.parametrize("fight", NIGHT)
def test_every_relation_holds_by_its_own_numbers(fight):
    d = told(example_pull(fight))
    windows = {w.ref: w for w in d.windows}
    for c in d.casts:
        end = c.end_ms if c.end_ms is not None else c.t_ms
        for m in c.met:
            if m.kind == "big_hit":
                h = next(h for h in d.big_hits if h.t_ms == m.t_ms)
                assert c.t_ms < h.to_ms + LIMITS.after_ms and end >= h.from_ms and c.ref in h.casts
                continue
            w = windows[m.ref]
            assert m.t_ms == w.t_ms and w.after_wipe == c.after_wipe
            if m.kind == "up":
                assert c.t_ms <= w.t_ms <= end
            elif m.kind == "during":
                assert w.t_ms < c.t_ms <= w.end_ms and m.gap_ms == c.t_ms - w.t_ms
            elif m.kind == "after":
                assert w.end_ms < c.t_ms <= w.t_ms + LIMITS.after_ms and m.gap_ms == c.t_ms - w.t_ms
            else:
                assert m.gap_ms is not None and 0 < m.gap_ms and c.t_ms < w.t_ms
        assert c.kind == (c.met[0].kind if c.met else "between")


@pytest.mark.parametrize("fight", NIGHT)
def test_big_hits_are_big_apart_and_outside_every_window(fight):
    p = example_pull(fight)
    d = told(p)
    assert d.raid_health == sum(p.full_health.values())
    for h in d.big_hits:
        assert h.damage == sum(p.damage_per_s[h.from_ms // 1000 : h.to_ms // 1000])
        assert h.share == pytest.approx(h.damage / d.raid_health) and h.share >= LIMITS.big_share
        assert h.from_ms <= h.t_ms < h.to_ms <= h.from_ms + LIMITS.span_s * 1000
        assert not any(w.t_ms < h.to_ms and w.end_ms >= h.from_ms for w in d.windows)
    ends = [h.to_ms for h in d.big_hits]
    assert all(b - a >= LIMITS.apart_s * 1000 for a, b in zip(ends, ends[1:], strict=False))


def test_another_limit_marks_other_hits_and_moves_nothing_else():
    p = example_pull(30)
    d, strict = told(p), told(p, limits=replace(LIMITS, big_share=0.95))
    assert [h.label for h in d.big_hits] == ["3:37 · 3.6M/s", "5:00 · 4.1M/s"]
    assert [h.label for h in strict.big_hits] == ["5:00 · 4.1M/s"]
    assert (strict.limits.big_share, strict.answer, strict.windows) == (0.95, d.answer, d.windows)


def test_a_cast_just_after_a_hit_agrees_with_the_records():
    assert LIMITS.after_ms == LATE_GRACE_MS


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fight", NIGHT)
def test_no_wording_blames_or_instructs(fight):
    d = told(example_pull(fight))
    said = [s.text for s in sentences(d)] + [t for c in d.casts for t in (c.note, *(m.text for m in c.met)) if t]
    for text in said:
        assert not re.search(r"\b(late|early|miss(ed)?|wasted?|should|could have|fail\w*|only \d)\b", text, re.I), text
    assert len(d.detail) <= 2


@pytest.mark.parametrize("fight", NIGHT)
def test_what_may_have_been_back_is_asked_and_what_is_certain_is_not(fight):
    p = example_pull(fight)
    by_ref = {w.ref: w for w in p.records.windows}
    for w in told(p).windows:
        certainty = {(s.player, s.spell_id): s.certainty for s in by_ref[w.ref].spent_before}
        for c in w.to_check:
            assert certainty[c.player, c.spell_id] == "prompt" and "?" in c.question.text
        for c in w.on_cooldown:
            assert certainty[c.player, c.spell_id] == "exact" and c.question is None
        others = [w.answer, *w.detail, *w.row]
        assert not any("?" in s.text for s in others)


@pytest.mark.parametrize("fight", NIGHT)
def test_a_cooldown_that_answered_a_hit_is_not_also_ready_or_asked_about(fight):
    for w in told(example_pull(fight)).windows:
        came = {(c.player, c.spell_id) for c in (*w.up, *w.came_after, *w.ended_before)}
        ready = {(player, x.spell_id) for x in w.ready for player in x.players}
        assert not came & ready
        assert not came & {(c.player, c.spell_id) for c in (*w.to_check, *w.on_cooldown)}


@pytest.mark.parametrize("fight", NIGHT)
def test_a_holder_is_named_in_no_sentence(fight):
    """Only players a window killed are: who had a cooldown ready is a list on the window's own page."""
    d = told(example_pull(fight))
    for s in sentences(d):
        named = {int(x.id) for x in s.parts if x.kind == "player"}
        assert named <= {k.actor_id for w in d.windows for k in w.killed}


# ---------------------------------------------------------------------------
# Made-up pulls
# ---------------------------------------------------------------------------


def window(
    n: int, t_ms: int, *, active: Sequence[int] = (), needs: int = 1, kind: str = "imbibe", **kw
) -> WindowCoverage:
    return WindowCoverage(
        ref=make_ref("CODE:1", "win", kind, n),
        window_id=kind,
        occurrence=n,
        t_ms=t_ms,
        end_ms=kw.pop("end_ms", t_ms + 500),
        defensive_cooldowns_active=list(active),
        covered=len(active) >= needs,
        expected_defensive_cooldowns=needs,
        **kw,
    )


def cast(spell_id: int, n: int, t_ms: int, end_ms: int | None = None, who: str = "Healer", actor: int = 1) -> RaidCast:
    return RaidCast(make_ref("CODE:1", "cd", spell_id, n), spell_id, RAID[spell_id], actor, who, t_ms, end_ms)


def made(
    windows: Sequence[WindowCoverage] = (),
    casts: Sequence[RaidCast] = (),
    *,
    fight: int = 30,
    kinds: Sequence[str] = ("imbibe",),
    file: bool = True,
    health: bool = True,
    cutoff_ms: int | None = None,
    damage: Sequence[int] | None = None,
) -> PullDamageTaken:
    """A pull of the example night with these windows and casts in place of its own."""
    p = example_pull(fight)
    r = p.pull_records()
    template = r.enc.damage_windows[0]
    listed = [template.model_copy(update={"id": k, "name": k.title()}) for k in kinds]
    assert all(isinstance(x, DamageWindow) for x in listed)
    r = replace(
        r,
        enc=r.enc.model_copy(update={"damage_windows": listed}) if file else None,
        windows=list(windows),
        digest=r.digest.model_copy(update={"cutoff_ms": cutoff_ms}),
    )
    facts = replace(p.facts(), windows=(), deaths=())
    per_second = p.damage_per_s if damage is None else list(damage)
    found = damage_facts(r, facts, casts, per_second, p.full_health if health else {}, RAID)
    return pull_damage(r, facts, found)


@pytest.mark.parametrize(
    ("covered", "said"),
    [
        ([True], "A raid cooldown was up when Imbibe hit."),
        ([False], "No raid cooldown was up when Imbibe hit."),
        ([True, True], "A raid cooldown was up both times Imbibe hit."),
        ([False, False], "No raid cooldown was up either time Imbibe hit."),
        ([True, False], "A raid cooldown was up 1 of the 2 times Imbibe hit."),
        ([True] * 3, "A raid cooldown was up all 3 times Imbibe hit."),
        ([False] * 3, "No raid cooldown was up any of the 3 times Imbibe hit."),
    ],
)
def test_the_opening_counts_one_kind_of_window(covered, said):
    ws = [window(i, i * 60_000, active=[HYMN] if c else []) for i, c in enumerate(covered, 1)]
    assert made(ws).answer.text == said


def test_the_opening_counts_several_kinds_and_windows_that_need_two():
    two = [window(1, 20_000, active=[HYMN]), window(1, 60_000, kind="surge")]
    assert made(two, kinds=("imbibe", "surge")).answer.text == "A raid cooldown was up for 1 of the 2 damage windows."
    d = made([window(1, 20_000, active=[HYMN], needs=2), window(2, 60_000, active=[HYMN, CRY], needs=2)])
    assert d.answer.text == "Enough raid cooldowns were up 1 of the 2 times Imbibe hit."
    assert (d.windows[0].state, d.windows[0].active, d.windows[0].needs) == ("uncovered", 1, 2)
    assert d.windows[0].answer.text == "1 of the 2 raid cooldowns Imbibe #1 needs was up: Divine Hymn."
    assert d.windows[0].row[0].text == "Only Divine Hymn was up of the 2 it needs."


def test_a_window_after_the_wipe_is_kept_apart():
    ws = [window(1, 20_000, active=[HYMN]), window(2, 90_000)]
    d = made(ws, [cast(HYMN, 1, 18_000, 25_000), cast(CRY, 1, 88_000, 98_000)], fight=29, cutoff_ms=60_000)
    assert d.answer.text == "A raid cooldown was up when Imbibe hit."
    assert d.lanes[0].text == "The one raid cooldown cast before the wipe was up as Imbibe hit."
    assert d.after_wipe.sentence.text == "1 damage window and 1 raid cooldown came after the wipe."
    assert [c.note for c in d.casts] == ["up for #1", "after the wipe"]


def test_a_known_boss_whose_windows_never_hit():
    d = made(fight=6)
    assert d.answer.text == "No known damage window hit in this pull, which ended at 0:19.4."
    assert [s.text for s in d.detail] == ["The log shows no raid cooldown cast in this pull."]
    assert d.windows_known and d.windows == []


@pytest.mark.parametrize("file", [True, False])
def test_a_boss_with_no_known_windows_opens_with_the_heaviest_damage(file):
    seconds = [100_000] * 60
    seconds[40:45] = [4_000_000] * 5
    d = made(kinds=(), file=file, damage=seconds, casts=[cast(HYMN, 1, 41_000, 48_000), cast(CRY, 1, 10_000, 20_000)])
    assert d.answer.text == "The raid took its heaviest damage at 0:42: 4.0M a second over 5 seconds."
    assert [s.text for s in d.detail] == ["No damage windows are known for this boss."]
    assert not d.windows_known and d.has_encounter_file == file
    assert [c.note for c in d.casts] == ["between big hits", "at the 0:42 hit"]
    assert d.lanes[0].text == "Of 2 raid cooldowns cast, 1 met a big hit and 1 went out at other times."


def test_with_no_health_in_the_log_no_hit_is_marked():
    d = made(kinds=(), health=False, casts=[cast(HYMN, 1, 41_000, 48_000)])
    assert (d.raid_health, d.big_hits, d.casts[0].note) == (None, [], None)
    assert d.lanes[0].text == "The raid cast 1 raid cooldown."
    assert made([window(1, 20_000)], health=False).windows[0].share is None


def test_a_windows_own_peak_hides_no_big_hit_beside_it():
    """The window's five seconds are the biggest of the pull; the hit 6 s before them is one of its own."""
    seconds = [0] * 120
    seconds[54], seconds[60] = 20_000_000, 30_000_000
    d = made([window(1, 60_000)], damage=seconds)
    assert [(h.from_ms, h.to_ms) for h in d.big_hits] == [(50_000, 55_000)]
    assert d.windows[0].damage == 30_000_000


def test_none_was_ready_is_not_said_beside_a_cooldown_that_came():
    spent = SpentCooldown(
        player="Other",
        spell_id=CRY,
        spell_name=RAID[CRY],
        cast_ref=make_ref("CODE:1", "cd", CRY, 1),
        before_ms=90_000,
        certainty="prompt",
    )
    ws = [window(1, 60_000, spent_before=[spent])]
    assert made(ws).windows[0].answer.text == "No raid cooldown was up for Imbibe #1, and none was certainly ready."
    (w,) = made(ws, [cast(HYMN, 1, 62_000, 70_000)]).windows
    assert w.answer.text == "No raid cooldown was up for Imbibe #1."
    assert "Divine Hymn came 2.0 s after its first hit." in [s.text for s in w.detail]


def test_what_each_cast_met_in_order_of_what_says_most():
    ws = [window(1, 60_000, active=[HYMN], end_ms=62_000), window(2, 120_000)]
    quiet = [0] * 200
    casts = [
        cast(HYMN, 1, 55_000, 61_000),
        cast(REVIVAL, 1, 61_000),
        cast(CRY, 1, 64_500, 74_500),
        cast(CRY, 2, 100_000, 116_000),
        cast(REVIVAL, 2, 118_000),
        cast(CRY, 3, 150_000, 160_000),
    ]
    d = made(ws, casts, damage=quiet)
    assert [c.note for c in d.casts] == [
        "up for #1",
        "1.0 s into #1",
        "4.5 s after #1",
        "ended 4.0 s before #2",
        "cast 2.0 s before #2",
        "between windows",
    ]
    assert d.casts[-1].met == [] and d.windows[1].state == "uncovered"
    assert d.windows[1].row[1].text == "Revival was cast 2.0 s before it hit."


def test_a_long_window_names_the_first_to_come_and_counts_the_rest():
    casts = [cast(CRY, i, 60_000 + i * 6_000, 61_000 + i * 6_000) for i in range(1, 6)]
    d = made([window(1, 60_000, end_ms=100_000)], casts, damage=[0] * 200)
    assert d.windows[0].state == "after"
    assert d.detail[0].text == "Rallying Cry came 6.0 s into Imbibe #1."
    row = "After its first hit came Rallying Cry (6.0 s), Rallying Cry (12.0 s), Rallying Cry (18.0 s) and 2 more."
    assert d.windows[0].row[0].text == row


def test_two_kinds_of_window_are_named_on_a_lane():
    ws = [window(1, 60_000, active=[HYMN]), window(1, 62_000, kind="surge", active=[HYMN])]
    d = made(ws, [cast(HYMN, 1, 55_000, 70_000)], kinds=("imbibe", "surge"))
    assert d.casts[0].note == "up for Imbibe #1 and Surge #1"


def test_a_cast_whose_buff_no_one_had_as_the_window_hit_is_told_by_its_cast():
    """Its usual length reaches the window, and the records count it as not up."""
    d = made([window(1, 60_000)], [cast(HYMN, 1, 56_000, 64_000)])
    assert d.casts[0].note == "cast 4.0 s before #1" and d.windows[0].state == "uncovered"


def test_a_proc_covers_a_window_and_is_said_to_have_procced():
    ready = [PlayerReadyCooldown(player="Healer", spell_id=ASCENDANCE, spell_name="Ascendance", known_by="cast")]
    ws = [window(1, 60_000, active=[ASCENDANCE], ready_unused=ready), window(2, 90_000)]
    d = made(ws, [cast(ASCENDANCE, 1, 150_000, 165_000)])
    assert d.answer.text == "A raid cooldown was up 1 of the 2 times Imbibe hit."
    assert d.detail[0].text == "At Imbibe #1 that was an Ascendance that procced, with no cast in the log."
    w = d.windows[0]
    assert (w.state, w.up[0].procced, w.up[0].player, w.up[0].ref) == ("covered", True, None, None)
    assert w.answer.text == "An Ascendance that procced was up for Imbibe #1, with no cast in the log."
    assert w.row[0].text == "An Ascendance that procced was up, with no cast in the log."
    assert w.ready == []  # the proc is reason enough to hold the cast


def test_a_buff_with_no_cast_that_is_no_known_proc_is_not_called_one():
    d = made([window(1, 60_000, active=[HYMN])])
    assert d.answer.text == "A raid cooldown was up when Imbibe hit."
    assert [s.text for s in d.detail] == ["It was Divine Hymn, and the log shows no raid cooldown cast in this pull."]
    assert d.windows[0].row[0].text == "Divine Hymn was up, with no cast in the log."
    assert not d.windows[0].up[0].procced


def proc_rows(cast_ms: int) -> list[dict]:
    """A shaman's Ascendance procs at 50 s and is cast at ``cast_ms``; Imbibe hits at 100 s."""
    aura = {"data_type": "Buffs", "source_id": 2, "target_id": 2, "ability_id": ASCENDANCE_AURA}
    return [
        {"t_ms": 50_000, "type": "applybuff", **aura},
        {"t_ms": 56_000, "type": "removebuff", **aura},
        {"t_ms": cast_ms, "type": "cast", "source_id": 2, "target_id": -1, "ability_id": ASCENDANCE},
    ]


@pytest.mark.parametrize(("cast_ms", "ready"), [(200_000, True), (50_000, False)])
def test_a_proc_in_the_pull_never_puts_the_cooldown_on_cooldown(cast_ms, ready):
    """Availability counts casts, so only the same moment's cast does; the page then says neither spent nor to check."""
    defensive, offensive = load_cooldowns("defensive"), load_cooldowns("offensive")
    pull = make_pull(duration_ms=300_000, end_ms=300_000)
    actors = [
        Actor(
            actor_id=2, name="Healer", kind="player", wcl_type="Player", sub_type="Shaman", owner_id=None, game_id=None
        )
    ]
    a = annotate(pull, make_events(proc_rows(cast_ms)), None, actors)
    build = PlayerBuild(actor_id=2, spec_id=264, talents={101912: 1}, sets={}, auras_at_start=[])
    av = Availability(a, actors, [build], load_cooldown_builds(), defensive, offensive)
    (w,) = window_availability(av, [window(1, 100_000)])
    (told_of,) = made([w]).windows
    assert [(x.name, x.players) for x in told_of.ready] == ([("Ascendance", ["Healer"])] if ready else [])
    spent = [c.name for c in (*told_of.on_cooldown, *told_of.to_check)]
    assert spent == ([] if ready else ["Ascendance"])


def test_two_casts_whose_buffs_the_log_joins_both_count():
    ws = [window(1, 60_000, active=[HYMN])]
    d = made(ws, [cast(HYMN, 1, 50_000, 66_000), cast(HYMN, 2, 57_000, 65_000, who="Other", actor=2)])
    assert [c.shared_with for c in d.casts] == [["Other"], ["Healer"]]
    assert [c.player for c in d.windows[0].up] == ["Healer", "Other"]


def test_one_cast_just_before_and_a_question_do_not_repeat():
    spent = SpentCooldown(
        player="Healer",
        spell_id=CRY,
        spell_name=RAID[CRY],
        cast_ref=make_ref("CODE:1", "cd", CRY, 1),
        before_ms=14_000,
        certainty="prompt",
    )
    d = made([window(1, 60_000, spent_before=[spent])], [cast(CRY, 1, 46_000, 56_000)])
    assert d.windows[0].to_check == [] and d.windows[0].ended_before[0].gap_ms == 4_000
