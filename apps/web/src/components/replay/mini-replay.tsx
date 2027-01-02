// apps/web/src/components/replay/mini-replay.tsx
//
// A few seconds of the pull on the floor, playing in a loop: 5 s before a moment to 3 s after it, with a line of what
// happens, pause and a slider. The detail window's Replay view (components/panel/), made to fit on a page too: it
// fills the height it is given, down to a 160 px floor.
//
// It draws the same scene as the Replay tab (use-scene.ts, stage.tsx) from a loop of its own (clock.ts), so the
// page's playhead never moves with it: no zoom and no clicks, the default layers whatever the reader chose there, the
// part of the floor the raid used in those seconds, and the players the record names ringed throughout, with nobody
// dimmed: a lens would black out half of every loop on so small a floor. Pass `clock` to share the loop with something
// drawn beside it.
//
// Positions are asked for when it mounts, never before. The line, the time and the controls are there at once, over a
// skeleton floor; the loop starts with the floor. A pull stored before positions says what to do instead. Under
// reduced motion it opens paused at the moment.

"use client";

import { isApiError } from "@khadbot/api-client";
import { PauseIcon, PlayIcon } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { PlayerName } from "@/components/shared/player-name";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";
import { formatClockTenths } from "@/lib/format";

import type { CaptionPart } from "./caption";
import { createLoopClock, useClockMs, useClockPlaying, type LoopClock } from "./clock";
import type { PullTimelineData } from "./moments/marks";
import { isPositionsUnavailable, usePullPositions } from "./queries";
import type { Selection } from "./selection";
import { DEFAULT_LAYERS } from "./settings";
import { ReplayStage, useReducedMotion } from "./floor/stage";
import type { PullPositionsData } from "./tracks";
import { useScene } from "./use-scene";

/** How long the loop runs before its moment, and after. */
export const LOOP_BEFORE_MS = 5000;
export const LOOP_AFTER_MS = 3000;

/** The loop around `tMs`, inside the pull. */
export function loopAround(tMs: number, durationMs: number): [number, number] {
  return [Math.max(0, tMs - LOOP_BEFORE_MS), Math.min(durationMs, tMs + LOOP_AFTER_MS)];
}

export interface MiniReplayProps {
  code: string;
  fight: number;
  timeline: PullTimelineData;
  /** The moment, fight ms. */
  tMs: number;
  /** The record it belongs to: its spots are drawn and its players ringed. */
  selection: Selection | null;
  /** What happens then: plain words, or a line in pieces (caption.ts). */
  caption: string | readonly CaptionPart[];
  /** A loop shared with something else on the page; its own unless given. */
  clock?: LoopClock;
}

export function MiniReplay({ code, fight, timeline, tMs, selection, caption, clock: shared }: MiniReplayProps) {
  const reducedMotion = useReducedMotion();
  const [start, end] = loopAround(tMs, timeline.duration_ms);
  const own = useMemo(() => createLoopClock(start, end, reducedMotion ? tMs : start), [start, end, tMs, reducedMotion]);
  const clock = shared ?? own;
  const positions = usePullPositions(code, fight);
  const ready = !!positions.data;
  // Whether it plays: the reader's choice, kept while the positions load.
  const [paused, setPaused] = useState(false);
  const [motion, setMotion] = useState(false);
  const wanted = !paused && (motion || !reducedMotion);
  useEffect(() => {
    if (!ready) return;
    if (wanted) clock.play();
    return () => clock.pause();
    // The clock itself is paused and played by the button from here on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, clock]);
  const running = useClockPlaying(clock);
  const playing = ready ? running : wanted;
  const toggle = () => {
    setPaused(playing);
    setMotion(!playing);
    if (!ready) return;
    if (playing) clock.pause();
    else clock.play();
  };

  let floor: ReactNode;
  if (positions.data) {
    floor = <Floor code={code} fight={fight} positions={positions.data} timeline={timeline} selection={selection} clock={clock} tMs={tMs} />;
  } else if (positions.isError) {
    floor = <NoFloor error={positions.error} onRetry={() => void positions.refetch()} />;
  } else {
    floor = (
      <div role="status" aria-busy="true" aria-label="Loading the replay" className="size-full">
        <SkeletonBlock height="100%" />
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="mini-replay">
      {/* The floor takes what height is left, from 160 px up to its own proportions. */}
      <div className="min-h-40 min-w-0 shrink grow-0 basis-[276px] border-b border-line bg-bg">{floor}</div>
      <p className="m-0 flex min-h-10 shrink-0 items-center px-3.5 pt-1 text-[13px] leading-[18px]" data-testid="mini-replay-caption">
        <span className="line-clamp-2">
          {typeof caption === "string"
            ? caption
            : caption.map((part, i) => (typeof part === "string" ? part : <PlayerName key={i} name={part.player} code={code} />))}
        </span>
      </p>
      <div className="flex h-10 shrink-0 items-center gap-2.5 px-3.5">
        <button
          type="button"
          data-mini-play=""
          aria-label={playing ? "Pause" : "Play"}
          title={playing ? "Pause" : "Play"}
          onClick={toggle}
          className="inline-flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-full bg-acc text-s1 hover:bg-acc/90"
        >
          {playing ? <PauseIcon className="size-3.5 fill-current" aria-hidden /> : <PlayIcon className="ml-px size-3.5 fill-current" aria-hidden />}
        </button>
        <LoopSlider clock={clock} tMs={tMs} />
        <span className="shrink-0 font-mono text-[11px] text-mut">
          loops {formatClockTenths(clock.startMs)} to {formatClockTenths(clock.endMs)}
        </span>
      </div>
    </div>
  );
}

/** Where the loop is, and the moment it is about. */
function LoopSlider({ clock, tMs }: { clock: LoopClock; tMs: number }) {
  const ms = useClockMs(clock, 50);
  const at = (t: number) => `${((Math.min(clock.endMs, Math.max(clock.startMs, t)) - clock.startMs) / (clock.endMs - clock.startMs)) * 100}%`;
  return (
    <div className="relative h-6 min-w-0 flex-1 rounded-sm has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-info">
      <div aria-hidden className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-s3">
        <div className="h-full rounded-full bg-acc" style={{ width: at(ms) }} />
      </div>
      <div aria-hidden className="absolute top-1/2 h-3.5 w-[3px] -translate-x-1/2 -translate-y-1/2 bg-ink" style={{ left: at(tMs) }} />
      <input
        type="range"
        min={Math.round(clock.startMs)}
        max={Math.round(clock.endMs)}
        step={100}
        value={Math.min(Math.round(clock.endMs), Math.max(Math.round(clock.startMs), ms))}
        aria-label="Moment in the loop"
        aria-valuetext={formatClockTenths(ms)}
        onChange={(e) => clock.seek(Number(e.currentTarget.value))}
        className="absolute inset-0 m-0 size-full cursor-pointer opacity-0"
      />
    </div>
  );
}

function Floor({
  code,
  fight,
  positions,
  timeline,
  selection,
  clock,
  tMs,
}: {
  code: string;
  fight: number;
  positions: PullPositionsData;
  timeline: PullTimelineData;
  selection: Selection | null;
  clock: LoopClock;
  tMs: number;
}) {
  const { units, players, marks, markTimes, sourcesAt, phaseStarts, portraitSrc, overlay } = useScene(code, fight, positions, timeline);
  const crop = useMemo(() => [clock.startMs, clock.endMs] as const, [clock]);
  const ringed = useMemo(() => {
    const names = new Set(selection?.involved ?? []);
    return new Set(players.filter((u) => names.has(u.name)).map((u) => u.key));
  }, [players, selection]);
  return (
    <ReplayStage
      still={`The raid's positions around ${formatClockTenths(tMs)}`}
      clock={clock}
      cropMs={crop}
      ringed={ringed}
      units={units}
      marks={marks}
      markTimes={markTimes}
      layers={DEFAULT_LAYERS}
      followKey={null}
      durationMs={timeline.duration_ms}
      sourcesAt={sourcesAt}
      phaseStarts={phaseStarts}
      selection={selection}
      bossPortraitSrc={portraitSrc}
      overlay={overlay}
    />
  );
}

function NoFloor({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const missing = isPositionsUnavailable(error);
  const limit = requestLimit(error);
  return (
    <div className="flex size-full flex-col items-center justify-center gap-1 px-6 text-center" data-testid="mini-replay-unavailable">
      <p className="m-0 text-[13px] font-medium">
        {missing ? "No positions for this pull" : (limit?.title ?? "The replay couldn't be shown")}
      </p>
      <p className="m-0 text-xs text-mut">
        {missing ? "Re-ingest this pull to see the replay" : (limit?.body ?? (isApiError(error) ? error.message : "Something went wrong"))}
      </p>
      {missing ? null : (
        <button type="button" onClick={onRetry} className="mt-1 cursor-pointer rounded-sm border border-line bg-s2 px-2.5 py-1 text-xs text-ink hover:bg-s3">
          Try again
        </button>
      )}
    </div>
  );
}
