"""
api/routes.py

The read endpoints under ``/v1``. Every one is a GET that reads the event store, the authored files and the
findings cache; none calls WCL or an LLM. Pulls are addressed by WCL fight ID.

Handlers are plain functions (FastAPI runs them in its thread pool). Those that read a pull's records or cached
findings hold the context lock, because the ``EncounterData`` LRU is shared and not thread-safe. The report detail
and night summary read only the read-model tables and the cached report metadata, so they don't take it.

In hosted mode every route that names a report depends on ``deps.readable_report`` (the evidence route on
``readable_ref``): the caller must be able to read the report, or the route answers 404 before it reads anything.
``GET /reports`` lists the reports the signed-in user opened or ingested. An app built without sign-in (the API's
unit tests) has no access check, so these dependencies pass every request.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from khadbot.api.burn_windows import build_burn_windows
from khadbot.api.damage_taken import build_damage_taken
from khadbot.api.deps import Caller, Ctx, Directory, readable_ref, readable_report
from khadbot.api.health_series import health_response
from khadbot.api.night import build_night, build_report_detail
from khadbot.api.night_mechanics import boss_mechanics_response
from khadbot.api.positions import positions_response
from khadbot.api.responses import bad_request, behind_access_check
from khadbot.api.scene import player_casts_response, scene_response
from khadbot.api.schemas import (
    BossMechanics,
    ErrorBody,
    EventsPage,
    Evidence,
    FindingsList,
    Health,
    NightSummary,
    PlayerCasts,
    PullBurnWindows,
    PullDamageTaken,
    PullDeaths,
    PullHealth,
    PullMechanics,
    PullOverview,
    PullPositions,
    PullScene,
    PullStory,
    PullTanks,
    PullTimeline,
    ReportDetail,
    ReportList,
)
from khadbot.api.story import build_deaths, build_mechanics, build_story
from khadbot.api.tanks import build_tanks
from khadbot.api.views import (
    ApiError,
    cached_findings,
    events_page,
    pull_overview,
    timeline,
)
from khadbot.encounter.evidence import UnresolvableRef, parse_ref

REPORT_CAP = 200
FINDINGS_CAP = 50


_NOT_FOUND = behind_access_check("Report or pull not ingested, or a report the caller cannot read")
_GATE = [Depends(readable_report)]

router = APIRouter(prefix="/v1", responses=bad_request("Invalid path or query parameter"))


@router.get("/health", response_model=Health, tags=["meta"])
def health(request: Request) -> Health:
    """
    Status, the API version, and what this server offers: one ``features`` flag per optional area, true only when that
    area's routes are mounted. Clients branch on ``features``.
    """
    return Health(features=request.app.state.features)


@router.get("/reports", response_model=ReportList, tags=["reports"])
def list_reports(directory: Directory, user: Caller) -> ReportList:
    """
    The reports the signed-in user opened or ingested, newest first, with their encounter and difficulty groups; a
    visitor has none. Listing does not check access again: a report whose last check is past its re-check age is
    marked `access_stale`, and opening it checks.
    """
    if directory is None or user is None:
        return ReportList(reports=[], truncated=False, total=0)
    return directory.reports_for(user.id, REPORT_CAP)


@router.get("/reports/{code}", response_model=ReportDetail, responses=_NOT_FOUND, tags=["reports"], dependencies=_GATE)
def get_report(code: str, ctx: Ctx) -> ReportDetail:
    """
    The report's groups in the order first pulled, each with its pull summaries in time order. A summary carries the
    pull's first death and, once worked out, what ended it, in the words of the pull's story.
    """
    # No lock: night_key reads config only, and the report answers while another request builds records.
    return build_report_detail(ctx.read_source, code, ctx.data.night_key, ctx.ordinals(code))


@router.get(
    "/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics",
    response_model=BossMechanics,
    responses={
        404: {
            "model": ErrorBody,
            "description": "Report not ingested or one the caller cannot read (`report_not_found`), or no loaded pull "
            "of that encounter and difficulty in it (`encounter_not_found`)",
        }
    },
    tags=["reports"],
    dependencies=_GATE,
)
def get_boss_mechanics(code: str, encounter_id: int, difficulty: int, ctx: Ctx, request: Request) -> Response:
    """
    Every mechanic of one boss with a failure rule, over the report's pulls of it: each occurrence (clean or failed,
    who was charged and hit), and per player failures, damage and the occurrences they could have failed, each split at
    the moment the pull was decided. Only pulls whose `state` is `ready` are counted. Gzipped when accepted.
    """
    return boss_mechanics_response(ctx, request, code, encounter_id, difficulty)


@router.get(
    "/reports/{code}/night", response_model=NightSummary, responses=_NOT_FOUND, tags=["reports"], dependencies=_GATE
)
def get_night(code: str, ctx: Ctx) -> NightSummary:
    """Report totals plus one section per encounter and difficulty: KPIs, trend, mechanic table and briefing."""
    return build_night(ctx.read_source, code, ctx.ordinals(code))


@router.get(
    "/reports/{code}/pulls/{fight}",
    response_model=PullOverview,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_pull(code: str, fight: int, ctx: Ctx) -> PullOverview:
    """
    The pull's outcome, length, phase reached and boss health, every death and damage window, and how far its data can
    be trusted: coverage, every ability the encounter file does not name, and anomalies.
    """
    with ctx.lock:
        return pull_overview(ctx.records(code, fight), ctx.data.friendly_registry())


@router.get(
    "/reports/{code}/pulls/{fight}/timeline",
    response_model=PullTimeline,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_timeline(code: str, fight: int, ctx: Ctx, request: Request) -> PullTimeline:
    """
    Phase spans and markers for deaths, mechanic clusters and failures, cooldown uses, damage and burn windows, each
    with its ref; the pull's dispels; and raid damage taken and healing per second. Deaths, clusters and failures
    carry where they took place when the log recorded it, and failures judged by position the distance the rule
    measured. Cooldown uses carry their caster's role when it is known.
    """
    with ctx.lock:
        r = ctx.records(code, fight)
        return timeline(
            r,
            ctx.data.cooldown_registries(r.pull.encounter_id),
            ctx.data.friendly_registry(),
            ctx.data.store.positions(r.pull.pull_key),
            builds=ctx.data.store.builds(r.pull.pull_key) or (),
            roles=getattr(request.app.state, "spec_roles", None),
            specs=getattr(request.app.state, "cooldown_specs", None),
        )


@router.get(
    "/reports/{code}/pulls/{fight}/positions",
    response_model=PullPositions,
    responses=behind_access_check(
        "Report or pull not ingested, a report the caller cannot read, or a pull ingested before positions were "
        "stored (positions_unavailable)"
    ),
    tags=["pulls"],
    dependencies=_GATE,
)
def get_positions(code: str, fight: int, ctx: Ctx, request: Request) -> Response:
    """
    The pull's unit tracks (players at one sample per 200 ms, NPCs whole), health at most once a second, the
    encounter file's debuffs on players with how each ended, all in world yards, and each player's role from their
    specialization. Gzipped when accepted; the ETag changes with the stored positions, events, builds, encounter file or
    what of the log was fetched. Answers 404 ``positions_unavailable`` for a pull ingested before positions were stored.
    """
    return positions_response(ctx, request, code, fight, getattr(request.app.state, "spec_roles", None))


@router.get(
    "/reports/{code}/pulls/{fight}/scene",
    response_model=PullScene,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_scene(code: str, fight: int, ctx: Ctx, request: Request) -> Response:
    """
    What the replay draws beside the pull's positions: each enemy cast with its caster, how it ended, who it was aimed
    at and who it hit; each cast that moves a unit; each dispel on a player; raid and ally utility; crowd control on
    players turned against the raid; interrupts and must-kick casts; who each boss was attacking; enemy buffs; debuffs
    that left something behind, stacks near a limit and those that burst; and the encounter file's replay facts. Units
    carry the positions' actor ID and instance. `gaps` names the sections whose rows are missing, so an empty section
    not listed there had none. Gzipped when accepted; the ETag changes with the stored events and positions, what was
    fetched, the encounter file, the spell lists and how the scene is worked out.
    """
    return scene_response(ctx, request, code, fight)


@router.get(
    "/reports/{code}/pulls/{fight}/scene/casts",
    response_model=PlayerCasts,
    responses={**_NOT_FOUND, 400: {"model": ErrorBody, "description": "Not one of the pull's players (unknown_actor)"}},
    tags=["pulls"],
    dependencies=_GATE,
)
def get_player_casts(
    code: str,
    fight: int,
    ctx: Ctx,
    request: Request,
    player: Annotated[int, Query(description="The player's actor ID")],
) -> Response:
    """
    One player's casts in log order, with who each was cast on, for following them on the replay. Casts only, never an
    aura. Gzipped when accepted; the ETag changes with the stored events and positions and how this is worked out.
    """
    return player_casts_response(ctx, request, code, fight, player)


@router.get(
    "/reports/{code}/pulls/{fight}/health",
    response_model=PullHealth,
    dependencies=_GATE,
    responses={**_NOT_FOUND, 400: {"model": ErrorBody, "description": "Bad window (bad_window) or unknown_actor"}},
    tags=["pulls"],
)
def get_pull_health(
    code: str,
    fight: int,
    ctx: Ctx,
    request: Request,
    t_from_ms: Annotated[int | None, Query(description="Window start, fight-relative ms (inclusive)")] = None,
    t_to_ms: Annotated[
        int | None, Query(description="Window end, fight-relative ms (inclusive); at most 30 s after start")
    ] = None,
    actor: Annotated[str | None, Query(description="A player's name or actor ID; needs a window")] = None,
) -> Response:
    """
    The players' health in a pull, from the health the log shows on each damage and heal row; `kind` says which of
    three reads it is. Without parameters (`raid`), the raid's average health and players alive for each second, from
    each player's lowest reading in that second, the dead counted as 0. With a window (`lows`), each player's lowest in
    it. With a window and `actor` (`readings`), that player's every reading in it. Gzipped when accepted; the ETag
    changes with the pull's stored events.
    """
    return health_response(ctx, request, code, fight, t_from_ms=t_from_ms, t_to_ms=t_to_ms, actor=actor)


@router.get(
    "/reports/{code}/pulls/{fight}/story",
    response_model=PullStory,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_story(code: str, fight: int, ctx: Ctx, request: Request) -> PullStory:
    """
    What ended the pull, how it got there and what to change, as sentences that each carry the evidence refs they rest
    on. A wipe names its cause as stated or `Probably`; one with no clear cause says what happened and claims nothing.
    A kill gives its closest calls. A pull whose encounter has no file names abilities and claims no failure.
    """
    return build_story(ctx, code, fight, getattr(request.app.state, "spec_roles", None))


@router.get(
    "/reports/{code}/pulls/{fight}/deaths",
    response_model=PullDeaths,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_deaths(code: str, fight: int, ctx: Ctx, request: Request) -> PullDeaths:
    """
    Every death of the pull: whether it came before, in or after the collapse, whether it could have been avoided, and
    three checks behind that: was there time, was anything ready, and was the hit avoidable or foreseeable. Each check
    carries its measured numbers and `limits` the ones they were judged by. A verdict is `avoidable` only for a failure
    charged to that player. Deaths after the pull was decided carry their checks and no verdict.
    """
    return build_deaths(ctx, code, fight, getattr(request.app.state, "spec_roles", None))


@router.get(
    "/reports/{code}/pulls/{fight}/mechanics",
    response_model=PullMechanics,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_mechanics(code: str, fight: int, ctx: Ctx, request: Request) -> PullMechanics:
    """
    Every mechanic of the pull and each time it came up, with the failures that stand out told apart from those under
    the limits. A failure that killed someone or was the raid's always stands out; one charged to a player does when it
    keeps happening, by the numbers in `limits`. `counts` holds both parts, so what a page leaves out can be said, and
    failures after the pull was decided are counted apart. A pull whose encounter has no file claims no failure and
    lists the damage players took by ability.
    """
    return build_mechanics(
        ctx,
        code,
        fight,
        getattr(request.app.state, "spec_roles", None),
        getattr(request.app.state, "cooldown_specs", None),
    )


@router.get(
    "/reports/{code}/pulls/{fight}/damage-taken",
    response_model=PullDamageTaken,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_damage_taken(code: str, fight: int, ctx: Ctx) -> PullDamageTaken:
    """
    Whether the raid's defensive cooldowns met the moments that needed them: each known damage window with what was up,
    what came after it and what was ready; the big hits no known window covers; and what each cast met. It says what
    the log shows and grades no cast: one between windows is a fact, and a cooldown that may have been back is a
    question. `limits` are the numbers it was worked out with.
    """
    return build_damage_taken(ctx, code, fight)


@router.get(
    "/reports/{code}/pulls/{fight}/burn-windows",
    response_model=PullBurnWindows,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_burn_windows(code: str, fight: int, ctx: Ctx) -> PullBurnWindows:
    """
    Each burn window of the pull: how long its adds lived where the encounter file measures that, and the offensive
    cooldowns active in it, kept back through it and cast before it. It grades none of them: through an optimal window
    one kept back is a question. A set of adds still up at the end has no length.
    """
    return build_burn_windows(ctx, code, fight)


@router.get(
    "/reports/{code}/pulls/{fight}/tanks",
    response_model=PullTanks,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_tanks(code: str, fight: int, ctx: Ctx) -> PullTanks:
    """
    Who held each boss, and what that meant for the stacks rules that fall on whoever holds one: each application, the
    defensives running as it landed, and for one past the limit what happened from the hit before. Players are those
    who held a boss in the log; no role is read from class or spec. `limits` are the numbers it was worked out with.
    """
    return build_tanks(ctx, code, fight)


@router.get(
    "/reports/{code}/pulls/{fight}/events",
    response_model=EventsPage,
    dependencies=_GATE,
    responses={**_NOT_FOUND, 400: {"model": ErrorBody, "description": "Bad window or unknown actor"}},
    tags=["pulls"],
)
def get_events(
    code: str,
    fight: int,
    ctx: Ctx,
    t_from_ms: Annotated[int, Query(description="Window start, fight-relative ms (inclusive)")],
    t_to_ms: Annotated[int, Query(description="Window end, fight-relative ms (inclusive); at most 30 s after start")],
    actor: Annotated[str | None, Query(description="Actor name or ID, as source or target")] = None,
    target: Annotated[str | None, Query(description="Actor name or ID, as target only")] = None,
    ability_id: int | None = None,
    types: Annotated[list[str] | None, Query(description="Event types to keep (repeat the parameter)")] = None,
) -> EventsPage:
    """Event rows in a window of at most 30 s, exactly as their ``event`` refs resolve, capped at 200 rows."""
    with ctx.lock:
        r = ctx.records(code, fight)
        return events_page(r, t_from_ms, t_to_ms, actor=actor, target=target, ability_id=ability_id, types=types)


@router.get(
    "/evidence/{ref}",
    response_model=Evidence,
    dependencies=[Depends(readable_ref)],
    responses={
        **behind_access_check("The ref is malformed, names no record or a report the caller cannot read"),
        501: {"model": ErrorBody, "description": "Raid-plan refs cannot be resolved yet"},
    },
    tags=["evidence"],
)
def get_evidence(ref: str, ctx: Ctx) -> Evidence:
    """
    The record a ref names (URL-encode the ref), as the analyst's verify step resolves it. ``kind`` says which record
    model ``record`` is: one per ref kind, so a client narrows on it.
    """
    try:
        parsed = parse_ref(ref)
    except UnresolvableRef as exc:
        raise ApiError(404, "unresolvable_ref", str(exc)) from None
    if parsed.kind == "plan":
        raise ApiError(501, "plan_refs_unavailable", "Raid plans aren't available yet, so plan refs cannot resolve.")
    try:
        with ctx.lock:
            record = ctx.data.resolve(ref)
    except UnresolvableRef as exc:
        raise ApiError(404, "unresolvable_ref", str(exc)) from None
    return Evidence.model_validate({"kind": parsed.kind, "ref": parsed.raw, "record": record})


@router.get(
    "/reports/{code}/pulls/{fight}/findings",
    response_model=FindingsList,
    responses=_NOT_FOUND,
    tags=["pulls"],
    dependencies=_GATE,
)
def get_findings(code: str, fight: int, ctx: Ctx) -> FindingsList:
    """Cached findings for the pull with ``stale`` set; empty when none are cached. Never runs the analyst."""
    with ctx.lock:
        pull = next((p for p in ctx.pulls(code) if p.fight_id == fight), None)
        if pull is None:
            raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
        found = cached_findings(ctx, pull)
    return FindingsList(findings=found[:FINDINGS_CAP], truncated=len(found) > FINDINGS_CAP, total=len(found))
