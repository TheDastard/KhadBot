// apps/web/src/components/replay/replay-view.tsx
//
// The pull page's replay: the pull animated from recorded data only, on the playhead the timeline shares (`?t`,
// lib/playhead.ts). This component reads the positions route, the timeline and the findings, wires the pure modules
// (tracks.ts, floor.ts, marks.ts) to the URL, and lays out the floor (stage.tsx) and its controls (controls.tsx) on
// the left and the side panel (side-panel.tsx) on the right.
//
// Playback is one requestAnimationFrame loop that moves the live playhead (the floor redraws from that); the URL's
// `?t` is written when it pauses or reaches the end. A scrub anywhere (the slider, the timeline, a moment, ± 5 s) moves
// the playhead, and a playhead moved by someone else while playing is picked up by the loop. Following a player is
// `?follow`; selecting a hit or death mark on the floor is `?ref` (and `?c`), exactly as a timeline marker sets them.
// Keys while focus is in the replay (but not on a button or field, which keep their own): Space plays and pauses, ← →
// step 5 s.
//
// States: the positions loading, a pull stored before positions (404 `positions_unavailable`, "Re-ingest this pull
// to see the replay", in the panel's place so the page doesn't jump), any other error, and the replay itself.

"use client";

import { isApiError } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { usePullFindings } from "@/components/pull/queries";
import { usePullContext } from "@/components/pull/use-pull-context";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";
import { useFocusActions, useFocusFollow } from "@/lib/focus";
import { commitPlayhead, currentPlayhead, setLivePlayhead, usePlayhead } from "@/lib/playhead";
import { pullTimelineQuery } from "@/lib/queries";

import { ReplayControls, type Speed } from "./controls";
import { floorSource } from "./floor";
import { activeMarks, buildMarks, buildMoments, momentMatches, stepMoment, unplacedHits, type Mark, type Moment, type MomentFilter, type PullTimelineData } from "./marks";
import { isPositionsUnavailable, useFloorList, usePullPositions } from "./queries";
import { useReplayLayers } from "./settings";
import { ReplaySidePanel } from "./side-panel";
import { ReplayStage } from "./stage";
import { buildUnits, deathAt, playerAt, type PullPositionsData, type Unit } from "./tracks";

const STAGE_HEIGHT = 460;
const STEP_MS = 5000;

export function ReplayView({ code, fight }: { code: string; fight: number }) {
  const positions = usePullPositions(code, fight);
  const timeline = useQuery(pullTimelineQuery(code, fight));
  const error = positions.error ?? timeline.error;
  return (
    <section
      aria-labelledby="replay-heading"
      data-testid="replay"
      className="min-w-0 overflow-hidden rounded-sm border border-line bg-s1"
    >
      {isPositionsUnavailable(positions.error) ? (
        <>
          <ReplayHeader />
          <div
          className="flex flex-col items-center justify-center gap-1.5 border-t border-line bg-bg px-6 text-center"
          style={{ height: 220 }}
          data-testid="replay-unavailable"
        >
          <p className="m-0 text-sm font-medium">No positions for this pull</p>
          <p className="m-0 text-[13px] text-info">Re-ingest this pull to see the replay</p>
          <p className="m-0 max-w-[460px] text-xs text-mut">
            It was stored before KhadBot kept positions. Opening it again from the log fetches them.
          </p>
          </div>
        </>
      ) : error ? (
        <>
          <ReplayHeader />
          <div className="border-t border-line p-4">
            <ErrorState
              tone="bad"
              where="Replay"
              code={isApiError(error) ? error.code : "unexpected_error"}
              error={error}
              title={requestLimit(error)?.title ?? "The replay couldn't be shown"}
              body={requestLimit(error)?.body ?? (error as Error).message}
              action={{
                label: "Try again",
                onClick: () => {
                  if (positions.isError) void positions.refetch();
                  if (timeline.isError) void timeline.refetch();
                },
              }}
            />
          </div>
        </>
      ) : !positions.data || !timeline.data ? (
        <>
          <ReplayHeader />
          <div role="status" aria-busy="true" aria-label="Loading the replay" className="border-t border-line">
            <SkeletonBlock height={STAGE_HEIGHT} />
          </div>
        </>
      ) : (
        <ReplayBody code={code} fight={fight} positions={positions.data} timeline={timeline.data} />
      )}
    </section>
  );
}

function ReplayHeader({ phase, floorNote }: { phase?: string | null; floorNote?: string | null }) {
  return (
    <div className="flex flex-wrap items-center gap-2.5 px-3.5 py-2.5">
      <h2 id="replay-heading" className="m-0 text-base leading-[1.3]">
        Replay
      </h2>
      {phase && (
        <span className="rounded-full border border-info/40 px-2 py-0.5 text-xs text-info" data-testid="replay-phase">
          {phase}
        </span>
      )}
      {floorNote && <span className="text-xs text-mut">{floorNote}</span>}
      <span id="replay-keys" className="ml-auto text-xs text-mut">
        Space plays · ← → 5 s · scroll or + − to zoom, 0 resets · drag to pan · click a dot to follow it
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// The replay
// ---------------------------------------------------------------------------

function ReplayBody({
  code,
  fight,
  positions,
  timeline,
}: {
  code: string;
  fight: number;
  positions: PullPositionsData;
  timeline: PullTimelineData;
}) {
  const { names } = usePullContext(code, fight);
  const findings = usePullFindings(code, fight);
  const floors = useFloorList();
  const { layers, toggle } = useReplayLayers();
  const { setRef, setRefAtCluster, setFollow } = useFocusActions();
  const followId = useFocusFollow();
  const durationMs = timeline.duration_ms;

  const units = useMemo(() => buildUnits(positions, timeline.deaths), [positions, timeline.deaths]);
  const players = useMemo(() => units.filter((u) => u.kind === "player"), [units]);
  const marks = useMemo(() => buildMarks(timeline, names.mechanic), [timeline, names.mechanic]);
  const markTimes = useMemo(() => marks.map((m) => m.tMs), [marks]);
  const findingList = useMemo(
    () => (findings.data?.findings ?? []).flatMap((entry) => entry.findings),
    [findings.data],
  );
  const allMoments = useMemo(
    () => buildMoments(timeline, findingList, names.mechanic),
    [timeline, findingList, names.mechanic],
  );
  const moments = useMemo(
    () => (layers.findings ? allMoments : allMoments.filter((m) => m.kind !== "finding")),
    [allMoments, layers.findings],
  );
  const [filter, setFilter] = useState<MomentFilter>("all");
  const shownMoments = useMemo(
    () => moments.filter((m) => momentMatches(m, filter)),
    [moments, filter],
  );

  const followKey = followId === null ? null : String(followId);
  const followed = followKey ? players.find((u) => u.key === followKey) ?? null : null;

  // ---- Playback ----------------------------------------------------------
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(1);
  const speedRef = useRef<Speed>(speed);
  useEffect(() => {
    speedRef.current = speed;
  }, [speed]);
  const msRef = useRef(0);
  const playhead = usePlayhead(100) ?? 0;
  const atEnd = playhead >= durationMs;

  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    let ms = Math.min(durationMs, Math.max(0, currentPlayhead() ?? 0));
    if (ms >= durationMs) ms = 0;
    let setTo = ms;
    setLivePlayhead(ms);
    let raf = 0;
    const tick = (now: number) => {
      // A scrub elsewhere while playing moves the playhead: carry on from there.
      const cur = currentPlayhead();
      if (cur !== null && cur !== setTo) ms = cur;
      ms = Math.min(durationMs, ms + (now - last) * speedRef.current);
      last = now;
      setTo = ms;
      msRef.current = ms;
      setLivePlayhead(ms);
      if (ms >= durationMs) {
        commitPlayhead(durationMs);
        setPlaying(false);
        return;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, durationMs]);

  const pause = useCallback(() => {
    setPlaying(false);
    commitPlayhead(currentPlayhead() ?? msRef.current);
  }, []);
  const togglePlay = useCallback(() => (playing ? pause() : setPlaying(true)), [playing, pause]);
  const moveTo = useCallback(
    (ms: number) => {
      const clamped = Math.min(durationMs, Math.max(0, ms));
      if (playing) setLivePlayhead(clamped);
      else commitPlayhead(clamped);
    },
    [playing, durationMs],
  );
  const step = useCallback((delta: number) => moveTo((currentPlayhead() ?? 0) + delta), [moveTo]);
  const goToMoment = useCallback(
    (m: Moment) => {
      if (playing) pause();
      commitPlayhead(m.tMs);
    },
    [playing, pause],
  );
  const stepMoments = useCallback(
    (direction: 1 | -1) => {
      const next = stepMoment(shownMoments, currentPlayhead() ?? 0, direction);
      if (next) goToMoment(next);
    },
    [shownMoments, goToMoment],
  );
  const scrub = useCallback(
    (ms: number) => {
      if (playing) setPlaying(false);
      commitPlayhead(ms);
    },
    [playing],
  );

  const follow = useCallback(
    (u: Unit) => setFollow(followKey === u.key ? null : u.actorId),
    [setFollow, followKey],
  );
  const selectMark = useCallback(
    (mark: Mark) => {
      if (mark.cluster && mark.cluster > 0 && mark.kind !== "death") setRefAtCluster(mark.ref, mark.cluster);
      else setRef(mark.ref);
    },
    [setRef, setRefAtCluster],
  );

  // ---- The floor ----------------------------------------------------------
  const [floor, setFloor] = useState<number | null>(null);
  const sourceFor = useCallback((uimapId: number | null) => floorSource(floors, uimapId), [floors]);
  const source = sourceFor(floor);
  const floorName = source.kind === "grid" ? null : source.art.name;
  const floorNote =
    positions.uimap_ids.length > 1
      ? `${positions.uimap_ids.length} floors · drawing ${floorName ?? `floor ${floor ?? "?"}`}`
      : null;
  const phases = useMemo(
    () => timeline.phases.map((p) => ({ ...p, name: p.name ?? names.phase(p.id) ?? p.id })),
    [timeline.phases, names],
  );
  const phase = phases.find((ph) => playhead >= ph.start_ms && playhead < ph.end_ms)?.name ?? null;

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) return;
    const target = e.target as HTMLElement;
    if (target.closest("button, input, select, textarea, a, [role=tablist]")) return;
    if (e.key === " ") {
      e.preventDefault();
      togglePlay();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      step(e.key === "ArrowLeft" ? -STEP_MS : STEP_MS);
    }
  };

  const followInfo = followed
    ? { name: followed.name, dead: !!followed && deathAt(followed, playhead) !== null }
    : null;

  return (
    <div onKeyDown={onKeyDown} data-playing={playing ? "" : undefined}>
      <ReplayHeader phase={phase} floorNote={floorNote} />
      <div className="flex flex-wrap border-t border-line">
        <div className="flex min-w-0 flex-[999_1_560px] flex-col border-r border-line">
          <ReplayStage
            units={units}
            marks={marks}
            markTimes={markTimes}
            layers={layers}
            followKey={followKey}
            durationMs={durationMs}
            sourceFor={sourceFor}
            onSelectMark={selectMark}
            onFollow={follow}
            onFloor={setFloor}
          />
          <FloorCaption units={units} marks={marks} markTimes={markTimes} floor={floor} sourceKind={source.kind} attribution={floors?.attribution ?? null} />
          <ReplayControls
            durationMs={durationMs}
            playing={playing}
            atEnd={atEnd}
            speed={speed}
            moments={moments}
            phases={phases}
            follow={followInfo}
            onTogglePlay={togglePlay}
            onStep={step}
            onMoment={stepMoments}
            onSpeed={setSpeed}
            onUnfollow={() => setFollow(null)}
            onScrub={scrub}
          />
        </div>
        <ReplaySidePanel
          moments={moments}
          filter={filter}
          onFilter={setFilter}
          onMoment={goToMoment}
          players={players}
          followKey={followKey}
          onFollow={follow}
          layers={layers}
          onToggleLayer={toggle}
        />
      </div>
    </div>
  );
}

/** Under the floor: who is alive, the hits at the playhead that have no place, and what the floor is drawn from. */
function FloorCaption({
  units,
  marks,
  markTimes,
  floor,
  sourceKind,
  attribution,
}: {
  units: readonly Unit[];
  marks: readonly Mark[];
  markTimes: readonly number[];
  floor: number | null;
  sourceKind: ReturnType<typeof floorSource>["kind"];
  attribution: string | null;
}) {
  const ms = usePlayhead(250) ?? 0;
  let alive = 0;
  let seen = 0;
  for (const u of units) {
    if (u.kind !== "player") continue;
    const at = playerAt(u, ms);
    if (!at) continue;
    seen += 1;
    if (!at.dead) alive += 1;
  }
  const unplaced = unplacedHits(activeMarks(marks, markTimes, ms));
  const art = sourceKind === "minimap" || sourceKind === "world-map";
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 border-t border-line px-3.5 py-1.5 text-xs text-mut" data-testid="replay-caption">
      <span>
        {alive} of {seen} players alive
      </span>
      {unplaced > 0 && (
        <span data-testid="replay-unplaced">
          {unplaced} {unplaced === 1 ? "hit" : "hits"} here couldn&apos;t be placed
        </span>
      )}
      <span className="ml-auto">
        {art
          ? `Floor: game client art${attribution ? ` · ${attribution}` : ""}`
          : sourceKind === "not-uploaded"
            ? "Plain grid: this floor's art isn't uploaded yet"
            : floor === null
              ? "No samples to draw"
              : "Plain grid: no art for this floor yet"}
      </span>
    </div>
  );
}
