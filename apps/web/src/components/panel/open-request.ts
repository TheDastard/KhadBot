// apps/web/src/components/panel/open-request.ts
//
// The one store of what the detail window shows (trail.ts holds the rules), and every way the app opens it:
//
//   openMoment(moment)       a time was pressed (components/shared/time-link.tsx): the window opens on Replay at that
//                            moment, movable, and the page's playhead moves there once. On the Replay tab it moves the
//                            page's replay instead and selects the record quietly. A marker of a fixed timeline
//                            slice (components/timeline/slice/slice.tsx) opens it too;
//   openEvidence(ref, c, f)  opens the window on the record, as the inspector unless asked otherwise;
//   selectQuietly(ref, c, f) sets `?ref` (and `?c` or `?f`); the window stays closed for that ref, unless it is already
//                            open, when it simply shows the new ref. The replay selects this way (WEB-63);
//   a chip or a marker       only sets the URL's `?ref`; `watchPresses` tells the store it was pressed, since a chip
//                            for the ref already on screen changes nothing else.
//
// The URL stays the source of truth for the record: every read of the store first folds in the address as it is now
// (`sync`), so a ref changed by a chip, Back, a tab or another pull is never seen beside an older window. The view,
// the form and the list are never in the URL: a reload with `?ref` opens the record as a chip would.
//
// A time keeps its own moment. Selecting a ref otherwise moves the playhead to the record's time (replay/
// use-selection.ts); `takeAskedTime` tells it that a time link just set both.

"use client";

import { useSyncExternalStore } from "react";

import { currentSearch, parseFocus, replaceFocus, subscribeFocus, type FocusChange } from "@/lib/focus";
import { parseVisit } from "@/components/timeline/visit";
import { commitPlayhead } from "@/lib/playhead";
import { parsePullPath } from "@/lib/pull-route";
import { parseRef, pullPagePath } from "@/lib/refs";

import { CLOSED, reduceWindow, shownEntry, type RecordPlace, type TrailEntry, type WindowEvent, type WindowMode, type WindowState, type WindowView } from "./trail";
import { CHIP_OPENS, formFor } from "./window-settings";

let state: WindowState = CLOSED;
/** The control last pressed on the page, while its click is handled. */
let pressed: HTMLElement | null = null;
/** What closing the window gives focus back to, and what it opens clear of. */
let opener: HTMLElement | null = null;
/** Whether closing the window gives focus back to what opened it; not when the timeline takes it. */
let givesFocusBack = true;
/** The place a time link just selected, until the selection has seen it. */
let asked: string | null = null;
const listeners = new Set<() => void>();

const FRAME = "[data-detail-window]";
/** Where a marker is a time, not a chip: it calls `openMoment` itself (components/timeline/slice/slice-chart.tsx). */
const TIMES = "[data-slot='timeline-slice']";

function notify() {
  listeners.forEach((l) => l());
}

const placeKey = (p: RecordPlace) => `${p.ref}|${p.c ?? ""}|${p.f ?? ""}`;

function urlPlace(): RecordPlace {
  const { ref, c, f } = parseFocus(new URLSearchParams(currentSearch()));
  return { ref, c, f };
}

/** Keep the control that opened the window, or put another place in it, for focus and placement. */
function rememberOpener(before: WindowState, after: WindowState) {
  const entry = shownEntry(after);
  if (!entry || entry === shownEntry(before)) return;
  givesFocusBack = true;
  const active = document.activeElement;
  const from = pressed ?? (active instanceof HTMLElement && active !== document.body ? active : null);
  if (from && !from.closest(FRAME)) opener = from;
  else if (!shownEntry(before)) opener = null;
}

function apply(event: WindowEvent): boolean {
  const next = reduceWindow(state, event);
  if (next === state) return false;
  rememberOpener(state, next);
  state = next;
  return true;
}

/** Fold the address as it is now into the state. */
function sync(): WindowState {
  const at = parsePullPath(window.location.pathname);
  const place = urlPlace();
  apply({
    type: "url",
    pull: at ? pullPagePath(at.code, at.fight) : null,
    onReplay: at?.tab === "replay",
    visiting: at?.tab === "replay" && parseVisit(new URLSearchParams(currentSearch())) !== null,
    opensAs: formFor(CHIP_OPENS, place.ref ? (parseRef(place.ref)?.kind ?? null) : null, !!pressed?.hasAttribute("data-marker")),
    ...place,
  });
  return state;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const off = subscribeFocus(listener);
  return () => {
    listeners.delete(listener);
    off();
  };
}

/** `ref` at a mechanic's cluster `c` or its failure outside clusters `f` (1-based; neither when absent). */
function focusAt({ ref, c, f }: RecordPlace): FocusChange {
  if (c && c > 0) return { ref, c };
  if (f && f > 0) return { ref, f };
  return { ref };
}

// ---------------------------------------------------------------------------
// Opening
// ---------------------------------------------------------------------------

/** A moment a time names: when, and the record it belongs to when it has one. */
export interface Moment {
  tMs: number;
  ref?: string | null;
  cluster?: number | null;
  failure?: number | null;
  /** What happens then, in a sentence; else the replay words it from the record. */
  caption?: string | null;
}

export function openMoment({ tMs, ref = null, cluster = null, failure = null, caption = null }: Moment): void {
  sync();
  const place: RecordPlace = { ref, c: cluster, f: cluster ? null : failure };
  asked = ref !== null && placeKey(place) !== placeKey(urlPlace()) ? placeKey(place) : null;
  const { onReplay } = state;
  apply({ type: "moment", ...place, tMs, caption });
  // On the Replay tab a time without a record moves the playhead and leaves the selection.
  if (ref !== null || !onReplay) replaceFocus(focusAt(place));
  commitPlayhead(tMs);
  notify();
}

/**
 * Select `ref` (at cluster `c` or failure `f`) and open the window on it as `mode` (the inspector unless asked
 * otherwise).
 */
export function openEvidence(ref: string, c: number | null = null, f: number | null = null, mode: WindowMode = "inspector"): void {
  sync();
  const place: RecordPlace = { ref, c, f: c ? null : f };
  apply({ type: "evidence", mode, ...place });
  replaceFocus(focusAt(place));
  notify();
}

/** Select `ref` (at cluster `c` or failure `f`) without opening the window; an open window just follows it. */
export function selectQuietly(ref: string, c: number | null = null, f: number | null = null): void {
  sync();
  apply({ type: "quiet", ref });
  replaceFocus(focusAt({ ref, c, f }));
  notify();
}

// ---------------------------------------------------------------------------
// Inside the window
// ---------------------------------------------------------------------------

export function closeWindow(): void {
  apply({ type: "close" });
  replaceFocus({ ref: null });
  notify();
}

/** Close the window with its record still selected: the timeline shows it, and takes focus. */
export function closeWindowHolding(): void {
  if (!apply({ type: "hold" })) return;
  givesFocusBack = false;
  notify();
}

/** Show the entry on screen in its other view. */
export function showView(view: WindowView): void {
  if (apply({ type: "view", view })) notify();
}

export function setWindowMode(mode: WindowMode): void {
  if (apply({ type: "mode", mode })) notify();
}

/** The window's own Back and Forward: the entry's record in the URL, at its moment when a time named it. */
export function stepWindow(by: -1 | 1): void {
  sync();
  if (!apply({ type: "step", by })) return;
  const entry = shownEntry(state)!;
  const moved = placeKey(entry) !== placeKey(urlPlace());
  asked = entry.tMs !== null && moved ? placeKey(entry) : null;
  // The same record from one of its moments: no time in the URL sends the playhead back to the record's own.
  replaceFocus(entry.tMs === null && !moved ? { ...focusAt(entry), t: null } : focusAt(entry));
  if (entry.tMs !== null) commitPlayhead(entry.tMs);
  notify();
}

/** The window left the page with the pull's frame. */
export function leaveWindow(): void {
  apply({ type: "leave" });
  opener = null;
}

// ---------------------------------------------------------------------------
// Reading
// ---------------------------------------------------------------------------

/** What the window shows, in step with the address. */
export function useWindowState(): WindowState {
  return useSyncExternalStore(subscribe, sync, () => CLOSED);
}

/** What the window shows, outside React. */
export function windowState(): WindowState {
  return sync();
}

export function currentEntry(): TrailEntry | null {
  return shownEntry(sync());
}

/** The control on the page that opened the window or last changed what it shows, while it is still there. */
export function windowOpener(): HTMLElement | null {
  return opener;
}

/** Whether focus goes back to the opener when the window closes. */
export function windowGivesFocusBack(): boolean {
  return givesFocusBack;
}

/** Whether a time link just selected this place, so its moment stands; asked once. */
export function takeAskedTime(ref: string | null, c: number | null, f: number | null): boolean {
  const mine = asked !== null && asked === placeKey({ ref, c, f });
  asked = null;
  return mine;
}

/** Watch the page for presses that open the window; returns the stop. */
export function watchPresses(): () => void {
  const onPress = (event: MouseEvent) => {
    pressed = event.target instanceof Element ? event.target.closest<HTMLElement>("a, button") : null;
  };
  // On the window, after every handler has run: the URL already names what was pressed.
  const onPressed = (event: MouseEvent) => {
    const plain = event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
    if (plain && pressed?.matches("a[data-ref], [data-marker]") && !pressed.closest(TIMES)) {
      const { ref } = urlPlace();
      // A chip for another pull is still on its way there.
      if (ref !== null && (pressed.dataset.ref ?? ref) === ref) {
        const changed = state !== sync();
        if (apply({ type: "chip", ref }) || changed) notify();
      }
    }
    pressed = null;
  };
  window.addEventListener("click", onPress, true);
  window.addEventListener("click", onPressed);
  return () => {
    window.removeEventListener("click", onPress, true);
    window.removeEventListener("click", onPressed);
    pressed = null;
  };
}

/** Reset the module state (tests only). */
export function resetOpenRequestForTests(): void {
  state = CLOSED;
  pressed = null;
  opener = null;
  givesFocusBack = true;
  asked = null;
}
