// apps/web/src/components/replay/controls.tsx
//
// The replay's transport under the floor: previous and next moment, back and forward 5 s, play and pause, the clock,
// the speed (½x, 1x, 2x, 4x), the follow chip, and the playhead slider with the pull's moments as ticks and its phases
// as bands. The clock and the slider follow the playhead by writing to their elements from a subscription, so playback
// re-renders no React component here.
//
// While the slider is held (a pointer down on it, or one of its keys), it moves the playhead live, as the pull strip
// does, and the address is written once, on letting go: some browsers limit how often a page may write its history.

"use client";

import { memo, useLayoutEffect, useRef } from "react";

import { formatClock, formatClockTenths } from "@/lib/format";
import { currentPlayhead, setLivePlayhead, subscribePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import type { Moment, MomentKind } from "./moments/marks";

export const SPEEDS = [0.5, 1, 2, 4] as const;
export type Speed = (typeof SPEEDS)[number];

const SPEED_LABEL: Record<Speed, string> = { 0.5: "½×", 1: "1×", 2: "2×", 4: "4×" };

export const TICK_FILL: Record<MomentKind, string> = {
  failure: "fill-bad",
  death: "fill-ink",
  finding: "fill-info",
  cast: "fill-warn",
};

/** The keys that move a range input. */
const SLIDER_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);

const ICON_BUTTON =
  "inline-flex size-9 items-center justify-center rounded-sm border border-line bg-s2 text-ink hover:bg-s3 disabled:text-mut";

export interface ControlsProps {
  durationMs: number;
  playing: boolean;
  atEnd: boolean;
  speed: Speed;
  moments: readonly Moment[];
  phases: readonly { id: string; name: string; start_ms: number; end_ms: number }[];
  follow: { name: string; dead: boolean } | null;
  onTogglePlay: () => void;
  onStep: (deltaMs: number) => void;
  onMoment: (direction: 1 | -1) => void;
  onSpeed: (speed: Speed) => void;
  onUnfollow: () => void;
  /** The playhead goes there (paused) and into the address: the slider let go, or moved without being held. */
  onScrub: (ms: number) => void;
}

/** Memoized: a selection re-renders the replay around it and changes nothing here. */
export const ReplayControls = memo(function ReplayControls(props: ControlsProps) {
  const { durationMs, playing, atEnd, speed, moments, phases, follow } = props;
  const clockRef = useRef<HTMLSpanElement>(null);
  const sliderRef = useRef<HTMLInputElement>(null);
  const headRef = useRef<SVGRectElement>(null);
  useLayoutEffect(() => {
    const update = () => {
      const ms = Math.min(durationMs, Math.max(0, currentPlayhead() ?? 0));
      if (clockRef.current) clockRef.current.textContent = formatClockTenths(ms);
      const slider = sliderRef.current;
      if (slider && document.activeElement !== slider) slider.value = String(Math.round(ms));
      if (slider) slider.setAttribute("aria-valuetext", formatClock(ms));
      if (headRef.current) headRef.current.setAttribute("x", String(durationMs > 0 ? (ms / durationMs) * 1000 : 0));
    };
    update();
    return subscribePlayhead(update);
  }, [durationMs]);

  // The slider's gesture: whether it is held, and whether it has moved the playhead without writing the address.
  const held = useRef(false);
  const unwritten = useRef(false);
  const input = (ms: number) => {
    // A move nothing is held for (an assistive technology's) is written at once, as is the first one during
    // playback, which pauses it.
    if (!held.current || playing) {
      unwritten.current = false;
      props.onScrub(ms);
      return;
    }
    unwritten.current = true;
    setLivePlayhead(ms);
  };
  const release = () => {
    held.current = false;
    if (!unwritten.current) return;
    unwritten.current = false;
    props.onScrub(currentPlayhead() ?? 0);
  };

  const playLabel = playing ? "Pause" : atEnd ? "Play from the start" : "Play";
  return (
    <div className="flex flex-col gap-2.5 border-t border-line px-3.5 pt-2.5 pb-3">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={ICON_BUTTON} aria-label="Previous moment" title="Previous moment" onClick={() => props.onMoment(-1)}>
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden fill="currentColor">
            <path d="M3 2h1.6v10H3zM12 2 5 7l7 5z" />
          </svg>
        </button>
        <button type="button" className={ICON_BUTTON} aria-label="Back 5 seconds" title="Back 5 seconds (←)" onClick={() => props.onStep(-5000)}>
          <span className="font-mono text-[11px]" aria-hidden>
            −5
          </span>
        </button>
        <button
          type="button"
          aria-label={playLabel}
          title={`${playLabel} (Space)`}
          data-testid="replay-play"
          onClick={props.onTogglePlay}
          className="inline-flex size-10 items-center justify-center rounded-full border border-acc bg-acc text-s1 hover:bg-acc/90"
        >
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden fill="currentColor">
            {playing ? <path d="M3 2h3v10H3zM8 2h3v10H8z" /> : <path d="M3 1.5v11l9.5-5.5z" />}
          </svg>
        </button>
        <button type="button" className={ICON_BUTTON} aria-label="Forward 5 seconds" title="Forward 5 seconds (→)" onClick={() => props.onStep(5000)}>
          <span className="font-mono text-[11px]" aria-hidden>
            +5
          </span>
        </button>
        <button type="button" className={ICON_BUTTON} aria-label="Next moment" title="Next moment" onClick={() => props.onMoment(1)}>
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden fill="currentColor">
            <path d="M9.4 2H11v10H9.4zM2 2l7 5-7 5z" />
          </svg>
        </button>
        <span className="ml-1.5 font-mono text-[15px]" data-testid="replay-clock" ref={clockRef}>
          0:00.0
        </span>
        <span className="font-mono text-[13px] text-mut">/ {formatClock(durationMs)}</span>
        <span className="sr-only" role="status">
          {playing ? "Playing" : atEnd ? "At the end of the pull" : "Paused"}
        </span>
        {atEnd && !playing && <span className="text-xs text-mut">End of the pull</span>}
        <div role="group" aria-label="Speed" className="ml-2 flex gap-0.5 rounded-sm border border-line bg-s2 p-0.5">
          {SPEEDS.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={speed === s}
              onClick={() => props.onSpeed(s)}
              className={cn(
                "rounded-sm px-2 py-1.5 font-mono text-xs text-mut",
                speed === s ? "bg-s3 text-ink" : "hover:text-ink",
              )}
            >
              <span className="sr-only">Speed </span>
              {SPEED_LABEL[s]}
            </button>
          ))}
        </div>
        {follow && (
          <button
            type="button"
            onClick={props.onUnfollow}
            data-testid="replay-follow-chip"
            className="ml-auto inline-flex items-center gap-2 rounded-full border border-acc/50 bg-acct px-3 py-1.5 text-[13px] text-acc"
          >
            Following {follow.name}
            {follow.dead ? " (dead)" : ""}
            <span aria-hidden>×</span>
            <span className="sr-only">, stop following</span>
          </button>
        )}
      </div>
      <div className="relative h-[30px] rounded-sm has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-info">
        <svg viewBox="0 0 1000 30" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
          {phases.map((p, i) => (
            <rect
              key={`${p.id}-${p.start_ms}`}
              x={durationMs > 0 ? (p.start_ms / durationMs) * 1000 : 0}
              y={10}
              width={durationMs > 0 ? (Math.max(0, p.end_ms - p.start_ms) / durationMs) * 1000 : 0}
              height={10}
              className={i % 2 ? "fill-s3" : "fill-s2"}
            />
          ))}
          {moments.map((m) => (
            <rect
              key={m.id}
              x={durationMs > 0 ? (m.tMs / durationMs) * 1000 : 0}
              y={4}
              width={2}
              height={22}
              className={TICK_FILL[m.kind]}
            />
          ))}
          <rect ref={headRef} x={0} y={0} width={3} height={30} className="fill-acc" />
        </svg>
        <input
          ref={sliderRef}
          type="range"
          min={0}
          max={durationMs}
          step={100}
          defaultValue={0}
          aria-label="Playhead"
          data-testid="replay-slider"
          onChange={(e) => input(Number(e.currentTarget.value))}
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            held.current = true;
            // The release comes here even from outside the slider.
            e.currentTarget.setPointerCapture?.(e.pointerId);
          }}
          onPointerUp={release}
          onPointerCancel={release}
          onLostPointerCapture={release}
          onKeyDown={(e) => {
            // With Alt or Meta the key is the browser's (Back), not the slider's.
            if (SLIDER_KEYS.has(e.key) && !e.altKey && !e.metaKey) held.current = true;
          }}
          onKeyUp={(e) => {
            if (SLIDER_KEYS.has(e.key)) release();
          }}
          onBlur={release}
          className="absolute inset-0 m-0 size-full cursor-pointer touch-pan-y opacity-0"
        />
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-mut">
        {phases.map((p) => (
          <span key={`${p.id}-${p.start_ms}`}>{p.name}</span>
        ))}
        <span className="ml-auto">
          Ticks: <span className="text-bad">failure</span> · <span className="text-ink">death</span> ·{" "}
          <span className="text-info">finding</span> · <span className="text-warn">enemy cast</span>
        </span>
      </div>
    </div>
  );
});
