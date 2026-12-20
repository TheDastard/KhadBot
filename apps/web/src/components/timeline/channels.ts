// apps/web/src/components/timeline/channels.ts
//
// The pull timeline's channels: the rows a reader turns on, orders and folds. Holds the channel list, the presets
// (Mechanics, the default, then Survival, Damage and Everything, plus Custom for any other mix), pure functions that
// change the settings, and useChannelSettings(), which remembers them per browser in localStorage under one
// versioned key, like the theme (lib/theme.ts). Saved: the preset, the enabled channels, their order, the mechanics
// fold, the damage-sources fold and the label column's width. Never zoom, scroll or the selection; a shared link
// carries only `?ref` and `?t`.

"use client";

import { useCallback, useMemo, useSyncExternalStore } from "react";

// ---------------------------------------------------------------------------------------------------------------------
// Channels
// ---------------------------------------------------------------------------------------------------------------------

/** What a channel draws, so the chart can pick a component per kind. */
export type ChannelKind =
  | "mechanics"
  | "deaths"
  | "series"
  | "dispels"
  | "windows"
  | "casts"
  | "burns"
  | "strip"
  | "pending";

export type ChannelDef = {
  id: string;
  name: string;
  kind: ChannelKind;
  /** The menu's one-line note when the chart passes none for this pull. */
  note: string;
  /** Listed but can't be turned on yet; the note says why. */
  locked?: boolean;
};

/** Every channel, in the default order, top to bottom. */
export const CHANNELS = [
  { id: "mechanics", name: "Mechanics", kind: "mechanics", note: "Failures and dispel waits" },
  { id: "deaths", name: "Deaths", kind: "deaths", note: "Who died, and when" },
  { id: "taken-vs-healing", name: "Damage taken vs healing", kind: "series", note: "Per second, 5 s average" },
  { id: "dispels", name: "Dispels", kind: "dispels", note: "Each dispel and how long it waited" },
  { id: "damage-windows", name: "Damage windows", kind: "windows", note: "Raid damage and its cover" },
  { id: "raid-defensives", name: "Raid defensives", kind: "casts", note: "Raid cooldown casts" },
  { id: "externals", name: "Externals", kind: "casts", note: "Cooldowns cast on others" },
  { id: "burn-windows", name: "Burn windows", kind: "burns", note: "Windows to spend offensives in" },
  { id: "raid-buffs", name: "Raid buffs & Power Infusion", kind: "casts", note: "Bloodlust, raid buffs, Power Infusion" },
  { id: "offensives", name: "Offensives", kind: "strip", note: "Offensive cooldowns, 5 s slices" },
  { id: "utility", name: "Utility", kind: "casts", note: "Movement, stuns, mana" },
  { id: "damage-done", name: "Damage done", kind: "pending", note: "Needs a new WCL fetch", locked: true },
] as const satisfies readonly ChannelDef[];

export type ChannelId = (typeof CHANNELS)[number]["id"];

export const CHANNEL_BY_ID: Record<ChannelId, ChannelDef> = Object.fromEntries(CHANNELS.map((c) => [c.id, c])) as Record<
  ChannelId,
  ChannelDef
>;

export const DEFAULT_ORDER: readonly ChannelId[] = CHANNELS.map((c) => c.id);

/** Channels the reader can turn on (the "m" in the menu's "n of m"). */
export const SELECTABLE_CHANNELS: readonly ChannelId[] = DEFAULT_ORDER.filter((id) => !CHANNEL_BY_ID[id].locked);

export function isChannelId(value: unknown): value is ChannelId {
  return typeof value === "string" && Object.hasOwn(CHANNEL_BY_ID, value);
}

export function isLocked(id: ChannelId): boolean {
  return CHANNEL_BY_ID[id].locked === true;
}

// ---------------------------------------------------------------------------------------------------------------------
// Presets
// ---------------------------------------------------------------------------------------------------------------------

export type NamedPresetId = "mechanics" | "survival" | "damage" | "everything";
export type PresetId = NamedPresetId | "custom";

export type PresetDef = {
  id: NamedPresetId;
  name: string;
  /** What the preset is for, for the button's title. */
  description: string;
  /** Enabled channels, top to bottom; the rest follow, off, in the default order. */
  enabled: readonly ChannelId[];
  /** Whether the Mechanics channel opens to one row per mechanic. */
  mechanicsOpen: boolean;
};

/** The named presets, in the button order. */
export const PRESETS: readonly PresetDef[] = [
  {
    id: "mechanics",
    name: "Mechanics",
    description: "Which mechanics went wrong, and who: mechanics open and first, deaths, damage taken vs healing, dispels",
    enabled: ["mechanics", "deaths", "taken-vs-healing", "dispels"],
    mechanicsOpen: true,
  },
  {
    id: "survival",
    name: "Survival",
    description:
      "Damage windows, raid defensives, externals, deaths, damage taken vs healing, dispels, mechanics folded",
    enabled: ["damage-windows", "raid-defensives", "externals", "deaths", "taken-vs-healing", "dispels", "mechanics"],
    mechanicsOpen: false,
  },
  {
    id: "damage",
    name: "Damage",
    description: "Burn windows, raid buffs & Power Infusion, offensives, deaths",
    enabled: ["burn-windows", "raid-buffs", "offensives", "deaths"],
    mechanicsOpen: false,
  },
  {
    id: "everything",
    name: "Everything",
    description: "Every channel in the default order, utility included",
    enabled: SELECTABLE_CHANNELS,
    mechanicsOpen: false,
  },
];

export const PRESET_BY_ID: Record<NamedPresetId, PresetDef> = Object.fromEntries(PRESETS.map((p) => [p.id, p])) as Record<
  NamedPresetId,
  PresetDef
>;

export const DEFAULT_PRESET: NamedPresetId = "mechanics";

/** Every preset button, named presets first, then Custom. */
export const PRESET_CHOICES: readonly { id: PresetId; name: string; description: string }[] = [
  ...PRESETS.map(({ id, name, description }) => ({ id, name, description })),
  { id: "custom", name: "Custom", description: "Your own mix: turn channels on or off and move them in Channels" },
];

export function isPresetId(value: unknown): value is PresetId {
  return value === "custom" || (typeof value === "string" && Object.hasOwn(PRESET_BY_ID, value));
}

// ---------------------------------------------------------------------------------------------------------------------
// Settings and the pure changes
// ---------------------------------------------------------------------------------------------------------------------

export type ChannelSettings = {
  preset: PresetId;
  /** Turned-on channels (any order; `order` decides the rows). Never a locked channel. */
  enabled: readonly ChannelId[];
  /** Every channel, top to bottom. */
  order: readonly ChannelId[];
  mechanicsOpen: boolean;
  damageSourcesOpen: boolean;
  /** The row labels' column, px (LABEL_COL_MIN to LABEL_COL_MAX). A layout choice: presets and Reset keep it. */
  labelWidth: number;
};

/** The label column's default and narrowest width, and its widest, px. */
export const LABEL_COL_MIN = 150;
export const LABEL_COL_MAX = 320;

/** A label column width made whole and kept within [LABEL_COL_MIN, LABEL_COL_MAX]; anything not a number gives the default. */
export function clampLabelWidth(width: unknown): number {
  if (typeof width !== "number" || !Number.isFinite(width)) return LABEL_COL_MIN;
  return Math.round(Math.min(LABEL_COL_MAX, Math.max(LABEL_COL_MIN, width)));
}

/** The given channels first, then every other channel in the default order. */
export function orderFor(first: readonly ChannelId[]): ChannelId[] {
  return [...first, ...DEFAULT_ORDER.filter((id) => !first.includes(id))];
}

/** A named preset's settings; the damage-sources fold is the reader's own and stays as given. */
export function presetSettings(id: NamedPresetId, damageSourcesOpen = false, labelWidth = LABEL_COL_MIN): ChannelSettings {
  const preset = PRESET_BY_ID[id];
  return {
    preset: id,
    enabled: [...preset.enabled],
    order: orderFor(preset.enabled),
    mechanicsOpen: preset.mechanicsOpen,
    damageSourcesOpen,
    labelWidth,
  };
}

export const DEFAULT_SETTINGS: ChannelSettings = presetSettings(DEFAULT_PRESET);

/** Pick a preset: a named one puts back its rows, order and mechanics fold; Custom keeps the current mix. */
export function pickPreset(settings: ChannelSettings, id: PresetId): ChannelSettings {
  if (id === "custom") return settings.preset === "custom" ? settings : { ...settings, preset: "custom" };
  return presetSettings(id, settings.damageSourcesOpen, settings.labelWidth);
}

/** Turn a channel on or off (a locked one stays off); switches to Custom. */
export function toggleChannel(settings: ChannelSettings, id: ChannelId): ChannelSettings {
  if (isLocked(id)) return settings;
  const enabled = settings.enabled.includes(id)
    ? settings.enabled.filter((other) => other !== id)
    : [...settings.enabled, id];
  return { ...settings, enabled, preset: "custom" };
}

/** Move a channel to an index in the order (clamped); switches to Custom unless nothing moved. */
export function moveChannelTo(settings: ChannelSettings, id: ChannelId, index: number): ChannelSettings {
  const from = settings.order.indexOf(id);
  if (from < 0) return settings;
  const to = Math.max(0, Math.min(settings.order.length - 1, Math.trunc(index)));
  if (to === from) return settings;
  const order = settings.order.filter((other) => other !== id);
  order.splice(to, 0, id);
  return { ...settings, order, preset: "custom" };
}

/** Move a channel up (-1) or down (+1) one place; at either end nothing changes. */
export function moveChannel(settings: ChannelSettings, id: ChannelId, delta: -1 | 1): ChannelSettings {
  const from = settings.order.indexOf(id);
  const to = from + delta;
  if (from < 0 || to < 0 || to >= settings.order.length) return settings;
  return moveChannelTo(settings, id, to);
}

/** Open or fold the Mechanics channel. A view fold, not a change of rows, so the preset stays. */
export function setMechanicsOpen(settings: ChannelSettings, open: boolean): ChannelSettings {
  return settings.mechanicsOpen === open ? settings : { ...settings, mechanicsOpen: open };
}

/** Show or fold the Mechanics channel's damage sources. The preset stays. */
export function setDamageSourcesOpen(settings: ChannelSettings, open: boolean): ChannelSettings {
  return settings.damageSourcesOpen === open ? settings : { ...settings, damageSourcesOpen: open };
}

/** Set the label column's width (clamped). A layout choice, so the preset stays. */
export function setLabelWidth(settings: ChannelSettings, width: number): ChannelSettings {
  const labelWidth = clampLabelWidth(width);
  return settings.labelWidth === labelWidth ? settings : { ...settings, labelWidth };
}

/** "Reset to Mechanics": the default preset with both folds as it sets them; the label column keeps its width. */
export function resetChannels(labelWidth = LABEL_COL_MIN): ChannelSettings {
  return labelWidth === DEFAULT_SETTINGS.labelWidth ? DEFAULT_SETTINGS : { ...DEFAULT_SETTINGS, labelWidth };
}

/** The rows the chart draws, top to bottom: the enabled channels in the reader's order. */
export function visibleChannels(settings: ChannelSettings): ChannelId[] {
  return settings.order.filter((id) => settings.enabled.includes(id));
}

// ---------------------------------------------------------------------------------------------------------------------
// Storage format
// ---------------------------------------------------------------------------------------------------------------------

export const CHANNELS_STORAGE_KEY = "khadbot-timeline-channels";
export const CHANNELS_STORAGE_VERSION = 1;

type Stored = {
  v: typeof CHANNELS_STORAGE_VERSION;
  preset: PresetId;
  enabled: ChannelId[];
  order: ChannelId[];
  mechanicsOpen: boolean;
  damageSourcesOpen: boolean;
  labelWidth: number;
};

export function serializeSettings(settings: ChannelSettings): string {
  const stored: Stored = {
    v: CHANNELS_STORAGE_VERSION,
    preset: settings.preset,
    enabled: [...settings.enabled],
    order: [...settings.order],
    mechanicsOpen: settings.mechanicsOpen,
    damageSourcesOpen: settings.damageSourcesOpen,
    labelWidth: settings.labelWidth,
  };
  return JSON.stringify(stored);
}

/** Known ids from a stored list, each once, in the stored order. */
function knownIds(value: unknown): ChannelId[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<ChannelId>();
  for (const item of value) if (isChannelId(item)) seen.add(item);
  return [...seen];
}

/** The stored order with every missing channel at its default place: after the channel before it by default. */
function completeOrder(stored: ChannelId[]): ChannelId[] {
  const order = [...stored];
  DEFAULT_ORDER.forEach((id, defaultIndex) => {
    if (order.includes(id)) return;
    const before = DEFAULT_ORDER.slice(0, defaultIndex).findLast((other) => order.includes(other));
    order.splice(before === undefined ? 0 : order.indexOf(before) + 1, 0, id);
  });
  return order;
}

/**
 * Read stored settings, tolerating anything: garbage, another version or no preset gives the default; unknown ids are
 * dropped; a named preset is rebuilt from its definition (so a channel added later joins it as the preset says); in
 * Custom a channel missing from the stored order joins at its default place, off.
 */
export function parseSettings(raw: string | null): ChannelSettings {
  if (raw === null) return DEFAULT_SETTINGS;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return DEFAULT_SETTINGS;
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) return DEFAULT_SETTINGS;
  const stored = data as Partial<Record<keyof Stored, unknown>>;
  if (stored.v !== CHANNELS_STORAGE_VERSION || !isPresetId(stored.preset)) return DEFAULT_SETTINGS;

  const damageSourcesOpen = stored.damageSourcesOpen === true;
  // Settings saved before the column could be resized have no width: the default.
  const labelWidth = clampLabelWidth(stored.labelWidth);
  if (stored.preset !== "custom") {
    const settings = presetSettings(stored.preset, damageSourcesOpen, labelWidth);
    return typeof stored.mechanicsOpen === "boolean" ? { ...settings, mechanicsOpen: stored.mechanicsOpen } : settings;
  }
  return {
    preset: "custom",
    enabled: knownIds(stored.enabled).filter((id) => !isLocked(id)),
    order: completeOrder(knownIds(stored.order)),
    mechanicsOpen: typeof stored.mechanicsOpen === "boolean" ? stored.mechanicsOpen : DEFAULT_SETTINGS.mechanicsOpen,
    damageSourcesOpen,
    labelWidth,
  };
}

// ---------------------------------------------------------------------------------------------------------------------
// The browser store and the hook
// ---------------------------------------------------------------------------------------------------------------------

const listeners = new Set<() => void>();
// Where the settings live when localStorage refuses (a private window): this page keeps them until it closes.
let memoryRaw: string | null = null;
let storageRefused = false;
// The last raw string read and its parsed settings, so an unchanged store returns the same object.
let cachedRaw: string | null | undefined;
let cachedSettings: ChannelSettings = DEFAULT_SETTINGS;

function readRaw(): string | null {
  if (!storageRefused) {
    try {
      return window.localStorage.getItem(CHANNELS_STORAGE_KEY);
    } catch {
      storageRefused = true;
    }
  }
  return memoryRaw;
}

function readSettings(): ChannelSettings {
  const raw = readRaw();
  if (raw !== cachedRaw) {
    cachedRaw = raw;
    cachedSettings = parseSettings(raw);
  }
  return cachedSettings;
}

function writeSettings(settings: ChannelSettings) {
  const raw = serializeSettings(settings);
  memoryRaw = raw;
  if (!storageRefused) {
    try {
      window.localStorage.setItem(CHANNELS_STORAGE_KEY, raw);
    } catch {
      storageRefused = true;
    }
  }
  listeners.forEach((listener) => listener());
}

function onStorage(event: StorageEvent) {
  if (event.key === CHANNELS_STORAGE_KEY || event.key === null) listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", onStorage);
  };
}

const serverSettings = () => DEFAULT_SETTINGS;

/** Forget the in-memory fallback and cache (tests only). */
export function resetChannelStoreForTests() {
  memoryRaw = null;
  storageRefused = false;
  cachedRaw = undefined;
  cachedSettings = DEFAULT_SETTINGS;
}

export type ChannelActions = {
  pickPreset: (id: PresetId) => void;
  toggle: (id: ChannelId) => void;
  move: (id: ChannelId, delta: -1 | 1) => void;
  moveTo: (id: ChannelId, index: number) => void;
  reset: () => void;
  setMechanicsOpen: (open: boolean) => void;
  setDamageSourcesOpen: (open: boolean) => void;
  setLabelWidth: (width: number) => void;
};

/**
 * The reader's channel settings and the changes to them, saved in this browser and shared by every component that
 * calls it (and other tabs). On the server and during hydration it gives the default, touching no browser API.
 */
export function useChannelSettings(): { settings: ChannelSettings; actions: ChannelActions } {
  const settings = useSyncExternalStore(subscribe, readSettings, serverSettings);
  const update = useCallback((change: (current: ChannelSettings) => ChannelSettings) => {
    const current = readSettings();
    const next = change(current);
    if (next !== current) writeSettings(next);
  }, []);
  const actions = useMemo<ChannelActions>(
    () => ({
      pickPreset: (id) => update((s) => pickPreset(s, id)),
      toggle: (id) => update((s) => toggleChannel(s, id)),
      move: (id, delta) => update((s) => moveChannel(s, id, delta)),
      moveTo: (id, index) => update((s) => moveChannelTo(s, id, index)),
      reset: () => update((s) => resetChannels(s.labelWidth)),
      setMechanicsOpen: (open) => update((s) => setMechanicsOpen(s, open)),
      setDamageSourcesOpen: (open) => update((s) => setDamageSourcesOpen(s, open)),
      setLabelWidth: (width) => update((s) => setLabelWidth(s, width)),
    }),
    [update],
  );
  return { settings, actions };
}
