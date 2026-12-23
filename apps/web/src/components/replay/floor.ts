// apps/web/src/components/replay/floor.ts
//
// The floor under the replay and the one transform from world yards to the canvas:
//
//   - the part of the floor drawn is the pull's own samples on that floor plus a margin (`samplesBounds`), never the
//     whole floor, because several bosses share one;
//   - world X runs north (up the screen) and world Y west (left), so screen x grows as Y falls and screen y grows as
//     X falls (`makeView`); one yard is the same number of pixels both ways;
//   - a few seconds of the pull (the pop-up replay) show only where the players stood in them (`cropBounds`);
//   - the reader zooms (1x to `MAX_ZOOM`, around the pointer) and pans; the pan is clamped so the floor never leaves;
//   - the grid's step and the yard scale's length are round numbers of yards (`gridStepYd`, `scaleBarYd`);
//   - an arena background (`GET /v1/art/arenas`) is an image of the boss's room that covers its bounds exactly, placed
//     by `artUv`/`artRect`: u = (max_y - Y) / (max_y - min_y) left to right, v = (max_x - X) / (max_x - min_x) top to
//     bottom. The one for the phase comes first, in an arena that changes shape; a boss without one gets a plain grid
//     (`floorSources`).
//
// Pure functions, tested in floor.test.ts.

import type { ApiGet, Schema } from "@khadbot/api-client";

import { indexAtOrBefore, MAX_GAP_MS, type Track } from "./tracks";

/** Floor bounds in world yards. */
export interface Bounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

export const MAX_ZOOM = 4;
/** Room around the pull's samples, yards. */
export const MARGIN_YD = 10;
/** The smallest span drawn, yards, so a pull where everyone stood still still shows its surroundings. */
export const MIN_SPAN_YD = 40;

/**
 * The box around every sample on `uimapId` (ignoring every other floor), grown by `margin` yards each way and to at
 * least `minSpan` yards across both ways; null when no sample is on that floor.
 */
export function samplesBounds(
  tracks: readonly { x: readonly number[]; y: readonly number[]; uimap_id: readonly number[] }[],
  uimapId: number,
  margin = MARGIN_YD,
  minSpan = MIN_SPAN_YD,
): Bounds | null {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const tr of tracks) {
    for (let i = 0; i < tr.x.length; i++) {
      if (tr.uimap_id[i] !== uimapId) continue;
      const x = tr.x[i]!;
      const y = tr.y[i]!;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  if (minX === Infinity) return null;
  const grow = (lo: number, hi: number): [number, number] => {
    const extra = Math.max(0, minSpan - (hi - lo + 2 * margin)) / 2;
    return [lo - margin - extra, hi + margin + extra];
  };
  const [x0, x1] = grow(minX, maxX);
  const [y0, y1] = grow(minY, maxY);
  return { minX: x0, maxX: x1, minY: y0, maxY: y1 };
}

/** Room around the raid when only a few seconds are shown, yards. */
const CROP_MARGIN_YD = 6;
/** The smallest span a few seconds are drawn at, yards. */
const CROP_SPAN_YD = 30;

/**
 * The box around where the players stood on `uimapId` between two times; null when none did. Those with no sample in
 * them (dead since before, say) don't widen it.
 */
export function cropBounds(
  units: readonly { kind: "player" | "npc"; track: Track }[],
  uimapId: number,
  [startMs, endMs]: readonly [number, number],
): Bounds | null {
  const tracks = units
    .filter((u) => u.kind === "player")
    .map(({ track }) => {
      // From the sample before the start: a player moves from it.
      const first = indexAtOrBefore(track.t_ms, startMs);
      const from = first >= 0 && startMs - track.t_ms[first]! <= MAX_GAP_MS ? first : first + 1;
      const to = indexAtOrBefore(track.t_ms, endMs) + 1;
      return { x: track.x.slice(from, to), y: track.y.slice(from, to), uimap_id: track.uimap_id.slice(from, to) };
    });
  return samplesBounds(tracks, uimapId, CROP_MARGIN_YD, CROP_SPAN_YD);
}

// ---------------------------------------------------------------------------
// The view
// ---------------------------------------------------------------------------

/** The reader's zoom (1 to MAX_ZOOM) and pan (px, from the fitted centre). */
export interface ViewState {
  zoom: number;
  panX: number;
  panY: number;
}

export const RESET_VIEW: ViewState = { zoom: 1, panX: 0, panY: 0 };

export interface View {
  width: number;
  height: number;
  pxPerYd: number;
  /** World (X north, Y west) to canvas px. */
  toScreen: (x: number, y: number) => [number, number];
  /** Canvas px to world (X, Y). */
  toWorld: (sx: number, sy: number) => [number, number];
}

/** The fitted scale: the whole of `bounds` inside a `width` x `height` canvas at zoom 1. */
function fitScale(bounds: Bounds, width: number, height: number): number {
  const spanAcross = Math.max(1e-6, bounds.maxY - bounds.minY);
  const spanDown = Math.max(1e-6, bounds.maxX - bounds.minX);
  return Math.max(1e-6, Math.min(width / spanAcross, height / spanDown));
}

export function makeView(bounds: Bounds, width: number, height: number, state: ViewState = RESET_VIEW): View {
  const pxPerYd = fitScale(bounds, width, height) * state.zoom;
  const cx = (bounds.minX + bounds.maxX) / 2;
  const cy = (bounds.minY + bounds.maxY) / 2;
  const ox = width / 2 + state.panX;
  const oy = height / 2 + state.panY;
  return {
    width,
    height,
    pxPerYd,
    toScreen: (x, y) => [ox + (cy - y) * pxPerYd, oy + (cx - x) * pxPerYd],
    toWorld: (sx, sy) => [cx - (sy - oy) / pxPerYd, cy - (sx - ox) / pxPerYd],
  };
}

/** The pan clamped so the floor's box always covers the canvas's centre (none at zoom 1, where it all fits). */
export function clampView(state: ViewState, bounds: Bounds, width: number, height: number): ViewState {
  const zoom = Math.min(MAX_ZOOM, Math.max(1, state.zoom));
  const px = fitScale(bounds, width, height) * zoom;
  const maxPanX = zoom > 1 ? ((bounds.maxY - bounds.minY) * px) / 2 : 0;
  const maxPanY = zoom > 1 ? ((bounds.maxX - bounds.minX) * px) / 2 : 0;
  const clamp = (v: number, m: number) => Math.min(m, Math.max(-m, v));
  return { zoom, panX: clamp(state.panX, maxPanX), panY: clamp(state.panY, maxPanY) };
}

/** The view zoomed by `factor` around the canvas point (`px`, `py`), which keeps the same world point under it. */
export function zoomAt(
  state: ViewState,
  factor: number,
  px: number,
  py: number,
  bounds: Bounds,
  width: number,
  height: number,
): ViewState {
  const zoom = Math.min(MAX_ZOOM, Math.max(1, state.zoom * factor));
  if (zoom === state.zoom) return state;
  const k = zoom / state.zoom;
  const dx = px - width / 2 - state.panX;
  const dy = py - height / 2 - state.panY;
  return clampView({ zoom, panX: px - width / 2 - dx * k, panY: py - height / 2 - dy * k }, bounds, width, height);
}

const NICE_YD = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000];

/** The grid's step: the smallest round number of yards at least `minPx` apart on screen. */
export function gridStepYd(pxPerYd: number, minPx = 40): number {
  return NICE_YD.find((yd) => yd * pxPerYd >= minPx) ?? NICE_YD[NICE_YD.length - 1]!;
}

/** The yard scale: the largest round number of yards no longer than `maxPx` on screen (at least 1 yard). */
export function scaleBarYd(pxPerYd: number, maxPx = 100): number {
  let best = NICE_YD[0]!;
  for (const yd of NICE_YD) if (yd * pxPerYd <= maxPx) best = yd;
  return best;
}

// ---------------------------------------------------------------------------
// Arena backgrounds
// ---------------------------------------------------------------------------

/** One background of `GET /v1/art/arenas`, its image path relative to the API's origin. */
export type ArenaArt = Schema<"ArenaArt">;

/** `GET /v1/art/arenas`. */
export type ArenaList = ApiGet<"/v1/art/arenas">;

/** What the floor shows: the boss's arena and the world bounds it covers, or a plain grid. */
export type FloorSource = { kind: "arena"; url: string; bounds: ArenaArt["bounds"] } | { kind: "grid" };

/** Whose arena background a floor shows: the pull's boss, and the phase at the moment drawn. */
export interface ArenaMoment {
  encounterId: number | null | undefined;
  phaseId: string | null;
}

/**
 * What can be drawn for `uimapId`, best first: the boss's arena background for the phase, its one for every other phase,
 * a plain grid. The last entry is always a grid, so an image that fails has something after it.
 */
export function floorSources(
  list: ArenaList | null | undefined,
  uimapId: number | null,
  { encounterId, phaseId }: ArenaMoment,
): FloorSource[] {
  const arenas = list?.arenas.filter((a) => a.encounter_id === encounterId && a.uimap_id === uimapId) ?? [];
  const best = [arenas.find((a) => phaseId !== null && a.phases?.includes(phaseId)), arenas.find((a) => !a.phases)];
  return [
    ...best.flatMap((a): FloorSource[] => (a ? [{ kind: "arena", url: a.url, bounds: a.bounds }] : [])),
    { kind: "grid" },
  ];
}

/** The first of `sources` whose image hasn't failed; the grid at their end never does. */
export function usableSource(sources: readonly FloorSource[], failed: (url: string) => boolean): FloorSource {
  return sources.find((s) => !("url" in s) || !failed(s.url)) ?? { kind: "grid" };
}

/** The phase a moment falls in: the last one that has started. Null before the first. */
export function phaseIdAt(phases: readonly { id: string; start_ms: number }[], ms: number): string | null {
  let id: string | null = null;
  for (const p of phases) if (p.start_ms <= ms) id = p.id;
  return id;
}

/** Where world (X, Y) falls on an image cropped to `bounds`: u left to right, v top to bottom, 0 to 1 inside. */
export function artUv(bounds: ArenaArt["bounds"], x: number, y: number): [number, number] {
  return [(bounds.max_y - y) / (bounds.max_y - bounds.min_y), (bounds.max_x - x) / (bounds.max_x - bounds.min_x)];
}

/** The canvas rectangle an image cropped to `bounds` covers in `view`. */
export function artRect(bounds: ArenaArt["bounds"], view: View): { x: number; y: number; w: number; h: number } {
  const [x0, y0] = view.toScreen(bounds.max_x, bounds.max_y);
  const [x1, y1] = view.toScreen(bounds.min_x, bounds.min_y);
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
