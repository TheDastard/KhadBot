// apps/web/src/components/timeline/mechanics-channel.ts
//
// The Mechanics channel's layout, worked out from the model and the mechanics' facts (the encounter file's kind,
// abilities and name, through the chart's `mechanics` lookup). Pure functions; channel-mechanics.tsx draws it and
// channel-layout.ts takes its height.
//
// Folded, the channel is one strip: every mechanic's activity as a muted density strip (hits per slice of the pull),
// and above it a red tick per failing cluster and per failure outside clusters, taller the more players failed
// (`tickHeight`). Open, the strip stays and under it come, top to bottom:
//   - one row per mechanic with failures, most failures first (then name), its clusters muted and a badge per
//     failing cluster and per failure outside clusters; its label says "n failures" and who failed most ("Most: A 13,
//     B 11, C 9": the clusters each player failed in, plus their failures outside clusters);
//   - one row per dispel mechanic (`kind: dispel`) without failures whose debuffs were dispelled: each debuff a line
//     from when it landed to its dispel (the payload's dispels matched by aura to the mechanic's abilities), packed
//     into at most `MAX_DISPEL_ROWS` sub-rows, labelled with the count and the median wait;
//   - one line naming the mechanics with no failures;
//   - "Show N damage sources": the unavoidable mechanics (`kind: unavoidable`) without failures, one thin row each
//     with its clusters, folded by default (the setting is saved with the channels, channels.ts).
// Without the facts every mechanic without failures is on the clean line.

import type { MechanicFacts } from "@/components/shared/mechanic-tip";

import { packByStart, rowCount, type DispelMark, type MechanicMark, type MechanicRow, type TimelineModel } from "./markers";

// ---------------------------------------------------------------------------
// Heights, px
// ---------------------------------------------------------------------------

/** The folded strip (also the open channel's first row) and a failing mechanic's row. */
export const H_MECH_STRIP = 34;
export const H_MECH_ROW = 34;
/** The clean line and the damage sources' toggle line. */
export const H_MECH_LINE = 24;
/** A damage source's row. */
export const H_MECH_SOURCE = 20;
/** A dispel row: its sub-rows' pitch, the padding above and below them, and its least height. */
export const DISPEL_PITCH = 6;
export const DISPEL_PAD = 4;
export const MAX_DISPEL_ROWS = 4;
/** The strip's activity bars' tallest height and its ticks' least and greatest heights. */
export const ACTIVITY_BAR = 10;
export const TICK_MIN = 5;
export const TICK_MAX = 14;

/** A failing cluster's tick height: taller the more players failed (a failure outside clusters counts one). */
export function tickHeight(m: MechanicMark): number {
  const n = m.loose ? 1 : m.failedPlayers.length || m.failures;
  return Math.min(TICK_MAX, Math.max(TICK_MIN, 3 + n));
}

export function dispelRowHeight(subRows: number): number {
  return Math.max(H_MECH_ROW, subRows * DISPEL_PITCH + 2 * DISPEL_PAD);
}

// ---------------------------------------------------------------------------
// The layout
// ---------------------------------------------------------------------------

export interface FailingRow {
  row: MechanicRow;
  facts: MechanicFacts | undefined;
  /** From the channel's top, px. */
  top: number;
  /** Its failing clusters and failures outside clusters, in time order: the row's badges. */
  badges: MechanicMark[];
  /** "Most: A 13, B 11, C 9", or "" when no failure is charged to anyone. */
  most: string;
}

export interface DispelLine {
  /** When the debuff landed (the dispel's own time when the application wasn't found), and its dispel. */
  startMs: number;
  endMs: number;
  /** Its sub-row, 0 at the top. */
  row: number;
  dispel: DispelMark;
  /** The line's accessible text and tooltip. */
  text: string;
}

export interface DispelRow {
  row: MechanicRow;
  facts: MechanicFacts | undefined;
  top: number;
  height: number;
  lines: DispelLine[];
  /** The median wait from landing to dispel, ms; null when no application was found. */
  medianMs: number | null;
}

export interface SourceRow {
  row: MechanicRow;
  facts: MechanicFacts | undefined;
  top: number;
  hits: number;
}

export interface MechanicsLayout {
  open: boolean;
  sourcesOpen: boolean;
  /** The channel's height as drawn. */
  height: number;
  /** Every failure on the pull: the clusters' and those outside clusters. */
  failures: number;
  /** Hits per slice of the pull, every mechanic together, and the busiest slice's. */
  activity: { binMs: number; counts: number[]; peak: number };
  /** The strip's ticks: the failing clusters and the failures outside clusters, in time order. */
  ticks: MechanicMark[];
  failing: FailingRow[];
  dispel: DispelRow[];
  /** The clean line's top and the names on it, or null when every mechanic has a row. */
  clean: { top: number; names: string[] } | null;
  /** The damage sources' toggle line and their rows (placed only while open), or null when there are none. */
  sources: { top: number; rows: SourceRow[] } | null;
}

/** "Most: A 13, B 11, C 9": the players with most failures on a mechanic, at most three; "" when none is charged. */
export function mostLine(row: MechanicRow, top = 3): string {
  const counts = new Map<string, number>();
  for (const m of [...row.marks, ...row.loose]) {
    if (m.failures <= 0) continue;
    for (const p of m.failedPlayers) counts.set(p, (counts.get(p) ?? 0) + 1);
  }
  const most = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, top);
  return most.length ? `Most: ${most.map(([p, n]) => `${p} ${n}`).join(", ")}` : "";
}

export function median(values: readonly number[]): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid]! : (sorted[mid - 1]! + sorted[mid]!) / 2;
}

function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`;
}

/** A dispel row's label: "34 dispelled · median 13.3 s". */
export function dispelText(r: Pick<DispelRow, "lines" | "medianMs">): string {
  return `${r.lines.length} dispelled${r.medianMs === null ? "" : ` · median ${seconds(r.medianMs)}`}`;
}

function dispelLineText(name: string, d: DispelMark): string {
  const wait = d.appliedMs === null ? "" : ` for ${seconds(d.tMs - d.appliedMs)}`;
  const by = d.dispeller ? `, removed by ${d.dispeller}${d.spell ? ` (${d.spell})` : ""}` : "";
  return `${name} on ${d.player}${wait}${by}`;
}

/** The strip's activity: each cluster's hits spread over the slices it spans. */
export function activityBins(model: TimelineModel, durationMs: number, bins: number): MechanicsLayout["activity"] {
  const n = Math.max(1, bins);
  const binMs = Math.max(1, durationMs) / n;
  const counts = new Array<number>(n).fill(0);
  for (const row of model.rows) {
    for (const m of row.marks) {
      const first = Math.min(n - 1, Math.max(0, Math.floor(m.tMs / binMs)));
      const last = Math.min(n - 1, Math.max(first, Math.floor(m.endMs / binMs)));
      const share = m.hits / (last - first + 1);
      for (let i = first; i <= last; i++) counts[i]! += share;
    }
  }
  return { binMs, counts, peak: Math.max(0, ...counts) };
}

const byTime = (marks: MechanicMark[]) => marks.sort((a, b) => a.tMs - b.tMs || (a.id < b.id ? -1 : 1));

/** A mechanic's failing clusters and failures outside clusters, in time order. */
function failingMarks(row: MechanicRow): MechanicMark[] {
  return byTime([...row.marks.filter((m) => m.failures > 0), ...row.loose]);
}

/** Every failing cluster and failure outside clusters on the pull, in time order: the strips' ticks. */
export function failureTicks(model: TimelineModel): MechanicMark[] {
  return byTime(model.rows.flatMap(failingMarks));
}

export interface MechanicsOptions {
  open: boolean;
  sourcesOpen: boolean;
  durationMs: number;
  /** How many slices the activity strip has (the chart passes `densityBins` for its zoom). */
  bins: number;
}

/** The Mechanics channel's rows for this pull. */
export function layoutMechanics(
  model: TimelineModel,
  facts: ((id: string) => MechanicFacts) | undefined,
  options: MechanicsOptions,
): MechanicsLayout {
  const factsOf = (row: MechanicRow) => facts?.(row.mechanicId);
  const nameOf = (row: MechanicRow) => factsOf(row)?.name ?? row.name;

  let top = H_MECH_STRIP;
  const failing: FailingRow[] = [];
  for (const row of [...model.rows]
    .filter((r) => r.failures > 0)
    .sort((a, b) => b.failures - a.failures || nameOf(a).localeCompare(nameOf(b)))) {
    failing.push({ row, facts: factsOf(row), top, badges: failingMarks(row), most: mostLine(row) });
    top += H_MECH_ROW;
  }

  const rest = model.rows.filter((r) => r.failures === 0);
  const claimed = new Set<DispelMark>();
  const dispel: DispelRow[] = [];
  const clean: string[] = [];
  const sources: SourceRow[] = [];
  for (const row of rest) {
    const f = factsOf(row);
    if (f?.kind === "dispel") {
      const auras = new Set(f.abilityIds);
      const mine = model.dispels.filter((d) => !claimed.has(d) && auras.has(d.auraId));
      if (mine.length) {
        mine.forEach((d) => claimed.add(d));
        const name = nameOf(row);
        const spans = mine.map((d) => ({ start: d.appliedMs ?? d.tMs, end: d.tMs }));
        const rows = packByStart(spans, MAX_DISPEL_ROWS);
        const lines = mine
          .map((d, i) => ({
            startMs: spans[i]!.start,
            endMs: spans[i]!.end,
            row: rows[i]!,
            dispel: d,
            text: dispelLineText(name, d),
          }))
          .sort((a, b) => a.startMs - b.startMs || a.endMs - b.endMs);
        const waits = mine.filter((d) => d.appliedMs !== null).map((d) => d.tMs - d.appliedMs!);
        dispel.push({ row, facts: f, top: 0, height: dispelRowHeight(rowCount(rows)), lines, medianMs: median(waits) });
        continue;
      }
    }
    if (f?.kind === "unavoidable") {
      sources.push({ row, facts: f, top: 0, hits: row.marks.reduce((sum, m) => sum + m.hits, 0) });
      continue;
    }
    clean.push(nameOf(row));
  }
  dispel.sort((a, b) => b.lines.length - a.lines.length || nameOf(a.row).localeCompare(nameOf(b.row)));
  for (const d of dispel) {
    d.top = top;
    top += d.height;
  }
  let cleanLine: MechanicsLayout["clean"] = null;
  if (clean.length) {
    cleanLine = { top, names: clean.sort((a, b) => a.localeCompare(b)) };
    top += H_MECH_LINE;
  }
  let sourceLines: MechanicsLayout["sources"] = null;
  if (sources.length) {
    sourceLines = { top, rows: sources };
    top += H_MECH_LINE;
    sources.sort((a, b) => b.hits - a.hits || nameOf(a.row).localeCompare(nameOf(b.row)));
    if (options.sourcesOpen) {
      for (const s of sources) {
        s.top = top;
        top += H_MECH_SOURCE;
      }
    }
  }

  const ticks = failureTicks(model);
  return {
    open: options.open,
    sourcesOpen: options.sourcesOpen,
    height: options.open ? top : H_MECH_STRIP,
    failures: model.rows.reduce((sum, r) => sum + r.failures, 0),
    activity: activityBins(model, options.durationMs, options.bins),
    ticks,
    failing,
    dispel,
    clean: cleanLine,
    sources: sourceLines,
  };
}
