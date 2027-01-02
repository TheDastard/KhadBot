// apps/web/src/components/timeline/marker-links.ts
//
// Which markers a view draws (the order the arrow keys and the "Markers as a list" disclosure follow, across rows),
// which markers a selection links to, and the keys that step between them. Pure functions; nothing here draws.

import type { ChannelId } from "./channels";
import {
  channelOf,
  compareMarkers,
  orderMarkers,
  rankOf,
  type CooldownMark,
  type DeathMark,
  type DispelMark,
  type Marker,
  type MarkerChannel,
  type MechanicMark,
  type TimelineModel,
  type WindowMark,
} from "./markers";

// ---------------------------------------------------------------------------
// What a view draws
// ---------------------------------------------------------------------------

export interface TimelineView {
  /** The channels drawn, top to bottom (`visibleChannels` in channels.ts). */
  channels: readonly ChannelId[];
  /** Offensive casts one row per caster (true) or as the density strip (false). */
  offensiveByCaster: boolean;
  /** The players whose personal rows are shown. */
  personalPlayers: readonly string[];
}

/** Whether a view draws a marker: its channel is on, and a cast is in a drawn row. */
function drawnIn(m: Marker, on: ReadonlySet<MarkerChannel>, view: TimelineView, shown: ReadonlySet<string>): boolean {
  const channel = channelOf(m);
  if (channel === "personals") return m.lane === "cooldown" && shown.has(m.caster);
  if (!on.has(channel)) return false;
  if (m.lane === "dispel" || m.lane === "death") return m.row >= 0;
  // The Mechanics channel draws a marker for each failing cluster and each failure outside clusters; its other
  // clusters are muted activity, not markers.
  if (m.lane === "mechanic") return m.failures > 0;
  if (m.lane !== "cooldown") return true;
  if (m.group === "offensive") return view.offensiveByCaster;
  return m.row >= 0;
}

/** The markers a view draws, in the order the arrow keys follow: time, then the rows' order top to bottom, then id. */
export function visibleMarkers(model: TimelineModel, view: TimelineView): Marker[] {
  const on = new Set<MarkerChannel>(view.channels);
  const shown = new Set(view.personalPlayers);
  const rank = rankOf(view.channels);
  return model.ordered.filter((m) => drawnIn(m, on, view, shown)).sort((a, b) => compareMarkers(a, b, rank));
}

/** The casts and dispels a view does not draw, in time order, for the marker list. */
export function hiddenMarkers(model: TimelineModel, visible: readonly Marker[]): Array<CooldownMark | DispelMark> {
  const drawn = new Set(visible.map((m) => m.id));
  return orderMarkers<CooldownMark | DispelMark>([
    ...model.cooldowns.filter((c) => !drawn.has(c.id)),
    ...model.dispels.filter((d) => !drawn.has(d.id)),
  ]);
}

/** The deaths a folded wipe doesn't draw, in time order, for the marker list. */
export function foldedDeaths(model: TimelineModel): DeathMark[] {
  return model.deaths.filter((d) => d.row < 0);
}

/**
 * Whose personal rows show: every player with a personal cast when `all` is set; otherwise the selected death's
 * player, or the caster of a selected personal cast (so selecting a cast in the row keeps the row).
 */
export function personalPlayersFor(model: TimelineModel, selectedRef: string | null, all: boolean): string[] {
  if (all) return [...model.personals.keys()];
  if (!selectedRef) return [];
  const death = model.deaths.find((d) => d.ref === selectedRef);
  if (death) return [death.player];
  const cast = model.cooldowns.find((c) => c.ref === selectedRef);
  return cast?.group === "personal" ? [cast.caster] : [];
}

// ---------------------------------------------------------------------------
// Selection links
// ---------------------------------------------------------------------------

/** How long after a damage window's first hit a death counts as the window's, ms. */
export const WINDOW_DEATH_MS = 10_000;

/** Whether a cast's effect was active at `t` (a cast with no known end: only at its own time). */
export function activeAt(c: CooldownMark, t: number): boolean {
  return c.tMs <= t && t <= c.endMs;
}

/** The damage window a death falls in: the latest one at or before it, within `WINDOW_DEATH_MS`. */
export function windowOfDeath(windows: readonly WindowMark[], d: DeathMark): WindowMark | null {
  let found: WindowMark | null = null;
  for (const w of windows) if (w.tMs <= d.tMs && d.tMs <= w.tMs + WINDOW_DEATH_MS && (!found || w.tMs > found.tMs)) found = w;
  return found;
}

/**
 * The casts a damage window links: those active at its first hit, plus, for each raid defensive the payload lists
 * as active there, its latest cast at or before the hit (which also covers a cast with no known end).
 */
export function castsForWindow(model: TimelineModel, w: WindowMark): CooldownMark[] {
  const out = new Set(model.cooldowns.filter((c) => activeAt(c, w.tMs)));
  for (const spellId of w.defensiveActive) {
    const latest = model.cooldowns
      .filter((c) => (c.group === "raid" || c.group === "healer") && c.spellId === spellId && c.tMs <= w.tMs)
      .at(-1);
    if (latest) out.add(latest);
  }
  return [...out];
}

/**
 * The ids of the markers a selection links to, the selected markers included; null when the selection links
 * nothing (none, a mechanic, or a ref the timeline doesn't have), so nothing dims.
 *
 * - A window links the casts active at its first hit (`castsForWindow`), the casts that left a cooldown down at it
 *   (`spentBefore`), the deaths up to `WINDOW_DEATH_MS` after it and the mechanic clusters in that span.
 * - A burn window links the offensive casts used in it and those that left an offensive down at its start.
 * - A death links the casts on that player (an external's or a rez's recipient), the player's personals, the window
 *   it falls in, and the mechanic clusters and the dispels from that player in the `WINDOW_DEATH_MS` before it.
 * - A cast links the windows whose first hit falls inside its effect, the windows and burn windows it was spent
 *   before or used in, and the mechanic clusters in it.
 */
export function linkedIds(model: TimelineModel, ref: string | null): Set<string> | null {
  if (!ref) return null;
  const ids = new Set<string>();
  const clustersIn = (start: number, end: number) => {
    for (const row of model.rows) {
      for (const m of [...row.marks, ...row.loose]) if (m.tMs <= end && m.endMs >= start) ids.add(m.id);
    }
  };

  const w = model.windows.find((x) => x.ref === ref);
  if (w) {
    ids.add(w.id);
    for (const c of castsForWindow(model, w)) ids.add(c.id);
    for (const s of w.spentBefore) ids.add(s.cast_ref);
    for (const d of model.deaths) if (d.tMs >= w.tMs && d.tMs <= w.tMs + WINDOW_DEATH_MS) ids.add(d.id);
    clustersIn(w.tMs, w.tMs + WINDOW_DEATH_MS);
    return ids;
  }
  const b = model.burns.find((x) => x.ref === ref);
  if (b) {
    ids.add(b.id);
    for (const u of b.used) ids.add(u.cast_ref);
    for (const s of b.spentBefore) ids.add(s.cast_ref);
    return ids;
  }
  const d = model.deaths.find((x) => x.ref === ref);
  if (d) {
    ids.add(d.id);
    for (const c of model.cooldowns) {
      if (c.recipient === d.player || (c.group === "personal" && c.caster === d.player)) ids.add(c.id);
    }
    const win = windowOfDeath(model.windows, d);
    if (win) ids.add(win.id);
    clustersIn(d.tMs - WINDOW_DEATH_MS, d.tMs);
    for (const x of model.dispels) {
      if (x.player === d.player && x.tMs <= d.tMs && x.tMs >= d.tMs - WINDOW_DEATH_MS) ids.add(x.id);
    }
    return ids;
  }
  const c = model.cooldowns.find((x) => x.ref === ref);
  if (c) {
    ids.add(c.id);
    for (const x of model.windows) {
      if (activeAt(c, x.tMs) || x.spentBefore.some((s) => s.cast_ref === c.ref)) ids.add(x.id);
    }
    for (const x of model.burns) {
      if (x.used.some((u) => u.cast_ref === c.ref) || x.spentBefore.some((s) => s.cast_ref === c.ref)) ids.add(x.id);
    }
    clustersIn(c.tMs, c.endMs);
    return ids;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Keyboard
// ---------------------------------------------------------------------------

/** The index of the first marker whose ref is `ref`, or -1. */
/** Where a mechanic marker opens its mechanic: at its cluster, or at its failure outside clusters. */
export type MechanicPlace = { c: number } | { f: number };

export function mechanicPlace(m: MechanicMark): MechanicPlace | undefined {
  if (m.clusterN > 0) return { c: m.clusterN };
  if (m.failureN > 0) return { f: m.failureN };
  return undefined;
}

export function indexOfRef(ordered: readonly Marker[], ref: string | null): number {
  return ref ? ordered.findIndex((m) => m.ref === ref) : -1;
}

export type StepKey = "ArrowRight" | "ArrowDown" | "ArrowLeft" | "ArrowUp" | "Home" | "End";

/** Where a stepping key moves from `index` among `count` markers: no wrap, and -1 (nothing focused yet) starts at an end. */
export function stepIndex(count: number, index: number, key: StepKey): number {
  if (count <= 0) return -1;
  switch (key) {
    case "Home":
      return 0;
    case "End":
      return count - 1;
    case "ArrowRight":
    case "ArrowDown":
      return index < 0 ? 0 : Math.min(count - 1, index + 1);
    case "ArrowLeft":
    case "ArrowUp":
      return index < 0 ? count - 1 : Math.max(0, index - 1);
  }
}

export function isStepKey(key: string): key is StepKey {
  return ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"].includes(key);
}
