// apps/web/src/components/timeline/chart/row-presence.ts
//
// Rows that leave the chart (a channel turned off, a preset without it) stay drawn for one motion (motion.ts) while
// they collapse: at the place the rows below now start, height 0, faded out, inert and hidden from assistive tech, so
// the rows below slide up into a closing gap rather than jumping into an empty one. Under reduced motion a row leaves
// at once. A row that comes back while still leaving is simply drawn again.
//
// `leavingAfter` and `withLeaving` are pure; `useLeavingRows` holds the leaving rows and drops them after the motion.

import { useEffect, useMemo, useState } from "react";

import type { ChannelRow } from "../rows/channel-layout";
import type { ChannelId } from "../channels";
import { MOTION_MS, prefersReducedMotion } from "../motion";

/** A drawn row; `leaving` while it collapses on its way out. */
export interface DrawnRow extends ChannelRow {
  leaving?: true;
}

/** A row on its way out, and the rows that followed it, in order, when it left. */
export interface LeavingRow {
  row: ChannelRow;
  next: readonly ChannelId[];
}

/**
 * The rows leaving after a change from `prev` to `rows`: those still leaving that didn't come back, and those `prev`
 * drew that `rows` doesn't. Returns `leaving` itself when nothing changed; none under reduced motion.
 */
export function leavingAfter(
  prev: readonly ChannelRow[],
  rows: readonly ChannelRow[],
  leaving: readonly LeavingRow[],
  reduced: boolean,
): readonly LeavingRow[] {
  if (reduced) return leaving.length ? [] : leaving;
  const ids = new Set(rows.map((r) => r.id));
  const kept = leaving.filter((l) => !ids.has(l.row.id));
  const gone: LeavingRow[] = [];
  prev.forEach((row, i) => {
    if (!ids.has(row.id)) gone.push({ row, next: prev.slice(i + 1).map((r) => r.id) });
  });
  if (!gone.length && kept.length === leaving.length) return leaving;
  return [...kept, ...gone];
}

/**
 * The rows to draw: `rows`, with each leaving row before the first row that followed it and is still drawn (at that
 * row's new top), or at the end (at `end`), with no height.
 */
export function withLeaving(rows: readonly ChannelRow[], leaving: readonly LeavingRow[], end: number): DrawnRow[] {
  const out: DrawnRow[] = [...rows];
  for (const l of leaving) {
    const at = l.next.map((id) => out.findIndex((r) => r.id === id && !r.leaving)).find((i) => i >= 0) ?? -1;
    const top = at >= 0 ? out[at]!.top : end;
    const collapsed: DrawnRow = { ...l.row, top, height: 0, leaving: true };
    if (at >= 0) out.splice(at, 0, collapsed);
    else out.push(collapsed);
  }
  return out;
}

/** `rows` plus the rows that just left, kept one motion while they collapse (none under reduced motion). */
export function useLeavingRows(rows: readonly ChannelRow[], end: number): readonly DrawnRow[] {
  const [prev, setPrev] = useState(rows);
  const [leaving, setLeaving] = useState<readonly LeavingRow[]>([]);
  if (prev !== rows) {
    setPrev(rows);
    const next = leavingAfter(prev, rows, leaving, prefersReducedMotion());
    if (next !== leaving) setLeaving(next);
  }
  useEffect(() => {
    if (!leaving.length) return;
    const timer = window.setTimeout(() => setLeaving([]), MOTION_MS);
    return () => window.clearTimeout(timer);
  }, [leaving]);
  return useMemo(() => (leaving.length ? withLeaving(rows, leaving, end) : rows), [rows, leaving, end]);
}
