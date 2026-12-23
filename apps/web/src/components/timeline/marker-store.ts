// apps/web/src/components/timeline/marker-store.ts
//
// The chart's marker state, shared by every channel's markers: which marker is selected, which has keyboard focus and
// is the tab stop, which the tooltip is for, and which the selection links to. A long pull has about a thousand
// markers, so each marker reads its own answer from this small store (`useMarkerFlags`) and re-renders only when it
// changes; a selection or a keyboard step doesn't re-render the others.

"use client";

import { useSyncExternalStore } from "react";

import type { Marker } from "./markers";

export interface MarkerUi {
  /** The selected evidence ref (a mechanic's clusters share theirs). */
  selectedRef: string | null;
  /** The marker with keyboard focus (or last focused), the tab stop when set. */
  activeId: string | null;
  /** The tab stop while nothing has been focused: the selected marker, else the first. */
  defaultTabId: string | null;
  /** The marker the tooltip is for, and the element it is anchored to. */
  tip: { id: string; anchor: HTMLElement } | null;
  /** The ids the selection links to, or null when nothing dims. */
  linked: Set<string> | null;
}

export class MarkerUiStore {
  private state: MarkerUi = { selectedRef: null, activeId: null, defaultTabId: null, tip: null, linked: null };
  private listeners = new Set<() => void>();

  get = (): MarkerUi => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  set(patch: Partial<MarkerUi>) {
    const next = { ...this.state, ...patch };
    const s = this.state;
    if (
      next.selectedRef === s.selectedRef &&
      next.activeId === s.activeId &&
      next.defaultTabId === s.defaultTabId &&
      next.tip === s.tip &&
      next.linked === s.linked
    )
      return;
    this.state = next;
    this.listeners.forEach((listener) => listener());
  }
}

export const SELECTED = 1;
export const TABBABLE = 2;
export const ACTIVE = 4;
export const LINKED = 8;

/** A marker's flags (selected, tab stop, focused, linked) as one number, so it re-renders only when one changes. */
export function useMarkerFlags(store: MarkerUiStore, m: Marker): number {
  return useSyncExternalStore(store.subscribe, () => flagsOf(store.get(), m), () => 0);
}

function flagsOf(ui: MarkerUi, m: Marker): number {
  return (
    (m.ref === ui.selectedRef ? SELECTED : 0) |
    ((ui.activeId ?? ui.defaultTabId) === m.id ? TABBABLE : 0) |
    (ui.activeId === m.id ? ACTIVE : 0) |
    (ui.linked?.has(m.id) ? LINKED : 0)
  );
}

/** Dims every `data-dim` element under a group with `data-linking` that isn't flagged `data-linked`. */
export const DIM_UNLINKED = "[&[data-linking]_[data-dim]:not([data-linked])]:opacity-20";

/** What a marker does, shared by every marker and stable for the chart's life. */
export interface MarkerActions {
  store: MarkerUiStore;
  /** A press opens a window on the marker's moment, rather than selecting the marker. */
  opensWindow: boolean;
  select: (m: Marker) => void;
  focus: (m: Marker, el: HTMLElement) => void;
  blur: (m: Marker) => void;
  hover: (m: Marker, el: HTMLElement) => void;
  leave: (m: Marker) => void;
}
