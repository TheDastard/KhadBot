// apps/web/src/components/replay/layout-state.ts
//
// Which layout the pull page lays the replay and the timeline out in, and the timeline's following window in Beside.
// Both are the reader's preference, remembered per browser in localStorage under one versioned key (like the
// timeline's channels and the replay's layers), never in the URL: a shared link opens however its reader left their
// own page.
//
//   Stacked  the default: the replay at the main column's full width, the timeline under it;
//   Beside   the replay and the timeline in one row, the timeline following the playhead in a 30 s, 1 min or 2 min
//            window, the pull rail folded to its strip. Below `BESIDE_MIN_WIDTH` of window it falls back to Stacked
//            (the preference is kept; widening the window brings Beside back).
//
// The preference logic is pure and tested (layout-state.test.ts); the browser store and the hooks follow it.

"use client";

import { useCallback, useSyncExternalStore } from "react";

export const LAYOUT_STORAGE_KEY = "khadbot.pull-layout.v1";

export type ReplayLayoutId = "stacked" | "beside";
export const DEFAULT_LAYOUT: ReplayLayoutId = "stacked";

/** Below this window width (px) Beside falls back to Stacked. */
export const BESIDE_MIN_WIDTH = 1280;

/** The timeline's following window in Beside, ms. */
export const FOLLOW_WINDOWS = [30_000, 60_000, 120_000] as const;
export type FollowWindowMs = (typeof FOLLOW_WINDOWS)[number];
export const DEFAULT_FOLLOW_WINDOW: FollowWindowMs = 60_000;

export interface LayoutPreference {
  layout: ReplayLayoutId;
  windowMs: FollowWindowMs;
}

export const DEFAULT_PREFERENCE: LayoutPreference = { layout: DEFAULT_LAYOUT, windowMs: DEFAULT_FOLLOW_WINDOW };

// ---------------------------------------------------------------------------
// Pure logic
// ---------------------------------------------------------------------------

/** A saved preference over the defaults; anything malformed reads as the default. */
export function parsePreference(raw: string | null): LayoutPreference {
  if (!raw) return DEFAULT_PREFERENCE;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return DEFAULT_PREFERENCE;
    const { layout, windowMs } = value as { layout?: unknown; windowMs?: unknown };
    return {
      layout: layout === "stacked" || layout === "beside" ? layout : DEFAULT_LAYOUT,
      windowMs: (FOLLOW_WINDOWS as readonly unknown[]).includes(windowMs)
        ? (windowMs as FollowWindowMs)
        : DEFAULT_FOLLOW_WINDOW,
    };
  } catch {
    return DEFAULT_PREFERENCE;
  }
}

export function serializePreference(pref: LayoutPreference): string {
  return JSON.stringify({ layout: pref.layout, windowMs: pref.windowMs });
}

/** The layout drawn: the preference, except Beside below `BESIDE_MIN_WIDTH`, which falls back to Stacked. */
export function effectiveLayout(preferred: ReplayLayoutId, windowWidth: number): ReplayLayoutId {
  return preferred === "beside" && windowWidth < BESIDE_MIN_WIDTH ? "stacked" : preferred;
}

/**
 * The window the timeline shows around the playhead: `windowMs` wide, the playhead in the middle, held inside the
 * pull at either end. The whole pull when it is shorter than the window.
 */
export function followWindow(playheadMs: number, windowMs: number, durationMs: number): { startMs: number; endMs: number } {
  if (durationMs <= windowMs) return { startMs: 0, endMs: durationMs };
  const start = Math.min(durationMs - windowMs, Math.max(0, playheadMs - windowMs / 2));
  return { startMs: start, endMs: start + windowMs };
}

/** "30 s", "1 min", "2 min". */
export function windowLabel(ms: number): string {
  return ms < 60_000 ? `${ms / 1000} s` : `${ms / 60_000} min`;
}

// ---------------------------------------------------------------------------
// The browser store
// ---------------------------------------------------------------------------

const listeners = new Set<() => void>();
let memoryRaw: string | null = null;
let storageRefused = false;
let cachedRaw: string | null | undefined;
let cachedPref: LayoutPreference = DEFAULT_PREFERENCE;

function readRaw(): string | null {
  if (!storageRefused) {
    try {
      return window.localStorage.getItem(LAYOUT_STORAGE_KEY);
    } catch {
      storageRefused = true;
    }
  }
  return memoryRaw;
}

function readPreference(): LayoutPreference {
  const raw = readRaw();
  if (raw !== cachedRaw) {
    cachedRaw = raw;
    cachedPref = parsePreference(raw);
  }
  return cachedPref;
}

function writePreference(pref: LayoutPreference) {
  const raw = serializePreference(pref);
  memoryRaw = raw;
  if (!storageRefused) {
    try {
      window.localStorage.setItem(LAYOUT_STORAGE_KEY, raw);
    } catch {
      storageRefused = true;
    }
  }
  listeners.forEach((listener) => listener());
}

function onStorage(event: StorageEvent) {
  if (event.key === LAYOUT_STORAGE_KEY || event.key === null) listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", onStorage);
  };
}

const serverPreference = () => DEFAULT_PREFERENCE;

/** Forget the in-memory fallback and cache (tests only). */
export function resetLayoutStoreForTests() {
  memoryRaw = null;
  storageRefused = false;
  cachedRaw = undefined;
  cachedPref = DEFAULT_PREFERENCE;
}

/** The reader's layout preference and its setters; the defaults on the server and during hydration. */
export function useLayoutPreference(): {
  preference: LayoutPreference;
  setLayout: (layout: ReplayLayoutId) => void;
  setWindow: (windowMs: FollowWindowMs) => void;
} {
  const preference = useSyncExternalStore(subscribe, readPreference, serverPreference);
  const setLayout = useCallback((layout: ReplayLayoutId) => writePreference({ ...readPreference(), layout }), []);
  const setWindow = useCallback((windowMs: FollowWindowMs) => writePreference({ ...readPreference(), windowMs }), []);
  return { preference, setLayout, setWindow };
}

// ---- The window's width -----------------------------------------------------

const QUERY = `(min-width: ${BESIDE_MIN_WIDTH}px)`;

function subscribeWide(listener: () => void): () => void {
  if (typeof window.matchMedia !== "function") return () => {};
  const mq = window.matchMedia(QUERY);
  mq.addEventListener("change", listener);
  return () => mq.removeEventListener("change", listener);
}

function readWide(): boolean {
  return typeof window.matchMedia === "function" ? window.matchMedia(QUERY).matches : true;
}

/** Whether the window is at least `BESIDE_MIN_WIDTH` wide; false on the server (Stacked first, then Beside). */
export function useWideEnoughForBeside(): boolean {
  return useSyncExternalStore(subscribeWide, readWide, () => false);
}

/** The layout to draw now: the preference, with the narrow-window fallback. */
export function useEffectiveLayout(): ReplayLayoutId {
  const { preference } = useLayoutPreference();
  const wide = useWideEnoughForBeside();
  return effectiveLayout(preference.layout, wide ? BESIDE_MIN_WIDTH : 0);
}
