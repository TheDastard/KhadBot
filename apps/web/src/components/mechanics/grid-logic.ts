// apps/web/src/components/mechanics/grid-logic.ts
//
// The night's grid for one mechanic, apart from React: a row per pull, a column per time it came up.
//
// Where the log records only failures, "the 2nd" is only the 2nd time somebody got it wrong, so numbered columns would
// line up different moments of different pulls. There, and past MAX_COLUMNS, a column is a slice of the fight instead.
//
// A pull that isn't worked out has no cells at all, so nothing can draw it as clean.

import { ordinal } from "@/components/pull/logic";
import type { BossMechanicsData } from "@/components/summary/queries";
import { formatClock, formatClockTenths, pluralRounded, pluralWord, sum } from "@/lib/format";

import { failuresBefore, lateCasts, type Mark } from "./logic";

export type BossMechanic = BossMechanicsData["mechanics"][number];
export type BossTime = BossMechanic["occurrences"][number];
export type BossPull = BossMechanicsData["pulls"][number];

export const MAX_COLUMNS = 24;
const SLICES_MS = [15_000, 30_000, 60_000];

export interface GridColumn {
  /** "2nd", or the slice's start ("0:30"). */
  label: string;
  /** "2nd time", or "0:30 to 1:00". */
  name: string;
  fromMs: number | null;
}

export interface GridCell {
  mark: Mark;
  /** Before the pull was decided, or after it in a cell that has only those. */
  failures: number;
  afterWipe: boolean;
  /** Everything in it, in time order: none for "it didn't come up". */
  times: BossTime[];
  /** The slice starts after the pull ended. */
  over: boolean;
}

export interface GridRow {
  pull: BossPull;
  /** Null when the pull isn't worked out under the current rules. */
  cells: GridCell[] | null;
}

export interface NightGrid {
  sliceMs: number | null;
  columns: GridColumn[];
  rows: GridRow[];
  /** Per column, of the wipes: how many failed it, over how many got that far. */
  foot: { failed: number; reached: number }[];
}

const NOTHING = { failures: 0, afterWipe: false, times: [], over: false };

function cellOf(times: BossTime[], failuresOnly: boolean, over: boolean): GridCell {
  if (times.length === 0) return { ...NOTHING, mark: failuresOnly && !over ? "blank" : "none", over };
  // What came after the wipe never decides a cell that has something from before it.
  const before = times.filter((o) => !o.after_wipe);
  const counted = before.length > 0 ? before : times;
  const has = (outcome: BossTime["outcome"]) => counted.some((o) => o.outcome === outcome);
  const mark = has("failed") ? "failed" : has("clean") ? "clean" : "unresolved";
  const failures = sum(counted.map((o) => (before.length > 0 ? failuresBefore(o) : o.failures)));
  return { mark, failures, afterWipe: before.length === 0, times, over: false };
}

export function buildGrid(night: BossMechanicsData, mechanic: BossMechanic): NightGrid {
  const ready = night.pulls.filter((p) => p.state === "ready");
  const failuresOnly = mechanic.basis === "failures_only";
  const most = Math.max(0, ...mechanic.occurrences.map((o) => o.n));
  const longest = Math.max(0, ...ready.map((p) => p.duration_ms));
  const sliceMs =
    failuresOnly || most > MAX_COLUMNS
      ? (SLICES_MS.find((ms) => Math.ceil(longest / ms) <= MAX_COLUMNS) ?? SLICES_MS.at(-1)!)
      : null;
  // One column at least, so a night with nothing worked out still has a row that says so for each pull.
  const columns: GridColumn[] = Array.from({ length: Math.max(1, sliceMs ? Math.ceil(longest / sliceMs) : most) }, (_, i) => {
    if (sliceMs === null) return { label: ordinal(i + 1), name: `${ordinal(i + 1)} time`, fromMs: null };
    const fromMs = i * sliceMs;
    return { label: formatClock(fromMs), name: `${formatClock(fromMs)} to ${formatClock(fromMs + sliceMs)}`, fromMs };
  });
  const rows = night.pulls.map((pull): GridRow => {
    if (pull.state !== "ready") return { pull, cells: null };
    const mine = mechanic.occurrences.filter((o) => o.fight === pull.fight);
    return {
      pull,
      cells: columns.map(({ fromMs }, i) => {
        const times = mine.filter((o) => (fromMs === null ? o.n === i + 1 : Math.floor(o.t_ms / sliceMs!) === i));
        return cellOf(times, failuresOnly, fromMs !== null && fromMs >= pull.duration_ms);
      }),
    };
  });
  const wipes = rows.filter((r) => r.cells !== null && r.pull.outcome === "wipe");
  const foot = columns.map(({ fromMs }, i) => {
    const cells = wipes.map((r) => ({ pull: r.pull, cell: r.cells![i]! }));
    return {
      failed: cells.filter(({ cell }) => cell.mark === "failed" && !cell.afterWipe).length,
      reached: cells.filter(({ pull, cell }) =>
        fromMs === null
          ? !cell.afterWipe && (cell.mark === "failed" || cell.mark === "clean")
          : fromMs < (pull.decided_ms ?? pull.duration_ms),
      ).length,
    };
  });
  return { sliceMs, columns, rows, foot };
}

// ---------------------------------------------------------------------------
// In words
// ---------------------------------------------------------------------------

export const NOT_READY: Record<Exclude<BossPull["state"], "ready">, string> = {
  pending: "Not worked out yet",
  stale: "Out of date",
};

const NAMES = 6;

/** "Kouw, Wilmer 2 and 3 more": who one time was charged to. */
function whoFailed(times: readonly BossTime[], nameOf: (id: number) => string, afterWipe: boolean): string {
  const by = new Map<number, number>();
  for (const p of times.flatMap((o) => o.players)) {
    const n = afterWipe ? p.failures_after_wipe : p.failures;
    if (n > 0) by.set(p.actor_id, (by.get(p.actor_id) ?? 0) + n);
  }
  const names = [...by].sort((a, b) => b[1] - a[1]).map(([id, n]) => (n > 1 ? `${nameOf(id)} ${n}` : nameOf(id)));
  if (names.length === 0) return "";
  if (names.length <= NAMES) return names.join(", ");
  return `${names.slice(0, NAMES).join(", ")} and ${names.length - NAMES} more`;
}

/** What a cell shows, whole: "P12, 2nd time, 1:50.8: failed, 2 of 24 casts finished". */
export function cellLabel(pull: BossPull, column: GridColumn, cell: GridCell, nameOf: (id: number) => string): string {
  const [first] = cell.times;
  const at = first ? `, ${cell.times.map((o) => formatClockTenths(o.t_ms)).join(", ")}` : "";
  const words = () => {
    if (cell.over) return "the pull had ended";
    if (cell.mark === "none") return "didn't come up";
    if (cell.mark === "blank") return "no failure logged";
    if (cell.mark === "clean") return "clean";
    if (cell.mark === "unresolved") return "the pull ended before it was settled";
    const casts = first && cell.times.length === 1 && first.started !== null ? first : null;
    if (casts) {
      return `failed, ${cell.failures} finished of ${pluralRounded(casts.started!, "cast")}${lateCasts(casts, cell.failures)}`;
    }
    const who = whoFailed(cell.times, nameOf, cell.afterWipe);
    return `failed, ${pluralRounded(cell.failures, "failure")}${who ? `: ${who}` : ""}`;
  };
  return `${pull.label}, ${column.name}${at}: ${words()}${cell.afterWipe ? " (after the pull was decided, not counted)" : ""}`;
}

/** The word beside a cell's mark, where the grid has the room. `cellLabel` holds the same words, for voice control. */
export function cellWord(cell: GridCell): string | undefined {
  if (cell.mark === "failed") {
    return cell.times.some((o) => o.started !== null) ? "finished" : pluralWord(cell.failures, "failure");
  }
  if (cell.mark === "clean") return "clean";
  return cell.mark === "unresolved" ? "not settled" : undefined;
}

// ---------------------------------------------------------------------------
// Moving through it
// ---------------------------------------------------------------------------

/** A place in the grid: column 0 is the pull itself. */
export interface Place {
  row: number;
  col: number;
}

/** Where a key moves from `at`; null when the key isn't the grid's. */
export function moveIn(grid: Pick<NightGrid, "rows" | "columns">, at: Place, key: string, ctrl: boolean): Place | null {
  const last = { row: grid.rows.length - 1, col: grid.columns.length };
  // A pull that isn't worked out is one cell across.
  const endOf = (row: number) => (grid.rows[row]!.cells === null ? Math.min(1, last.col) : last.col);
  const clamp = (row: number, col: number) => {
    const r = Math.min(last.row, Math.max(0, row));
    return { row: r, col: Math.min(endOf(r), Math.max(0, col)) };
  };
  switch (key) {
    case "ArrowLeft":
      return clamp(at.row, at.col - 1);
    case "ArrowRight":
      return clamp(at.row, at.col + 1);
    case "ArrowUp":
      return clamp(at.row - 1, at.col);
    case "ArrowDown":
      return clamp(at.row + 1, at.col);
    case "Home":
      return clamp(ctrl ? 0 : at.row, 0);
    case "End":
      return clamp(ctrl ? last.row : at.row, last.col);
    default:
      return null;
  }
}
