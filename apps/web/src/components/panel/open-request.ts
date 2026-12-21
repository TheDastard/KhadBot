// apps/web/src/components/panel/open-request.ts
//
// How a view outside the detail window selects a ref without opening the window, and opens it later on purpose. The
// replay selects quietly: a moment row, previous and next, and a mark on the floor set `?ref` (so the timeline, the
// chips and a copied link agree on the selection) while the window stays closed and the replay's Moments card shows
// the selection. Its "Open evidence" then opens the window as the non-modal inspector, so the replay stays live
// beside the record.
//
//   selectQuietly(ref, c, f)  sets `?ref` (and `?c` or `?f`); the window stays closed for that ref, unless it is
//                             already open, when it simply shows the new ref;
//   openEvidence(ref, c, f)   sets `?ref` (and `?c` or `?f`) and opens the window for it, as the inspector.
//
// The hold belongs to the one ref it was made for: any other ref opens the window as before (a chip, a timeline
// marker), and closing the window clears it. A reload with `?ref` opens the window as always. Module state, read by
// the context panel through `useHeldRef` and `useOpenRequest`.

"use client";

import { useSyncExternalStore } from "react";

import { currentSearch, parseFocus, replaceFocus, type FocusChange } from "@/lib/focus";

import type { WindowMode } from "./context-panel";

export interface OpenRequest {
  mode: WindowMode;
  /** Changes with every request, so the same mode asked twice is seen twice. */
  id: number;
}

let held: string | null = null;
let request: OpenRequest | null = null;
let nextId = 1;
const listeners = new Set<() => void>();

function notify() {
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function focusRef(): string | null {
  return parseFocus(new URLSearchParams(currentSearch())).ref;
}

/** Whether the window shows something now: a ref is set and it isn't held closed. */
function windowOpen(): boolean {
  const ref = focusRef();
  return ref !== null && ref !== held;
}

/** `ref` at a mechanic's cluster `c` or its failure outside clusters `f` (1-based; neither when absent). */
function focusAt(ref: string, c: number | null, f: number | null): FocusChange {
  if (c && c > 0) return { ref, c };
  if (f && f > 0) return { ref, f };
  return { ref };
}

/** Select `ref` (at cluster `c` or failure `f`) without opening the window; an open window just follows it. */
export function selectQuietly(ref: string, c: number | null = null, f: number | null = null): void {
  if (!windowOpen()) {
    held = ref;
    notify();
  }
  replaceFocus(focusAt(ref, c, f));
}

/**
 * Select `ref` (at cluster `c` or failure `f`) and open the window on it as `mode` (the inspector unless asked
 * otherwise).
 */
export function openEvidence(
  ref: string,
  c: number | null = null,
  f: number | null = null,
  mode: WindowMode = "inspector",
): void {
  held = null;
  request = { mode, id: nextId++ };
  notify();
  replaceFocus(focusAt(ref, c, f));
}

/** Forget a hold (the window closed, or the ref it was for is no longer selected). */
export function releaseHold(): void {
  if (held === null) return;
  held = null;
  notify();
}

/** The mode request has been acted on. */
export function clearOpenRequest(): void {
  if (request === null) return;
  request = null;
  notify();
}

/** The ref the window stays closed for, or null. */
export function useHeldRef(): string | null {
  return useSyncExternalStore(subscribe, () => held, () => null);
}

/** The latest request to open the window in a mode, until the window acts on it. */
export function useOpenRequest(): OpenRequest | null {
  return useSyncExternalStore(subscribe, () => request, () => null);
}

/** Reset the module state (tests only). */
export function resetOpenRequestForTests(): void {
  held = null;
  request = null;
}
