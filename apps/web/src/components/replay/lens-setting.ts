// apps/web/src/components/replay/lens-setting.ts
//
// The replay's lens (lenses.ts), remembered per browser in localStorage under its own versioned key, beside the layer
// toggles (settings.ts) and like them never in the URL: a shared link opens on the sender's time, selection and
// followed player, seen through the reader's own lens. An unknown or unreadable value reads as Everyone.

"use client";

import { useCallback, useSyncExternalStore } from "react";

import { DEFAULT_LENS, isLensId, type LensId } from "./lenses";

export const LENS_STORAGE_KEY = "khadbot.replay.lens.v1";

/** A saved lens; the default for anything else. */
export function parseLens(raw: string | null): LensId {
  return isLensId(raw) ? raw : DEFAULT_LENS;
}

const listeners = new Set<() => void>();
let memory: string | null = null;
let refused = false;

function readRaw(): string | null {
  if (!refused) {
    try {
      return window.localStorage.getItem(LENS_STORAGE_KEY);
    } catch {
      refused = true;
    }
  }
  return memory;
}

function onStorage(event: StorageEvent) {
  if (event.key === LENS_STORAGE_KEY || event.key === null) listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", onStorage);
  };
}

function writeLens(lens: LensId) {
  memory = lens;
  if (!refused) {
    try {
      window.localStorage.setItem(LENS_STORAGE_KEY, lens);
    } catch {
      refused = true;
    }
  }
  listeners.forEach((l) => l());
}

/** Forget the in-memory fallback (tests only). */
export function resetLensStoreForTests() {
  memory = null;
  refused = false;
}

/** The reader's lens and a setter, saved in this browser; Everyone on the server and during hydration. */
export function useReplayLens(): { lens: LensId; setLens: (lens: LensId) => void } {
  const lens = useSyncExternalStore(subscribe, () => parseLens(readRaw()), () => DEFAULT_LENS);
  const setLens = useCallback((next: LensId) => writeLens(next), []);
  return { lens, setLens };
}
