// apps/web/src/components/replay/lens-setting.ts
//
// The replay's lens (lenses.ts), remembered per browser in localStorage under its own versioned key, beside the layer
// toggles (settings.ts) and like them never in the URL: a shared link opens on the sender's time, selection and
// followed player, seen through the reader's own lens. An unknown or unreadable value reads as Everyone.

"use client";

import { useCallback } from "react";

import { storedSetting } from "@/lib/stored-setting";

import { DEFAULT_LENS, isLensId, type LensId } from "./lenses";

export const LENS_STORAGE_KEY = "khadbot.replay.lens.v1";

/** A saved lens; the default for anything else. */
export function parseLens(raw: string | null): LensId {
  return isLensId(raw) ? raw : DEFAULT_LENS;
}

const store = storedSetting<LensId>(LENS_STORAGE_KEY, parseLens, (lens) => lens);

/** Forget the in-memory fallback (tests only). */
export const resetLensStoreForTests = store.reset;

/** The reader's lens and a setter, saved in this browser; Everyone on the server and during hydration. */
export function useReplayLens(): { lens: LensId; setLens: (lens: LensId) => void } {
  const lens = store.useValue();
  const setLens = useCallback((next: LensId) => store.write(next), []);
  return { lens, setLens };
}
