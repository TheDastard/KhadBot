// apps/web/src/components/mechanics/night-grid.tsx
//
// Tonight: one mechanic over every pull of the boss, a row per pull and a column per time it came up (grid-logic.ts).
// It is one tab stop: arrows move, Home and End go to a row's ends and with Ctrl to the corners. Enter, or a click, on
// this pull opens the moment in the pop-up replay; on another pull it opens that pull's page of the same mechanic at
// that time. The line under the grid says what the cell in focus, or under the pointer, holds.

"use client";

import Link from "next/link";
import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { openMoment } from "@/components/panel/open-request";
import { usePull } from "@/components/pull/pull-context";
import { withSearch } from "@/components/pull/tab-navigation";
import type { BossMechanicsData } from "@/components/summary/queries";
import { useFocusCarried, useFocusFollow } from "@/lib/focus";
import { pluralRounded } from "@/lib/format";
import { pullTabPath } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import {
  buildGrid,
  cellLabel,
  cellWord,
  moveIn,
  NOT_READY,
  type BossMechanic,
  type BossPull,
  type GridCell,
  type Place,
} from "./grid-logic";
import { type Mark } from "./logic";
import { MarkCell } from "./mark-cell";

/** Up to this many columns have room for words beside the marks. */
const WORDS = 6;
/** Up to this many, the grid leaves room for the cards beside it. */
export const BESIDE = 14;

const LEGEND: [Mark, string][] = [
  ["failed", "Failed, with how many failures"],
  ["clean", "Clean"],
  ["unresolved", "The pull ended before it was settled"],
  ["none", "Didn’t come up, or the pull had ended"],
];

function Legend({ cells, failuresOnly, mine }: { cells: GridCell[]; failuresOnly: boolean; mine: string | null }) {
  const has = (mark: Mark) => cells.some((c) => c.mark === mark && !c.afterWipe);
  return (
    <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1.5 p-0 text-xs text-mut" data-testid="grid-legend">
      {LEGEND.filter(([mark]) => has(mark)).map(([mark, text]) => (
        <li key={mark} className="inline-flex items-center gap-1.5">
          <MarkCell mark={mark} failures={1} /> {text}
        </li>
      ))}
      {cells.some((c) => c.afterWipe) ? (
        <li className="inline-flex items-center gap-1.5">
          <MarkCell mark="failed" failures={1} afterWipe /> After the wipe was decided, not counted
        </li>
      ) : null}
      {mine ? (
        <li className="inline-flex items-center gap-1.5">
          <MarkCell mark="failed" failures={1} mine /> {mine} failed it
        </li>
      ) : null}
      {failuresOnly ? <li>Empty: no failure logged. The log can&apos;t show a clean one.</li> : null}
    </ul>
  );
}

export function NightGrid({ night, mechanic, nameOf }: { night: BossMechanicsData; mechanic: BossMechanic; nameOf: (id: number) => string }) {
  const { code, fight } = usePull();
  const carried = useFocusCarried();
  const follow = useFocusFollow();
  const grid = useMemo(() => buildGrid(night, mechanic), [night, mechanic]);
  const table = useRef<HTMLTableElement>(null);
  const [at, setAt] = useState<Place>(() => ({ row: Math.max(0, night.pulls.findIndex((p) => p.fight === fight)), col: 0 }));
  const [focused, setFocused] = useState<string | null>(null);
  const [pointed, setPointed] = useState<string | null>(null);

  const words = grid.columns.length <= WORDS;
  const dense = grid.rows.length > 20;
  const failuresOnly = mechanic.basis === "failures_only";
  const cells = grid.rows.flatMap((r) => r.cells ?? []);
  const failedByMe = (cell: GridCell) =>
    follow !== null &&
    cell.times.some((o) => o.players.some((p) => p.actor_id === follow && p.failures + p.failures_after_wipe > 0));

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.altKey || event.metaKey || event.shiftKey) return;
    const to = moveIn(grid, at, event.key, event.ctrlKey);
    if (!to) return;
    event.preventDefault();
    table.current?.querySelector<HTMLElement>(`[data-place="${to.row}:${to.col}"]`)?.focus();
  };
  /** What makes an element the grid's cell at a place: its tab stop, and the line under the grid. */
  const place = (row: number, col: number, label: string) => ({
    "data-place": `${row}:${col}`,
    tabIndex: at.row === row && at.col === col ? 0 : -1,
    onFocus: () => {
      setAt({ row, col });
      setFocused(label);
    },
    onMouseEnter: () => setPointed(label),
  });
  const page = (pull: BossPull, tMs: number | null) => {
    const search = new URLSearchParams(carried);
    if (tMs !== null) search.set("t", String(tMs));
    return withSearch(pullTabPath(code, pull.fight, "mechanics", mechanic.mechanic_id), search.toString());
  };

  const cell = (pull: BossPull, row: number, i: number, c: GridCell): ReactNode => {
    const label = cellLabel(pull, grid.columns[i]!, c, nameOf);
    const mark = (
      <MarkCell
        mark={c.mark}
        failures={c.failures}
        afterWipe={c.afterWipe}
        mine={failedByMe(c)}
        words={words ? cellWord(c) : undefined}
        className={words && c.mark !== "none" ? "px-1.5" : undefined}
      />
    );
    const shown = c.times.find((o) => o.after_wipe === c.afterWipe && o.outcome === c.mark) ?? c.times[0];
    const frame = cn("px-[3px] text-center align-middle", dense ? "h-6" : "h-[26px]");
    const press = "inline-flex cursor-pointer rounded-sm align-middle";
    if (!shown) {
      return (
        <td key={i} role="gridcell" aria-label={label} className={frame} {...place(row, i + 1, label)}>
          {mark}
        </td>
      );
    }
    return (
      <td key={i} role="gridcell" className={frame}>
        {pull.fight === fight ? (
          <button
            type="button"
            aria-label={label}
            className={press}
            onClick={() => openMoment({ tMs: shown.t_ms, ref: shown.ref, caption: label })}
            {...place(row, i + 1, label)}
          >
            {mark}
          </button>
        ) : (
          <Link
            href={page(pull, shown.t_ms)}
            prefetch={false}
            aria-label={`${label}. Opens ${pull.label}`}
            className={press}
            {...place(row, i + 1, label)}
          >
            {mark}
          </Link>
        )}
      </td>
    );
  };

  return (
    <div className="flex min-w-0 flex-col gap-2.5" data-testid="night-grid" data-columns={grid.columns.length}>
      <div className="relative overflow-x-auto pb-1" onMouseLeave={() => setPointed(null)}>
        <table
          ref={table}
          role="grid"
          aria-label={`${mechanic.name} on every pull`}
          data-keep-clear="chart"
          onKeyDown={onKeyDown}
          className="border-collapse text-xs"
        >
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-[1] bg-s1 pr-2 text-left font-semibold text-mut">
                Pull
              </th>
              {grid.columns.map((c) => (
                <th key={c.label} scope="col" className="px-[3px] pb-1 text-center font-mono font-normal whitespace-nowrap text-mut">
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.rows.map(({ pull, cells: row }, r) => {
              const here = pull.fight === fight;
              const label = `${pull.label}, ${pull.outcome}${here ? ", this pull" : ""}`;
              return (
                <tr key={pull.fight} data-fight={pull.fight} data-state={pull.state} aria-current={here || undefined} className={cn(here && "bg-s2")}>
                  <th
                    scope="row"
                    className={cn(
                      "sticky left-0 z-[1] w-14 pr-2 pl-1.5 text-left font-mono font-semibold whitespace-nowrap",
                      here ? "bg-s2 shadow-[inset_3px_0_0_var(--acc)]" : "bg-s1",
                    )}
                  >
                    <Link
                      href={page(pull, null)}
                      prefetch={false}
                      aria-label={label}
                      aria-current={here ? "page" : undefined}
                      className={cn("inline-block min-w-6 no-underline hover:underline", here ? "text-ink" : "text-mut")}
                      {...place(r, 0, label)}
                    >
                      {pull.label}
                    </Link>
                  </th>
                  {row === null ? (
                    <td
                      role="gridcell"
                      colSpan={grid.columns.length}
                      className={cn("px-[3px]", dense ? "h-6" : "h-[26px]")}
                      {...place(r, 1, `${pull.label}: ${NOT_READY[pull.state as keyof typeof NOT_READY]}`)}
                    >
                      <span className="block rounded-sm border border-dotted border-mut px-1.5 text-left text-mut">
                        {NOT_READY[pull.state as keyof typeof NOT_READY]}
                      </span>
                    </td>
                  ) : (
                    row.map((c, i) => cell(pull, r, i, c))
                  )}
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="border-t border-line text-mut">
              <th scope="row" className="sticky left-0 z-[1] bg-s1 pt-1.5 pr-2 text-left font-normal">
                Wipes
              </th>
              {grid.foot.map((f, i) => (
                <td
                  key={i}
                  className="px-[3px] pt-1.5 text-center font-mono text-[11px] whitespace-nowrap"
                  title={`${pluralRounded(f.failed, "wipe")} failed it, of ${f.reached} that ${
                    grid.sliceMs ? "got that far" : "settled it"
                  }`}
                >
                  {f.reached === 0 ? "–" : words ? `${f.failed} of ${f.reached}` : `${f.failed}/${f.reached}`}
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="m-0 min-h-5 text-[13px]" data-testid="grid-detail">
        {pointed ?? focused ?? <span className="text-mut">Point at a cell, or move with the arrow keys, for who and when.</span>}
      </p>
      <Legend cells={cells} failuresOnly={failuresOnly} mine={cells.some(failedByMe) && follow !== null ? nameOf(follow) : null} />
    </div>
  );
}
