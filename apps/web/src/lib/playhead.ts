// apps/web/src/lib/playhead.ts
//
// The pull page's one playhead, which the replay and the timeline share. Its home is `?t` (lib/focus.ts: one moment,
// or a window's start), so a reload or a copied link opens at it. While the replay plays, the URL isn't written on
// every frame: the moving playhead is held here (`setLivePlayhead`) and written to the URL when playback stops
// (`commitPlayhead`). A live value belongs to the pull and the `t` it was set under, so any later change of either (a
// scrub, a brushed window, Back, another pull) wins over it without anyone clearing it.
//
// `commitPlayhead` keeps a zoomed window (`?t=start-end`) when the playhead stops inside it, so pausing while the
// zoomed events are open doesn't close them; the playhead then stays live until `t` changes.
//
// Readers: `currentPlayhead()` and `subscribePlayhead()` for code that draws without React (the timeline's line, the
// replay's canvas), `usePlayhead(stepMs)` for components, which re-render only when the playhead crosses a step.

"use client";

import { useSyncExternalStore } from "react";

import { currentSearch, parsePlayhead, parseWindow, replaceFocus, subscribeFocus } from "./focus";

let live: { ms: number; t: string | null; pull: string | null } | null = null;
const listeners = new Set<() => void>();

function urlT(): string | null {
  return new URLSearchParams(currentSearch()).get("t");
}

/** The pull the page shows ("/r/<code>/p/<fight>"), the same on each of its tabs. */
function urlPull(): string | null {
  return /^\/r\/[^/]+\/p\/[^/]+/.exec(window.location.pathname)?.[0] ?? null;
}

function notify() {
  listeners.forEach((listener) => listener());
}

/** The playhead now, fight ms: the live one while it belongs to the URL's `t`, else the URL's; null without either. */
export function currentPlayhead(): number | null {
  const t = urlT();
  if (live && live.t === t && live.pull === urlPull()) return live.ms;
  return parsePlayhead(t);
}

/** Move the playhead without writing the URL (every frame of playback). */
export function setLivePlayhead(ms: number): void {
  const t = urlT();
  const pull = urlPull();
  if (live && live.t === t && live.pull === pull && live.ms === ms) return;
  live = { ms, t, pull };
  notify();
}

/**
 * Put the playhead at `ms` in the URL (`?t=ms`), replacing a window, unless the URL holds a window that `ms` is
 * inside: then the window stays and the playhead stays live.
 */
export function commitPlayhead(ms: number): void {
  const rounded = Math.max(0, Math.round(ms));
  const t = urlT();
  const window = parseWindow(t);
  if (window && rounded >= window.startMs && rounded <= window.endMs) {
    setLivePlayhead(rounded);
    return;
  }
  live = null;
  replaceFocus({ playhead: rounded });
  notify();
}

/**
 * Forget a live playhead the URL's one moment has replaced: the replay left the page while playing, so the page it
 * left for shows its own `t`. Inside a zoomed window the live playhead is the only record of the time, and stays.
 */
export function dropLivePlayhead(): void {
  if (!live || parseWindow(urlT())) return;
  live = null;
  notify();
}

/** Listen for any change of the playhead (live or in the URL). */
export function subscribePlayhead(listener: () => void): () => void {
  listeners.add(listener);
  const off = subscribeFocus(listener);
  return () => {
    listeners.delete(listener);
    off();
  };
}

/** The playhead, rounded down to `stepMs` (0 for every change), or null; re-renders only when that value changes. */
export function usePlayhead(stepMs = 0): number | null {
  return useSyncExternalStore(
    subscribePlayhead,
    () => {
      const ms = currentPlayhead();
      return ms === null || stepMs <= 0 ? ms : Math.floor(ms / stepMs) * stepMs;
    },
    () => null,
  );
}

/**
 * A value read off the playhead; re-renders only when that value changes. `select` may close over props: a render
 * always reads it afresh. It gets null without a playhead, and on the server.
 */
export function usePlayheadSlice<T extends string | number | boolean | null>(select: (ms: number | null) => T): T {
  return useSyncExternalStore(
    subscribePlayhead,
    () => select(currentPlayhead()),
    () => select(null),
  );
}

/** Forget the live playhead (tests only). */
export function resetPlayheadForTests(): void {
  live = null;
}
