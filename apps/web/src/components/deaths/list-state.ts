// apps/web/src/components/deaths/list-state.ts
//
// What the reader opened on a pull's death list, so that coming back to it (Back, "All deaths", the tab) finds it as
// it was: the folded rows, the after-the-wipe group, and the death they opened, which takes the focus again. Kept for
// this visit only, per pull.

"use client";

import { useState } from "react";

export interface ListState {
  /** The folded rows that are open, by their first death's ref. */
  rows: ReadonlySet<string>;
  /** The after-the-wipe group; null follows "Include after the wipe". */
  after: boolean | null;
  /** The death last opened from the list. */
  opened: string | null;
}

const EMPTY: ListState = { rows: new Set(), after: null, opened: null };
const kept = new Map<string, ListState>();

export function listState(pull: string): ListState {
  return kept.get(pull) ?? EMPTY;
}

export function rememberOpened(pull: string, ref: string): void {
  kept.set(pull, { ...listState(pull), opened: ref });
}

export function forgetLists(): void {
  kept.clear();
}

export function useListState(pull: string) {
  const [state, setState] = useState(() => listState(pull));
  const change = (patch: (now: ListState) => Partial<ListState>) => {
    const next = { ...listState(pull), ...patch(listState(pull)) };
    kept.set(pull, next);
    setState(next);
  };
  return {
    rows: state.rows,
    after: state.after,
    toggleRow: (ref: string) =>
      change((now) => {
        const rows = new Set(now.rows);
        if (!rows.delete(ref)) rows.add(ref);
        return { rows };
      }),
    setAfter: (after: boolean) => change(() => ({ after })),
  };
}
