// apps/web/src/components/replay/floor.ts
//
// The floor under the replay and the one transform from world yards to the canvas:
//
//   - the part of the floor drawn is the pull's own samples on that floor plus a margin (`samplesBounds`), never the
//     whole floor, because several bosses share one;
//   - world X runs north (up the screen) and world Y west (left), so screen x grows as Y falls and screen y grows as
//     X falls (`makeView`); one yard is the same number of pixels both ways;
//   - the reader zooms (1x to `MAX_ZOOM`, around the pointer) and pans; the pan is clamped so the floor never leaves;
//   - the grid's step and the yard scale's length are round numbers of yards (`gridStepYd`, `scaleBarYd`);
//   - floor art (`GET /v1/art/floors`) is an image cropped to its floor's bounds and placed by `artUv`/`artRect`:
//     u = (max_y - Y) / (max_y - min_y) left to right, v = (max_x - X) / (max_x - min_x) top to bottom. The boss's own
//     arena background comes first (the one for the phase, in an arena that changes shape), then the minimap, the world
//     map where the minimap is missing, and a plain grid where none is uploaded (`floorSources`).
//
// Pure functions, tested in floor.test.ts.

import type { ApiGet, Schema } from "@khadbot/api-client";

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
// Floor art
// ---------------------------------------------------------------------------

/** One floor of `GET /v1/art/floors`, its image paths relative to the API's origin. */
export type FloorArt = Schema<"FloorArt">;

/** `GET /v1/art/floors`. */
export type FloorList = ApiGet<"/v1/art/floors">;

/** What the floor shows: an image and the world bounds it covers, or a plain grid (`not-uploaded`: a known floor). */
export type FloorSource =
  | { kind: "arena" | "minimap" | "world-map"; url: string; bounds: FloorArt["bounds"] }
  | { kind: "not-uploaded" | "grid" };

/** Whose arena background a floor shows: the pull's boss, and the phase at the moment drawn. */
export interface ArenaMoment {
  encounterId: number | null | undefined;
  phaseId: string | null;
}

/**
 * What can be drawn for `uimapId`, best first: the boss's arena background for the phase (else its one for every other
 * phase), the minimap, the world map. The last entry is always a grid, so an image that fails has something after it.
 */
export function floorSources(
  list: FloorList | null | undefined,
  uimapId: number | null,
  { encounterId, phaseId }: ArenaMoment,
): FloorSource[] {
  if (!list || uimapId === null) return [{ kind: "grid" }];
  const sources: FloorSource[] = [];
  const arenas = list.arenas.filter((a) => a.encounter_id === encounterId && a.uimap_id === uimapId);
  const arena = arenas.find((a) => phaseId !== null && a.phases?.includes(phaseId)) ?? arenas.find((a) => !a.phases);
  if (arena) sources.push({ kind: "arena", url: arena.url, bounds: arena.bounds });
  const art = list.floors.find((f) => f.uimap_id === uimapId);
  if (art?.minimap_url) sources.push({ kind: "minimap", url: art.minimap_url, bounds: art.bounds });
  if (art?.world_map_url) sources.push({ kind: "world-map", url: art.world_map_url, bounds: art.bounds });
  sources.push({ kind: art && !sources.length ? "not-uploaded" : "grid" });
  return sources;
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
export function artUv(bounds: FloorArt["bounds"], x: number, y: number): [number, number] {
  return [(bounds.max_y - y) / (bounds.max_y - bounds.min_y), (bounds.max_x - x) / (bounds.max_x - bounds.min_x)];
}

/** The canvas rectangle an image cropped to `bounds` covers in `view`. */
export function artRect(bounds: FloorArt["bounds"], view: View): { x: number; y: number; w: number; h: number } {
  const [x0, y0] = view.toScreen(bounds.max_x, bounds.max_y);
  const [x1, y1] = view.toScreen(bounds.min_x, bounds.min_y);
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
