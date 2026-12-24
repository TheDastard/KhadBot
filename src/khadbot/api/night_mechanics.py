"""
api/night_mechanics.py

The builder behind ``GET /v1/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics``: one boss's mechanics
over a night, counted from the stored occurrences (``pull_occurrences``), and what a pull's read-model row says about
its night data.

Only pulls whose stored night key is the current one are counted: an older one was worked out under other rules or
another encounter file, so its rows could disagree with the pull's own page. The route says which pulls it left out.
Every figure that a wipe's cutoff divides is served as two, and the two add up to the whole, which equals the pulls'
own mechanic records.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal, cast

from fastapi import Request, Response

from khadbot.api.cache_headers import revalidated_response
from khadbot.api.schemas import (
    BossMechanic,
    BossMechanics,
    BossOccurrence,
    BossPlayer,
    BossPull,
    BossReading,
    BossTally,
    NightState,
    PullCauseBrief,
)
from khadbot.api.views import ApiContext, ApiError, difficulty_name
from khadbot.encounter.analysis.mechanic_text import NightFigures, night_summary
from khadbot.encounter.analysis.occurrences import basis, charges, has_chances
from khadbot.encounter.analysis.story_text import StorySubject
from khadbot.encounter.config_files import EncounterFile, Mechanic, load_encounter_view
from khadbot.encounter.models import make_ref

if TYPE_CHECKING:
    from khadbot.db.read_models import OccurrenceRow, PlayerRow, PullRow

# Raise it when what the route answers from the same rows changes, a word of ``summary`` included: a browser asks again
# with the last answer's ETag, and would be told nothing changed.
BODY_VERSION = "2"

# ---------------------------------------------------------------------------
# A pull's row
# ---------------------------------------------------------------------------


def night_state(pull: PullRow, current: str | None) -> NightState:
    """Whether the pull's stored night data is that of ``current``, the key it would be worked out under now."""
    if pull.night_key is None:
        return "pending"
    return "ready" if pull.night_key == current else "stale"


def cause_brief(pull: PullRow, state: NightState) -> PullCauseBrief | None:
    """What ended the pull, as stored; None unless its night data is current."""
    if state != "ready" or pull.cause_short is None:
        return None
    sources = []
    for entry in pull.cause_sources or []:
        kind, _, source = entry.partition(":")
        sources.append(StorySubject.model_validate({"kind": kind, "id": source or None}))
    return PullCauseBrief(
        short=pull.cause_short,
        basis=cast(Literal["cause", "facts", "short", "kill"], pull.cause_basis),
        sure=bool(pull.cause_sure),
        cause=pull.cause_id,
        sources=sources,
    )


# ---------------------------------------------------------------------------
# One mechanic over the night
# ---------------------------------------------------------------------------


class _Tally:
    """One player's figures for one mechanic, each as [before the pull was decided, after it]."""

    def __init__(self) -> None:
        self.failures = [0, 0]
        self.damage = [0, 0]
        self.failed_damage = [0, 0]
        self.chances = [0, 0]
        self.failed_chances = [0, 0]


def _occurrence(row: OccurrenceRow) -> BossOccurrence:
    from khadbot.db.read_models import occurrence_players

    players = occurrence_players(row)
    return BossOccurrence(
        fight=row.fight_id,
        n=row.n,
        ref=row.ref,
        t_ms=row.t_ms,
        end_ms=row.end_ms,
        outcome=cast(Literal["clean", "failed", "unresolved"], row.outcome),
        after_wipe=row.after_wipe,
        failures=row.failures,
        measured=row.measured,
        started=row.started,
        damage=row.damage,
        hit=[p.actor_id for p in players if p.hits],
        players=[
            BossReading(
                actor_id=p.actor_id,
                failures=p.failures - p.failures_after,
                failures_after_wipe=p.failures_after,
                measured=p.measured,
                dist_yd=p.dist_yd,
            )
            for p in players
            if p.failures or p.measured is not None or p.dist_yd is not None
        ],
    )


def mechanic_over_night(
    m: Mechanic, rows: Sequence[OccurrenceRow], kills: set[int], ready: Sequence[int], code: str
) -> BossMechanic:
    """
    One mechanic with a failure rule over ``rows``, its occurrence rows of the counted pulls in pull and time order.
    ``kills`` are the fight IDs that are kills, and ``ready`` those of every counted pull of report ``code``.
    """
    from khadbot.db.read_models import occurrence_players

    assert m.failure is not None
    rate = has_chances(m.failure)
    tallies: defaultdict[int, _Tally] = defaultdict(_Tally)
    judged = [0, 0]
    failed = [0, 0]
    failed_pulls: list[set[int]] = [set(), set()]
    shown = []
    for row in rows:
        counted = row.part == "judged" and row.outcome in ("clean", "failed")
        if counted:
            judged[row.after_wipe] += 1
        if row.outcome == "failed":
            failed[row.after_wipe] += 1
            failed_pulls[row.after_wipe].add(row.fight_id)
        if row.part == "judged" and row.outcome != "not_judged":
            shown.append(_occurrence(row))
        for p in occurrence_players(row):
            tally = tallies[p.actor_id]
            tally.failures[0] += p.failures - p.failures_after
            tally.failures[1] += p.failures_after
            tally.damage[0] += p.damage - p.damage_after
            tally.damage[1] += p.damage_after
            tally.failed_damage[0] += p.failed_damage - p.failed_damage_after
            tally.failed_damage[1] += p.failed_damage_after
            if rate and counted and p.could:
                # Their own first failure dates a failed chance; the occurrence's dates one they got right.
                late = p.failures_after == p.failures if p.failures else row.after_wipe
                tally.chances[late] += 1
                tally.failed_chances[late] += bool(p.failures)
    before = failed_pulls[0] - kills
    won = kills & set(ready)
    # What the words count: the mechanic's record on each pull that failed it, or every pull when none did.
    found = failed_pulls[0] | failed_pulls[1]
    refs = [make_ref(f"{code}:{f}", "mech", m.id) for f in ready if f in found]
    casts = m.failure.rule in ("cast_completed", "not_interrupted")
    figures = NightFigures(
        wipes=len(ready) - len(won),
        kills=len(won),
        wipes_failed=len(before),
        wipes_failed_after=len(failed_pulls[1] - kills - before),
        kills_failed=len(found & kills),
        judged=judged[0],
        finished=tuple(int(o.measured or 0) for o in shown if o.outcome == "failed" and not o.after_wipe)
        if casts
        else (),
        several=any((o.started or 0) > 1 for o in shown),
    )
    return BossMechanic(
        mechanic_id=m.id,
        name=m.name,
        kind=m.kind,
        rule=m.failure.rule,
        basis=basis(m.failure),
        charges=charges(m.failure),
        wipes_failed=len(before),
        wipes_failed_after_wipe=len(failed_pulls[1] - kills - before),
        kills_failed=len((failed_pulls[0] | failed_pulls[1]) & kills),
        occurrences_judged=judged[0],
        occurrences_judged_after_wipe=judged[1],
        occurrences_failed=failed[0],
        occurrences_failed_after_wipe=failed[1],
        summary=night_summary(m.failure, refs or [make_ref(f"{code}:{f}", "pull") for f in ready], figures),
        occurrences=shown,
        players=[
            BossTally(
                actor_id=actor,
                failures=t.failures[0],
                failures_after_wipe=t.failures[1],
                damage_taken=t.damage[0],
                damage_taken_after_wipe=t.damage[1],
                failed_damage=t.failed_damage[0],
                failed_damage_after_wipe=t.failed_damage[1],
                chances=t.chances[0] if rate else None,
                chances_after_wipe=t.chances[1] if rate else None,
                failed_chances=t.failed_chances[0] if rate else None,
                failed_chances_after_wipe=t.failed_chances[1] if rate else None,
            )
            for actor, t in sorted(tallies.items())
        ],
    )


def boss_mechanics(
    encounter_id: int,
    difficulty: int,
    enc: EncounterFile | None,
    pulls: Sequence[tuple[int, PullRow, NightState]],
    players: Sequence[PlayerRow],
    rows: Sequence[OccurrenceRow],
) -> BossMechanics:
    """
    The response from ``pulls`` (ordinal, row and state, in time order) and the player and occurrence rows of the
    ready ones; rows of any other pull are ignored.
    """
    ready = {p.fight_id: i for i, (_, p, state) in enumerate(pulls) if state == "ready"}
    kills = {p.fight_id for _, p, _ in pulls if p.kill}
    by_mechanic: dict[str, list[OccurrenceRow]] = defaultdict(list)
    for row in sorted((r for r in rows if r.fight_id in ready), key=lambda r: (ready[r.fight_id], r.t_ms, r.n)):
        by_mechanic[row.mechanic_id].append(row)
    seen: dict[int, PlayerRow] = {}
    for player in sorted((x for x in players if x.fight_id in ready), key=lambda x: ready[x.fight_id]):
        known = seen.get(player.actor_id)
        if known is None or player.role is not None:
            seen[player.actor_id] = player
    return BossMechanics(
        encounter_id=encounter_id,
        encounter_name=pulls[0][1].encounter_name,
        difficulty=difficulty,
        difficulty_name=difficulty_name(difficulty),
        pulls=[
            BossPull(
                fight=p.fight_id,
                ordinal=ordinal,
                label=f"P{ordinal}",
                outcome="kill" if p.kill else "wipe",
                duration_ms=p.duration_ms,
                decided_ms=None if p.kill else p.cutoff_ms,
                state=state,
            )
            for ordinal, p, state in pulls
        ],
        players=[
            BossPlayer.model_validate(
                {"actor_id": x.actor_id, "name": x.name, "class_name": x.class_name, "role": x.role}
            )
            for _, x in sorted(seen.items())
        ],
        mechanics=[
            mechanic_over_night(m, by_mechanic.get(m.id, []), kills, list(ready), pulls[0][1].report_code)
            for m in (enc.mechanics if enc else [])
            if m.failure is not None
        ],
    )


# ---------------------------------------------------------------------------
# The route's answer
# ---------------------------------------------------------------------------


def boss_mechanics_response(
    ctx: ApiContext, request: Request, code: str, encounter_id: int, difficulty: int
) -> Response:
    """
    ``BossMechanics`` as JSON, gzipped when accepted, or a 304 when ``If-None-Match`` names its ETag. Raises
    ``report_not_found`` and 404 ``encounter_not_found`` (the report has no pull of that encounter and difficulty).
    """
    source = ctx.read_source
    loaded = [
        f.pull for f in source.pulls(code) if f.pull.encounter_id == encounter_id and f.pull.difficulty == difficulty
    ]
    if not loaded:
        raise ApiError(404, "encounter_not_found", f"Report {code} has no pull of encounter {encounter_id} there.")
    ordinals = ctx.ordinals(code)
    if not all(p.fight_id in ordinals for p in loaded):
        ordinals = {p.fight_id: i for i, p in enumerate(loaded, start=1)}
    current = ctx.data.night_key(encounter_id, difficulty)
    pulls = [(ordinals[p.fight_id], p, night_state(p, current)) for p in loaded]
    ready = [p.fight_id for _, p, state in pulls if state == "ready"]
    # The rows of a pull are replaced only with its pulls row, so these name every input of the body but this code.
    inputs = [
        BODY_VERSION,
        current,
        *(f"{i}:{p.records_hash}:{p.read_model_version}:{p.night_key}" for i, p, _ in pulls),
    ]
    etag = f'"{hashlib.sha256("|".join(inputs).encode()).hexdigest()[:24]}"'

    def build() -> bytes:
        players, rows = source.night_rows(code, ready)
        enc = load_encounter_view(encounter_id, difficulty, ctx.data.encounter_root_for(encounter_id))
        return boss_mechanics(encounter_id, difficulty, enc, pulls, players, rows).model_dump_json().encode()

    return revalidated_response(request, etag, build)


__all__ = ["boss_mechanics", "boss_mechanics_response", "cause_brief", "mechanic_over_night", "night_state"]
