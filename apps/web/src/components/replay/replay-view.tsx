// apps/web/src/components/replay/replay-view.tsx
//
// The pull page's replay: the pull animated from recorded data only, on the playhead the timeline shares (`?t`,
// lib/playhead.ts). This component reads the positions route, the timeline and the findings, wires the pure modules
// (tracks.ts, floor-geometry.ts, marks.ts) to the URL, and lays out the floor (stage.tsx) and its controls (controls.tsx) on
// one side and the side panel (side-panel.tsx) on the other. The selected moment's card says why it mattered for a key
// moment (key-moments.ts, why-card.tsx), else what its record says (moment-card.tsx). It is under the Moments list,
// and in a column of its own where Stacked is very wide.
//
// Playback is one requestAnimationFrame loop that moves the live playhead (the floor redraws from that); the URL's
// `?t` is written when it pauses or reaches the end. What this component reads off the playhead (the end, the phase,
// the followed player's death, the lens) renders it only when it changes (`usePlayheadSlice`). A scrub anywhere (the
// slider, the timeline, a moment, ± 5 s) moves the playhead, and a playhead moved by someone else while playing is
// picked up by the loop. Following a player is `?follow`. The selected ref (`?ref`, `?c`) is the selected moment
// (use-selection.ts): opening a ref anywhere on the page jumps the playhead to it and rings its spots; a mark on the
// floor, a moment row and previous/next select their ref quietly (panel/open-request.ts), so the detail window stays
// closed and the Moments card shows it. The lens (lenses.ts, remembered in the browser by lens-setting.ts) sits in the
// header. Pointing at a player on the floor or at their raid frame links the two (link.ts: the marker is ringed and
// named, the frame highlighted) without rendering this component; never in the URL. The boss's portrait comes from the
// boss art (`useBossArt`).
// Keys while focus is in the replay (but not on a button or field, which keep their own): Space plays and pauses, ← →
// step 5 s.
//
// States: the positions loading, a pull stored before positions (404 `positions_unavailable`, "Re-ingest this pull
// to see the replay", in the panel's place so the page doesn't jump), any other error, and the replay itself.

"use client";

import { isApiError } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { usePullFindings } from "@/components/pull/queries";
import { usePullContext } from "@/components/pull/use-pull-context";
import { useArtAttribution } from "@/components/shared/boss-art";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";
import { openMoment, selectQuietly } from "@/components/panel/open-request";
import { useAfterPaint } from "@/lib/after-paint";
import { useFocusActions, useFocusCluster, useFocusFailure, useFocusFollow, useFocusRef } from "@/lib/focus";
import { plural } from "@/lib/format";
import { commitPlayhead, currentPlayhead, dropLivePlayhead, setLivePlayhead, usePlayhead, usePlayheadSlice } from "@/lib/playhead";
import { pullTimelineQuery } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { ReplayControls, type Speed } from "./controls";
import type { FloorSource } from "./floor-geometry";
import { activeMarks, buildMoments, momentMatches, stepMoment, unplacedHits, type Mark, type Moment, type PullTimelineData } from "./moments/marks";
import { KeyList } from "./moments/key-list";
import { chosenKeyMoment, stepKeyMoment, type KeyMoment } from "./moments/key-moments";
import { LensSwitch } from "./lens-switch";
import { lensKeeps } from "./lenses";
import { useReplayLens } from "./lens-setting";
import { createLinkStore } from "./link";
import { MomentCard } from "./moments/moment-card";
import { isPositionsUnavailable, useNpcPortraitList, usePullPositions } from "./queries";
import { portraitUrls } from "./floor/portraits";
import { momentOf } from "./selection";
import { useReplayLayers } from "./settings";
import { RaidFrames } from "./raid-frames";
import { ReplaySidePanel, type PanelFilter } from "./side-panel";
import { ReplayStage } from "./floor/stage";
import { useReplayLayout } from "./layout";
import { deathAt, playersAlive, type PullPositionsData, type Unit } from "./tracks";
import { useKeyMoments } from "./moments/use-key-moments";
import { useScene } from "./use-scene";
import { useReplaySelection } from "./use-selection";
import { WhyCard } from "./moments/why-card";

const STAGE_HEIGHT = 460;
const STEP_MS = 5000;
/**
 * Stacked: the side panel at the floor's right with the selected moment's card under it, so the card never costs the
 * floor any width. From 1500 px the three stand in a row: the floor is at its greatest height there (stage.tsx) with
 * both columns beside it.
 */
const STACKED =
  "@[900px]/replay:grid @[900px]/replay:grid-cols-[minmax(0,1fr)_340px] @[900px]/replay:grid-rows-[auto_1fr] " +
  "@[1500px]/replay:grid-cols-[300px_minmax(0,1fr)_290px] @[1500px]/replay:grid-rows-1";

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

function ReplayHeader({ phase, floorNote, lens }: { phase?: string | null; floorNote?: string | null; lens?: ReactNode }) {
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
        Space plays · ← → 5 s · scroll or + − to zoom, 0 resets · drag to pan · click a player to follow them, a mark to select it
      </span>
      {lens}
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
  const followId = useFocusFollow();
  const { units, players, marks, markTimes, sourcesAt, phaseStarts, arenas, portraitSrc, overlay, lengthMs } = useScene(
    code,
    fight,
    positions,
    timeline,
    followId,
  );
  const [link] = useState(createLinkStore);
  const beside = useReplayLayout().layout === "beside";
  const findings = usePullFindings(code, fight);
  const { layers, toggle } = useReplayLayers();
  const { setFollow, setRef: setFocusRef } = useFocusActions();
  const durationMs = timeline.duration_ms;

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
  const { keys, story, mechanics, loading: keysLoading, missing } = useKeyMoments(code, fight, timeline);
  // Opening the replay draws the floor first; the list beside it, which has a height of its own, comes a frame later.
  const painted = useAfterPaint();
  const [filter, setFilter] = useState<PanelFilter>("key");
  const shownMoments = useMemo(
    () => (filter === "key" ? [] : moments.filter((m) => momentMatches(m, filter))),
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
  const atEnd = usePlayheadSlice((ms) => (ms ?? 0) >= durationMs);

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

  // Leaving Replay stops playback; the page it is left for shows its own `t`.
  useEffect(() => dropLivePlayhead, []);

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
  const jumpTo = useCallback(
    (ms: number) => {
      if (playing) pause();
      commitPlayhead(ms);
    },
    [playing, pause],
  );

  // ---- The selection: `?ref` on the replay (use-selection.ts), the moment it is and the lens -----------------
  const focusRef = useFocusRef();
  const focusCluster = useFocusCluster();
  const focusFailure = useFocusFailure();
  const { selection } = useReplaySelection({ code, fight, timeline, nameOf: names.mechanic, onJump: jumpTo });
  const [picked, setPicked] = useState<Moment | null>(null);
  const selectedMoment = momentOf(moments, focusRef, focusCluster, selection, picked, focusFailure);
  const [pickedKey, setPickedKey] = useState<KeyMoment | null>(null);
  const keyAt = { ref: focusRef, cluster: focusCluster, failure: focusFailure };
  // A finding's row is about the finding, whatever record it cites.
  const chosenKey =
    selectedMoment?.kind === "finding" ? null : chosenKeyMoment(keys.moments, keyAt, selection?.tMs ?? null, pickedKey);
  // The floor answers a choice first: the chosen moment's row and card follow it in a render of their own.
  const shownKey = useDeferredValue(chosenKey, null);
  const { lens, setLens } = useReplayLens();
  const lensIdle = usePlayheadSlice((ms) => lensKeeps(lens, { players, selection, followKey, ms: ms ?? 0 }) === null);
  const [showMoments, setShowMoments] = useState(0);
  const goToMoment = useCallback(
    (m: Moment) => {
      jumpTo(m.tMs);
      setPicked(m);
      setPickedKey(null);
      selectQuietly(m.ref, m.cluster ?? null, m.failure ?? null);
    },
    [jumpTo],
  );
  const goToKey = useCallback(
    (m: KeyMoment) => {
      jumpTo(m.tMs);
      setPicked(null);
      setPickedKey(m);
      if (m.ref === null) setFocusRef(null);
      // A step's time can differ from its record's, and stands. On this tab a moment opens no window.
      openMoment({ tMs: m.tMs, ref: m.ref, cluster: m.cluster, failure: m.failure });
    },
    [jumpTo, setFocusRef],
  );
  // Read when a step is asked for, so choosing a moment doesn't re-render the controls.
  const chosenRef = useRef(chosenKey);
  useEffect(() => {
    chosenRef.current = chosenKey;
  }, [chosenKey]);
  const stepMoments = useCallback(
    (direction: 1 | -1) => {
      const at = currentPlayhead() ?? 0;
      if (filter === "key") {
        const next = stepKeyMoment(keys.moments, chosenRef.current, at, direction);
        if (next) goToKey(next);
        return;
      }
      const next = stepMoment(shownMoments, at, direction);
      if (next) goToMoment(next);
    },
    [filter, keys, goToKey, shownMoments, goToMoment],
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
  const selectMark = useCallback((mark: Mark) => {
    // Quietly, like a moment row: the Moments tab comes forward with the card, the detail window stays closed.
    selectQuietly(mark.ref, mark.cluster && mark.cluster > 0 && mark.kind !== "death" ? mark.cluster : null, mark.failure ?? null);
    setShowMoments((n) => n + 1);
  }, []);

  // ---- The floor ----------------------------------------------------------
  const [floor, setFloor] = useState<number | null>(null);
  const [sourceKind, setSourceKind] = useState<FloorSource["kind"]>("grid");
  const floorNote =
    positions.uimap_ids.length > 1
      ? `${positions.uimap_ids.length} floors · drawing floor ${floor ?? "?"}`
      : null;
  const phases = useMemo(
    () => timeline.phases.map((p) => ({ ...p, name: p.name ?? names.phase(p.id) ?? p.id })),
    [timeline.phases, names],
  );
  const phase = usePlayheadSlice(
    (ms) => phases.find((ph) => (ms ?? 0) >= ph.start_ms && (ms ?? 0) < ph.end_ms)?.name ?? null,
  );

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

  const followName = followed?.name ?? null;
  const followDead = usePlayheadSlice((ms) => !!followed && deathAt(followed, ms ?? 0) !== null);
  const followInfo = useMemo(
    () => (followName === null ? null : { name: followName, dead: followDead }),
    [followName, followDead],
  );
  const unfollow = useCallback(() => setFollow(null), [setFollow]);

  // The stage, the side panel and the raid frames are memoized, so what they are handed is kept until it changes.
  const card = useMemo(
    () =>
      chosenKey ? (
        shownKey && <WhyCard moment={shownKey} story={story} mechanics={mechanics} timeline={timeline} selection={selection} />
      ) : focusRef && (selectedMoment || selection) ? (
        <MomentCard
          evidenceRef={focusRef}
          cluster={focusCluster}
          failure={focusFailure}
          moment={selectedMoment}
          selection={selection}
          failureSummary={(id) => names.mechanicFacts(id).failureSummary}
        />
      ) : null,
    [chosenKey, shownKey, story, mechanics, timeline, selection, focusRef, focusCluster, focusFailure, selectedMoment, names],
  );
  const keyList = useMemo(
    () =>
      painted ? (
        <KeyList
          keys={keys}
          story={story}
          timeline={timeline}
          chosen={shownKey}
          onChoose={goToKey}
          loading={keysLoading}
          missing={missing}
        />
      ) : null,
    [painted, keys, story, timeline, shownKey, goToKey, keysLoading, missing],
  );
  const raid = useMemo(
    () => (
      <RaidFrames
        positions={positions}
        players={players}
        followKey={followKey}
        onFollow={follow}
        mechanicName={names.mechanic}
        mechanicFacts={names.mechanicFacts}
        mechanicOfAbility={names.mechanicCount ? names.mechanicOfAbility : null}
        lengthMs={lengthMs}
        link={link}
      />
    ),
    [positions, players, followKey, follow, names, lengthMs, link],
  );

  return (
    <div onKeyDown={onKeyDown} data-playing={playing ? "" : undefined} className="@container/replay">
      <ReplayHeader
        phase={phase}
        floorNote={floorNote}
        lens={<LensSwitch lens={lens} idle={lensIdle} onLens={setLens} />}
      />
      <div className={cn("flex flex-wrap border-t border-line", !beside && STACKED)}>
        <div className={cn("flex min-w-0 flex-[999_1_560px] flex-col", !beside && "border-r border-line @[900px]/replay:row-span-2 @[1500px]/replay:row-span-1")}>
          <ReplayStage
            units={units}
            marks={marks}
            markTimes={markTimes}
            layers={layers}
            followKey={followKey}
            durationMs={durationMs}
            sourcesAt={sourcesAt}
            phaseStarts={phaseStarts}
            onSelectMark={selectMark}
            onFollow={follow}
            onFloor={setFloor}
            onSource={setSourceKind}
            selection={selection}
            lens={lens}
            link={link}
            bossPortraitSrc={portraitSrc}
            overlay={overlay}
          />
          <FloorCaption
            units={units}
            marks={marks}
            markTimes={markTimes}
            floor={floor}
            sourceKind={sourceKind}
            attribution={arenas?.attribution ?? null}
            bossArt={!!portraitSrc}
          />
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
            onUnfollow={unfollow}
            onScrub={scrub}
          />
        </div>
        <ReplaySidePanel
          moments={moments}
          filter={filter}
          onFilter={setFilter}
          onMoment={goToMoment}
          keyCount={keysLoading ? null : keys.moments.length}
          keyList={keyList}
          raid={raid}
          layers={layers}
          onToggleLayer={toggle}
          selectedMomentId={selectedMoment?.id ?? null}
          showMoments={showMoments}
          momentCard={beside ? card : null}
        />
        {beside ? null : (
          <div className="min-w-0 basis-full border-t border-line bg-s1 @[1500px]/replay:border-t-0" data-testid="replay-why">
            {card ?? (
              <p className="m-0 px-4 py-3.5 text-[13px] text-mut">Choose a moment to see why it mattered and what to do.</p>
            )}
          </div>
        )}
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
  bossArt,
}: {
  units: readonly Unit[];
  marks: readonly Mark[];
  markTimes: readonly number[];
  floor: number | null;
  sourceKind: FloorSource["kind"];
  attribution: string | null;
  /** The boss's journal portrait is there to draw: like the NPCs' own, it is attributed when the floor isn't. */
  bossArt: boolean;
}) {
  const ms = usePlayhead(250) ?? 0;
  const bossAttribution = useArtAttribution();
  const portraits = useNpcPortraitList();
  const npcArt = useMemo(() => portraitUrls(units, portraits?.portraits).size > 0, [units, portraits]);
  const artAttribution = npcArt ? portraits?.attribution : bossArt ? bossAttribution : null;
  const { players } = playersAlive(units, ms);
  // A death counts from its own moment, which the 250 ms reading may not have reached.
  const alive = usePlayheadSlice((at) => playersAlive(units, at ?? 0).alive);
  const unplaced = unplacedHits(activeMarks(marks, markTimes, ms));
  const art = sourceKind === "arena";
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 border-t border-line px-3.5 py-1.5 text-xs text-mut" data-testid="replay-caption">
      <span>
        {alive} of {players} players alive
      </span>
      {unplaced > 0 && (
        <span data-testid="replay-unplaced">
          {plural(unplaced, "hit")} here couldn&apos;t be placed
        </span>
      )}
      <span className="ml-auto">
        {art
          ? `Floor: game client art${attribution ? ` · ${attribution}` : ""}`
          : floor === null
            ? "No samples to draw"
            : "Plain grid: no arena background for this boss yet"}
        {!art && artAttribution ? ` · Portraits: ${artAttribution}` : ""}
      </span>
    </div>
  );
}
