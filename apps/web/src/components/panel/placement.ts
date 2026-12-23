// apps/web/src/components/panel/placement.ts
//
// Where the movable detail window opens: clear of the row it was opened from, and of the chart around that row, so a
// claim and its proof can be read side by side (WEB-83). Pure geometry on viewport boxes; the frame (detail-window.tsx)
// measures the page.
//
// The free bands above, below, left and right of the row are the places that clear it. A table row spans the page, so
// for most rows that is above or below, and the window takes the height the band has: `maxHeight`, which its body
// scrolls inside. In order:
//
//   1. the place the reader moved it to before, when that is clear of the row and the chart;
//   2. a band clear of both, the tallest first (up to `want`), then the nearest to that place or, without one, to the
//      right edge below the top bar;
//   3. a band clear of the row, covering the least of the chart;
//   4. nothing fits: the place covering the least of the chart, then of the row, and what was clicked only when no
//      place avoids it.
//
// A place is remembered from the nearer edge on each axis, so it holds its corner in another size of browser window.

export interface Point {
  x: number;
  y: number;
}

export interface Size {
  width: number;
  height: number;
}

/** A box in viewport pixels. */
export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface Placed extends Point {
  /** How tall the window may be there. */
  maxHeight: number;
}

/** The gap kept to the viewport's edges, and to what the window avoids. */
export const EDGE_PX = 16;
export const GAP_PX = 8;

export interface PlaceInput {
  /** What was clicked; null when nothing on the page was. */
  opener: Box | null;
  /** The row it belongs to. */
  row: Box | null;
  /** The chart the row belongs to. */
  chart: Box | null;
  width: number;
  /** The least height the window is useful at, and the height it would like. */
  min: number;
  want: number;
  viewport: Size;
  /** The highest the window opens (below the top bar while that shows). */
  top: number;
  /** Where it opens with nothing to avoid. */
  home: Point;
  /** Where the reader moved it before. */
  remembered: EdgeOffsets | null;
}

const overlap = (a: Box, b: Box | null) =>
  b ? Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)) : 0;

const clamp = (n: number, lo: number, hi: number) => Math.min(Math.max(n, lo), Math.max(lo, hi));

const grown = (b: Box | null): Box | null =>
  b && { left: b.left - GAP_PX, top: b.top - GAP_PX, right: b.right + GAP_PX, bottom: b.bottom + GAP_PX };

/** `p` moved the least so the window stays inside the viewport at its least height. */
export function clampPosition(p: Point, width: number, min: number, viewport: Size): Placed {
  const x = clamp(p.x, 0, viewport.width - width);
  const y = clamp(p.y, 0, viewport.height - min);
  return { x, y, maxHeight: Math.max(Math.min(min, viewport.height), viewport.height - y - EDGE_PX) };
}

/** Where the window opens; see the rules at the top. */
export function placeWindow(input: PlaceInput): Placed {
  const { width, viewport, top, home, remembered } = input;
  const row = grown(input.row ?? input.opener);
  const chart = grown(input.chart);
  const opener = grown(input.opener);
  const bottom = viewport.height - EDGE_PX;
  const min = Math.max(1, Math.min(input.min, bottom - Math.min(top, EDGE_PX)));
  const want = Math.max(min, input.want);
  const box = (x: number, y: number, height: number): Box => ({ left: x, top: y, right: x + width, bottom: y + height });

  // How far down a window at (x, y) can reach before the viewport's edge or something it is clear of.
  const reach = (x: number, y: number) => {
    let end = bottom;
    for (const b of [row, chart]) {
      if (b && x < b.right && x + width > b.left && b.top >= y + min) end = Math.min(end, b.top);
    }
    return Math.max(min, end - y);
  };

  const near = remembered ? fromOffsets(remembered, { width, height: Math.min(want, bottom - top) }, viewport) : null;
  if (near) {
    const at = clampPosition(near, width, min, viewport);
    const least = box(at.x, at.y, min);
    if (!overlap(least, row) && !overlap(least, chart)) return { x: at.x, y: at.y, maxHeight: reach(at.x, at.y) };
  }
  const goal = near ?? home;

  const minX = Math.min(EDGE_PX, Math.max(0, viewport.width - width));
  const maxX = Math.max(minX, viewport.width - EDGE_PX - width);
  const first = Math.min(top, Math.max(0, bottom - min));
  const last = Math.max(first, bottom - min);
  const xs = new Set([minX, maxX, clamp(goal.x, minX, maxX)]);
  const ys = new Set([first, last, clamp(goal.y, first, last)]);
  for (const b of [row, chart, opener]) {
    if (!b) continue;
    for (const x of [b.right, b.left - width]) if (x >= minX && x <= maxX) xs.add(x);
    // Below it, and above it at the least and at the full height.
    for (const y of [b.bottom, b.top - min, b.top - want]) if (y >= first && y <= last) ys.add(y);
  }

  let best: Placed | null = null;
  let bestScore: number[] = [];
  for (const x of xs) {
    for (const y of ys) {
      const least = box(x, y, min);
      const onRow = overlap(least, row);
      const onChart = overlap(least, chart);
      const maxHeight = onRow ? min : reach(x, y);
      const used = Math.min(want, maxHeight);
      const score = [
        overlap(least, opener) ? 1 : 0,
        onRow ? 1 : 0,
        onChart,
        onRow,
        -used,
        Math.hypot(x - goal.x, y - goal.y),
      ];
      const better = best === null || firstDifference(score, bestScore) < 0;
      if (better) {
        best = { x, y, maxHeight };
        bestScore = score;
      }
    }
  }
  return best!;
}

function firstDifference(a: readonly number[], b: readonly number[]): number {
  for (let i = 0; i < a.length; i++) if (Math.abs(a[i]! - b[i]!) > 0.5) return a[i]! - b[i]!;
  return 0;
}

/**
 * Where an open window stays for another press: where it is, no taller than reaches what was pressed; null when it
 * covers that, so it has to move.
 */
export function stayPut(at: Point, { opener, row, width, min, viewport }: Pick<PlaceInput, "opener" | "row" | "width" | "min" | "viewport">): Placed | null {
  const here = clampPosition(at, width, min, viewport);
  const avoid = grown(row ?? opener);
  if (!avoid || here.x >= avoid.right || here.x + width <= avoid.left || here.y >= avoid.bottom) return here;
  if (avoid.top < here.y + min) return null;
  return { ...here, maxHeight: Math.min(here.maxHeight, avoid.top - here.y) };
}

// ---------------------------------------------------------------------------
// The remembered place
// ---------------------------------------------------------------------------

/** A distance from one edge of the viewport to the window's same edge, on each axis. */
export interface EdgeOffsets {
  x: { edge: "left" | "right"; px: number };
  y: { edge: "top" | "bottom"; px: number };
}

export function toOffsets(at: Point, size: Size, viewport: Size): EdgeOffsets {
  const right = viewport.width - at.x - size.width;
  const bottom = viewport.height - at.y - size.height;
  return {
    x: at.x <= right ? { edge: "left", px: Math.round(at.x) } : { edge: "right", px: Math.round(right) },
    y: at.y <= bottom ? { edge: "top", px: Math.round(at.y) } : { edge: "bottom", px: Math.round(bottom) },
  };
}

export function fromOffsets(o: EdgeOffsets, size: Size, viewport: Size): Point {
  return {
    x: o.x.edge === "left" ? o.x.px : viewport.width - o.x.px - size.width,
    y: o.y.edge === "top" ? o.y.px : viewport.height - o.y.px - size.height,
  };
}

/** Saved offsets; null for anything malformed. */
export function parseOffsets(raw: string | null): EdgeOffsets | null {
  if (!raw) return null;
  try {
    const { x, y } = JSON.parse(raw) as { x?: { edge?: unknown; px?: unknown }; y?: { edge?: unknown; px?: unknown } };
    if ((x?.edge !== "left" && x?.edge !== "right") || (y?.edge !== "top" && y?.edge !== "bottom")) return null;
    if (typeof x.px !== "number" || typeof y.px !== "number" || !Number.isFinite(x.px) || !Number.isFinite(y.px)) return null;
    return { x: { edge: x.edge, px: x.px }, y: { edge: y.edge, px: y.px } };
  } catch {
    return null;
  }
}
