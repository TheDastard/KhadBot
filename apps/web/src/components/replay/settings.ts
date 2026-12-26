// apps/web/src/components/replay/settings.ts
//
// The replay's layer toggles, remembered per browser in localStorage under one versioned key, like the timeline's
// channels (timeline/channels.ts). Those drawn from the pull's scene (layers/) are listed once their layer draws
// something; a saved choice without them reads as their defaults. Never the playhead, the speed, the followed player or the layout: `?t`
// and `?follow` are the URL's, and the speed belongs to one visit.

"use client";

import { useCallback, useSyncExternalStore } from "react";

import { isBuilt } from "./layers/index";

export const REPLAY_STORAGE_KEY = "khadbot.replay.v1";

export type LayerId =
  | "trails" | "names" | "npcs" | "hits" | "casts" | "judged" | "findings"
  | "frontals" | "bursts" | "shields" | "kicks" | "tanks"
  | "marked" | "dispels" | "control" | "lethal" | "soaks" | "merges" | "drops"
  | "placed" | "grips" | "followed" | "feed"; // fmt: skip

export interface LayerDef {
  id: LayerId;
  label: string;
  note: string;
}

export interface LayerGroup {
  label: string;
  layers: readonly LayerDef[];
}

/** The switches of the layers that need nothing but the positions and the timeline. */
const ALWAYS: ReadonlySet<LayerId> = new Set(["trails", "names", "npcs", "hits", "casts", "judged", "findings"]);

/** The switches to show: `built` tells whether a scene layer draws anything yet. */
export function layerGroups(built: (id: LayerId) => boolean): LayerGroup[] {
  return ALL_GROUPS.map((g) => ({
    label: g.label,
    layers: g.layers
      .filter((l) => ALWAYS.has(l.id) || built(l.id))
      .map((l) => (l.id === "casts" && built("casts") ? { ...l, note: "A bar under each caster, its target and who it hit" } : l)),
  })).filter((g) => g.layers.length > 0);
}

const ALL_GROUPS: readonly LayerGroup[] = [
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
    label: "Enemies",
    layers: [
      { id: "frontals", label: "Frontals", note: "Where each one aims; dashed while it follows its target" },
      { id: "bursts", label: "Raid damage", note: "A pulse where each burst came from" },
      { id: "shields", label: "Shields and enrages", note: "A ring for as long as one holds" },
      { id: "kicks", label: "Kicks", note: "Which casts were interrupted, and by whom" },
      { id: "tanks", label: "Tanks", note: "Who holds each boss, and their stacks" },
    ],
  },
  {
    label: "Players",
    layers: [
      { id: "marked", label: "Marked players", note: "What a debuff leads to, and when" },
      { id: "dispels", label: "Dispels", note: "Who removed what" },
      { id: "control", label: "Crowd control", note: "Players and enemies who couldn't act" },
      { id: "lethal", label: "Lethal stacks", note: "Stacks close to the count that kills or bursts" },
      { id: "soaks", label: "Soaks", note: "Who took each, and what was missed" },
      { id: "merges", label: "Merges", note: "Each player's count, and what two made" },
      { id: "drops", label: "Dropped debuffs", note: "Where one that leaves something behind ended" },
    ],
  },
  {
    label: "Utility",
    layers: [
      { id: "placed", label: "Placed spells", note: "Totems and zones, where their place is known" },
      { id: "grips", label: "Grips", note: "From where to where a unit was pulled" },
      { id: "followed", label: "Followed player's casts", note: "Their casts and targets" },
      { id: "feed", label: "Utility feed", note: "A line for each utility cast, placed or not" },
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

export const LAYER_GROUPS: readonly LayerGroup[] = layerGroups(isBuilt);

export type Layers = Record<LayerId, boolean>;

export const DEFAULT_LAYERS: Layers = {
  trails: true,
  names: false,
  npcs: true,
  hits: true,
  casts: true,
  judged: true,
  findings: true,
  frontals: true,
  bursts: true,
  shields: false,
  kicks: true,
  tanks: false,
  marked: true,
  dispels: true,
  control: true,
  lethal: true,
  soaks: false,
  merges: true,
  drops: false,
  placed: true,
  grips: true,
  followed: true,
  feed: false,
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
