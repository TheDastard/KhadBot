// apps/web/src/components/replay/clock.ts
//
// What a floor (stage.tsx) draws its moment from. The Replay tab's floor follows the page's playhead (`PAGE_CLOCK`,
// lib/playhead.ts); a floor of its own, like the pop-up window's (mini-replay.tsx), follows a loop
// (`createLoopClock`): a few seconds of the pull played over and over at normal speed, which never moves the page's
// playhead. A loop runs only while something listens to it, and one plays at a time: starting one pauses the last.

"use client";

import { useSyncExternalStore } from "react";

import { currentPlayhead, subscribePlayhead } from "@/lib/playhead";

export interface Clock {
  /** The moment to draw, fight ms; null before there is one. */
  now: () => number | null;
  /** Called on every change; returns the stop. */
  subscribe: (listener: () => void) => () => void;
}

/** The page's one playhead. */
export const PAGE_CLOCK: Clock = { now: currentPlayhead, subscribe: subscribePlayhead };

export interface LoopClock extends Clock {
  now: () => number;
  readonly startMs: number;
  readonly endMs: number;
  playing: () => boolean;
  play: () => void;
  pause: () => void;
  /** Go to a moment inside the loop, playing on from there if it plays. */
  seek: (ms: number) => void;
}

/** The loop that plays now, whatever drew it. */
let running: LoopClock | null = null;

/** A paused loop over [`startMs`, `endMs`], standing at `atMs` (the start unless given). */
export function createLoopClock(startMs: number, endMs: number, atMs: number = startMs): LoopClock {
  const span = Math.max(1, endMs - startMs);
  const inside = (ms: number) => Math.min(startMs + span, Math.max(startMs, ms));
  const listeners = new Set<() => void>();
  let ms = inside(atMs);
  let raf: number | null = null;
  let last = 0;
  const notify = () => listeners.forEach((l) => l());

  const tick = (now: number) => {
    ms = startMs + ((ms - startMs + Math.max(0, now - last)) % span);
    last = now;
    raf = requestAnimationFrame(tick);
    notify();
  };
  const clock: LoopClock = {
    startMs,
    endMs: startMs + span,
    now: () => ms,
    playing: () => raf !== null,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) clock.pause();
      };
    },
    play: () => {
      if (raf !== null) return;
      running?.pause();
      running = clock;
      last = performance.now();
      raf = requestAnimationFrame(tick);
      notify();
    },
    pause: () => {
      if (raf === null) return;
      cancelAnimationFrame(raf);
      raf = null;
      if (running === clock) running = null;
      notify();
    },
    seek: (to) => {
      ms = inside(to);
      last = performance.now();
      notify();
    },
  };
  return clock;
}

/** A clock's moment rounded down to `stepMs`; re-renders only when that changes. */
export function useClockMs(clock: Clock, stepMs: number): number {
  return useSyncExternalStore(
    clock.subscribe,
    () => Math.floor((clock.now() ?? 0) / stepMs) * stepMs,
    () => 0,
  );
}

/** Whether a loop plays. */
export function useClockPlaying(clock: LoopClock): boolean {
  return useSyncExternalStore(clock.subscribe, clock.playing, () => false);
}
