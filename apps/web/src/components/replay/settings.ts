// apps/web/src/components/replay/settings.ts
//
// The replay's layer toggles, remembered per browser in localStorage under one versioned key, like the timeline's
// channels (timeline/channels.ts). Two groups: Recorded (trails, all names, boss and adds, hit marks, enemy casts) and
// Judged (failures with distance, findings). Never the playhead, the speed, the followed player or the layout: `?t`
// and `?follow` are the URL's, and the speed belongs to one visit.

"use client";

import { useCallback, useSyncExternalStore } from "react";

export const REPLAY_STORAGE_KEY = "khadbot.replay.v1";

export type LayerId = "trails" | "names" | "npcs" | "hits" | "casts" | "judged" | "findings";

export interface LayerDef {
  id: LayerId;
  label: string;
  note: string;
}

export const LAYER_GROUPS: ReadonlyArray<{ label: string; layers: readonly LayerDef[] }> = [
  {
    label: "Recorded",
    layers: [
      { id: "trails", label: "Trails", note: "The followed player's last 5 s" },
      { id: "names", label: "All names", note: "Otherwise only the followed and the dead" },
      { id: "npcs", label: "Boss and adds", note: "Held at their latest sample, fading as it ages" },
      { id: "hits", label: "Hit marks", note: "Where each mechanic hit landed" },
      { id: "casts", label: "Enemy casts", note: "A ring at the caster" },
    ],
  },
  {
    label: "Judged",
    layers: [
      { id: "judged", label: "Failures with distance", note: "Failed hits in red, with the yards the rule measured" },
      { id: "findings", label: "Findings", note: "Reviewed claims, stepped through as moments" },
    ],
  },
];

export type Layers = Record<LayerId, boolean>;

export const DEFAULT_LAYERS: Layers = {
  trails: true,
  names: false,
  npcs: true,
  hits: true,
  casts: true,
  judged: true,
  findings: true,
};

/** Saved layers over the defaults; anything malformed reads as the default. */
export function parseLayers(raw: string | null): Layers {
  if (!raw) return DEFAULT_LAYERS;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return DEFAULT_LAYERS;
    const saved = (value as { layers?: unknown }).layers;
    if (!saved || typeof saved !== "object") return DEFAULT_LAYERS;
    const out = { ...DEFAULT_LAYERS };
    for (const id of Object.keys(DEFAULT_LAYERS) as LayerId[]) {
      const v = (saved as Record<string, unknown>)[id];
      if (typeof v === "boolean") out[id] = v;
    }
    return out;
  } catch {
    return DEFAULT_LAYERS;
  }
}

export function serializeLayers(layers: Layers): string {
  return JSON.stringify({ layers });
}

// ---------------------------------------------------------------------------
// The browser store
// ---------------------------------------------------------------------------

const listeners = new Set<() => void>();
let memoryRaw: string | null = null;
let storageRefused = false;
let cachedRaw: string | null | undefined;
let cachedLayers: Layers = DEFAULT_LAYERS;

function readRaw(): string | null {
  if (!storageRefused) {
    try {
      return window.localStorage.getItem(REPLAY_STORAGE_KEY);
    } catch {
      storageRefused = true;
    }
  }
  return memoryRaw;
}

function readLayers(): Layers {
  const raw = readRaw();
  if (raw !== cachedRaw) {
    cachedRaw = raw;
    cachedLayers = parseLayers(raw);
  }
  return cachedLayers;
}

function writeLayers(layers: Layers) {
  const raw = serializeLayers(layers);
  memoryRaw = raw;
  if (!storageRefused) {
    try {
      window.localStorage.setItem(REPLAY_STORAGE_KEY, raw);
    } catch {
      storageRefused = true;
    }
  }
  listeners.forEach((listener) => listener());
}

function onStorage(event: StorageEvent) {
  if (event.key === REPLAY_STORAGE_KEY || event.key === null) listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", onStorage);
  };
}

const serverLayers = () => DEFAULT_LAYERS;

/** Forget the in-memory fallback and cache (tests only). */
export function resetReplayStoreForTests() {
  memoryRaw = null;
  storageRefused = false;
  cachedRaw = undefined;
  cachedLayers = DEFAULT_LAYERS;
}

/** The reader's layers and a toggle, saved in this browser; the defaults on the server and during hydration. */
export function useReplayLayers(): { layers: Layers; toggle: (id: LayerId) => void } {
  const layers = useSyncExternalStore(subscribe, readLayers, serverLayers);
  const toggle = useCallback((id: LayerId) => {
    const current = readLayers();
    writeLayers({ ...current, [id]: !current[id] });
  }, []);
  return { layers, toggle };
}
