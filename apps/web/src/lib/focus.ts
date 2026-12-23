// apps/web/src/lib/focus.ts
//
// What the pull page is focused on lives in the URL, which is the source of truth: reload restores it and a copied
// link opens it. Five parameters:
//
//   ref     the selected evidence ref (the context panel shows it), e.g. ?ref=ev:H7z1fqDXjRTFnbtg:15:death:2
//   c       with a mechanic's ref, the 1-based cluster it opens at (a timeline marker sets it), e.g. &c=2; any change
//           of `ref` that doesn't give `c` drops it
//   t       the time: a zoomed window, fight-relative milliseconds "start-end", e.g. ?t=420341-430341, or one moment,
//           "ms", e.g. ?t=420341. Either is the playhead the replay and the timeline share (a window's is its start);
//           setting the playhead writes the moment, which replaces a window
//   full    "1" also shows what came after the death cutoff ("Include after the wipe")
//   follow  the focus player, a WCL actor ID, e.g. &follow=12: the player every page highlights and the replay follows
//
// The focus player a reader picks (`setFollow`: the header's picker, the replay's raid frames and floor) is also
// remembered in this browser, per report, since an actor ID names the same character on every pull of its report and
// nothing else: another report's IDs are other players, and a name alone can belong to two. A pull opened without
// `follow` takes the remembered one into its address (`useRememberedFocus`); a link's own `follow` wins and isn't
// remembered.
//
// Every change replaces the current history entry, so Back and Forward move between pages (a pull's tabs are pages:
// lib/pull-route.ts), never between selections on one page. Other query parameters are kept as they are.
//
// A change is a shallow replace (`window.history.replaceState`, which Next.js folds into its router and
// useSearchParams), not a router navigation, so a focus change never asks the server for the page again. Components read the focus
// through slices (`useFocusRef`, `useFocusCluster`, `useFocusFull`, `useFocusWindow`, `useIsFocusedRef`, `useFocusBaseSearch`), each a
// useSyncExternalStore over the URL that re-renders its component only when that slice changes: selecting a marker
// or a chip re-renders the timeline's selection, the two chips involved and the panel, not the whole pull page.
// `<FocusSync />`, mounted once by the pull page, tells the slices about URL changes Next.js makes itself (a Link to
// another pull, Back and Forward).

"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useSyncExternalStore } from "react";

import { parseRef, type ParsedRef } from "./refs";

export interface TimeWindow {
  startMs: number;
  endMs: number;
}

export interface Focus {
  ref: string | null;
  /** The focused mechanic's cluster (1-based); null without a ref. */
  c: number | null;
  /** The focused mechanic's failure outside clusters (1-based, its `failure_rows` number); null without a ref or with `c`. */
  f: number | null;
  t: TimeWindow | null;
  /** The playhead, fight ms: `t` as one moment, or a window's start; null without `t`. */
  playhead: number | null;
  full: boolean;
  /** The focus player (actor ID), or null. */
  follow: number | null;
}

export type FocusChange = Partial<Focus>;

/** A "start-end" window; null unless both are whole milliseconds with 0 <= start < end. */
export function parseWindow(text: string | null): TimeWindow | null {
  if (!text) return null;
  const match = /^(\d+)-(\d+)$/.exec(text.trim());
  if (!match) return null;
  const startMs = Number(match[1]);
  const endMs = Number(match[2]);
  if (!Number.isSafeInteger(startMs) || !Number.isSafeInteger(endMs) || endMs <= startMs) return null;
  return { startMs, endMs };
}

/** A cluster number; null unless it is a positive whole number written plainly ("2", not "02" or "2.0"). */
export function parseCluster(text: string | null): number | null {
  if (!text || !/^[1-9]\d*$/.test(text)) return null;
  const n = Number(text);
  return Number.isSafeInteger(n) ? n : null;
}

/** The playhead a `t` holds: one moment ("420341"), or a window's start; null otherwise. */
export function parsePlayhead(text: string | null): number | null {
  if (!text) return null;
  const trimmed = text.trim();
  if (/^\d+$/.test(trimmed)) {
    const ms = Number(trimmed);
    return Number.isSafeInteger(ms) ? ms : null;
  }
  return parseWindow(trimmed)?.startMs ?? null;
}

/** A followed actor ID; null unless a positive whole number written plainly. */
export function parseFollow(text: string | null): number | null {
  return parseCluster(text);
}

export function formatWindow(t: TimeWindow): string {
  return `${Math.round(t.startMs)}-${Math.round(t.endMs)}`;
}

/** The window of `spanMs` centred on `atMs`, never starting before 0 (Z zooms to 10 s around a marker). */
export function windowAround(atMs: number, spanMs = 10_000): TimeWindow {
  const startMs = Math.max(0, Math.round(atMs - spanMs / 2));
  return { startMs, endMs: startMs + spanMs };
}

/**
 * The focus a query string holds. A malformed `t` reads as no window and a malformed `c` as no cluster, as does a
 * `c` without a ref (and likewise `f`, which a `c` overrides); `ref` is kept as given.
 */
export function parseFocus(params: URLSearchParams): Focus {
  const raw = params.get("ref");
  const ref = raw && raw.trim() ? raw.trim() : null;
  return {
    ref,
    c: ref ? parseCluster(params.get("c")) : null,
    f: ref && !parseCluster(params.get("c")) ? parseCluster(params.get("f")) : null,
    t: parseWindow(params.get("t")),
    playhead: parsePlayhead(params.get("t")),
    full: params.get("full") === "1",
    follow: parseFollow(params.get("follow")),
  };
}

/**
 * The query string (without "?") after applying `change` to `current`; a null or false value removes its key. A
 * change that sets `ref` without `c` drops `c`, which belongs to the ref it was set with, and likewise `f`; `c`
 * and `f` exclude each other. `playhead` writes `t` as one moment (rounded ms) unless the change also gives `t`,
 * which wins.
 */
export function focusSearch(current: URLSearchParams, change: FocusChange): string {
  const next = new URLSearchParams(current);
  if ("ref" in change) {
    if (change.ref) next.set("ref", change.ref);
    else next.delete("ref");
  }
  const place = (key: "c" | "f") => {
    const n = change[key];
    if (n && Number.isSafeInteger(n) && n > 0 && next.has("ref")) next.set(key, String(n));
    else next.delete(key);
  };
  if ("c" in change || "f" in change || "ref" in change) {
    place("c");
    place("f");
  }
  if ("t" in change) {
    if (change.t) next.set("t", formatWindow(change.t));
    else next.delete("t");
  } else if ("playhead" in change) {
    const ms = change.playhead;
    if (ms !== null && ms !== undefined && Number.isFinite(ms)) next.set("t", String(Math.max(0, Math.round(ms))));
    else next.delete("t");
  }
  if ("full" in change) {
    if (change.full) next.set("full", "1");
    else next.delete("full");
  }
  if ("follow" in change) {
    const id = change.follow;
    if (id && Number.isSafeInteger(id) && id > 0) next.set("follow", String(id));
    else next.delete("follow");
  }
  return next.toString();
}

/** The href of `pathname` with `change` applied to the current focus. */
export function focusHref(pathname: string, current: URLSearchParams, change: FocusChange): string {
  const search = focusSearch(current, change);
  return search ? `${pathname}?${search}` : pathname;
}

// ---------------------------------------------------------------------------
// The URL as a store
// ---------------------------------------------------------------------------

const listeners = new Set<() => void>();

function notify() {
  listeners.forEach((listener) => listener());
}

/** Listen for any change of the URL's query (a focus change, Back and Forward); returns the unsubscribe. */
export function subscribeFocus(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("popstate", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("popstate", listener);
  };
}

/** The current query string without "?"; empty on the server, so client slices start empty and catch up. */
export function currentSearch(): string {
  return typeof window === "undefined" ? "" : window.location.search.replace(/^\?/, "");
}

/** A slice of the address's query: its component re-renders only when `select` returns a different primitive. */
export function useFocusSlice<T extends string | number | boolean | null>(select: (params: URLSearchParams) => T): T {
  return useSyncExternalStore(
    subscribeFocus,
    () => select(new URLSearchParams(currentSearch())),
    () => select(new URLSearchParams()),
  );
}

/**
 * Keeps the focus slices in step with URL changes Next.js makes (a Link to another pull, Back and Forward). Mount
 * it once where the focus is read; it renders nothing, and it is the only focus reader useSearchParams re-renders.
 */
export function FocusSync(): null {
  const search = useSearchParams().toString();
  useLayoutEffect(() => notify(), [search]);
  return null;
}

/** Put an href in place of the current entry (a focus change, or an evidence chip's), without a router navigation. */
export function replaceFocusHref(href: string): void {
  const next = new URL(href, window.location.href);
  if (next.pathname === window.location.pathname && next.search === window.location.search) return;
  window.history.replaceState(null, "", `${next.pathname}${next.search}${next.hash}`);
  notify();
}

/** Open an href as a new history entry without a router navigation (a pull's other tab). */
export function pushFocusHref(href: string): void {
  window.history.pushState(null, "", href);
  notify();
}

/** Apply a change to the current URL in place, adding no history entry. */
export function replaceFocus(change: FocusChange): void {
  replaceFocusHref(focusHref(window.location.pathname, new URLSearchParams(currentSearch()), change));
}

// ---------------------------------------------------------------------------
// The remembered focus player
// ---------------------------------------------------------------------------

export const FOCUS_STORAGE_KEY = "khadbot.focus.v1";
/** Reports remembered, newest last; the oldest goes when another is added. */
const REMEMBERED_REPORTS = 50;

/** The remembered picks as [report code, actor ID]; empty for anything unreadable. */
export function parseRemembered(raw: string | null): Array<[string, number]> {
  try {
    const value: unknown = JSON.parse(raw ?? "[]");
    if (!Array.isArray(value)) return [];
    return value.filter(
      (e): e is [string, number] => Array.isArray(e) && typeof e[0] === "string" && Number.isSafeInteger(e[1]) && e[1] > 0,
    );
  } catch {
    return [];
  }
}

function readRemembered(): Array<[string, number]> {
  try {
    return parseRemembered(window.localStorage.getItem(FOCUS_STORAGE_KEY));
  } catch {
    return [];
  }
}

/** The focus player picked earlier for a report, or null. */
export function rememberedFollow(code: string): number | null {
  return readRemembered().find(([c]) => c === code)?.[1] ?? null;
}

/** Remember a report's focus player; null forgets it. */
export function rememberFollow(code: string, actorId: number | null): void {
  const rest = readRemembered().filter(([c]) => c !== code);
  if (actorId) rest.push([code, actorId]);
  try {
    window.localStorage.setItem(FOCUS_STORAGE_KEY, JSON.stringify(rest.slice(-REMEMBERED_REPORTS)));
  } catch {
    // Storage refused: the pick still holds in the address.
  }
}

/** Put the report's remembered focus player in an address that names none. Mounted by the pull's frame. */
export function useRememberedFocus(code: string): void {
  const follow = useFocusFollow();
  useEffect(() => {
    if (parseFocus(new URLSearchParams(currentSearch())).follow !== null) return;
    const id = rememberedFollow(code);
    if (id !== null) replaceFocus({ follow: id });
  }, [code, follow]);
}

/** The report of the pull on screen, or null off a pull's pages. */
function reportOnScreen(): string | null {
  const code = /^\/r\/([^/]+)\/p\//.exec(window.location.pathname)?.[1];
  return code ? decodeURIComponent(code) : null;
}

// ---------------------------------------------------------------------------
// Slices
// ---------------------------------------------------------------------------

/** The selected ref (`?ref=`), or null. */
export function useFocusRef(): string | null {
  return useFocusSlice((p) => parseFocus(p).ref);
}

/** The focused mechanic's cluster (`?c=`, 1-based), or null. */
export function useFocusCluster(): number | null {
  return useFocusSlice((p) => parseFocus(p).c);
}

/** The focused mechanic's failure outside clusters (`?f=`, 1-based), or null. */
export function useFocusFailure(): number | null {
  return useFocusSlice((p) => parseFocus(p).f);
}

/** Whether `evidenceRef` is the selected ref; re-renders only when that answer changes. */
export function useIsFocusedRef(evidenceRef: string): boolean {
  return useFocusSlice((p) => parseFocus(p).ref === evidenceRef);
}

/** "Include after the wipe" (`?full=1`). */
export function useFocusFull(): boolean {
  return useFocusSlice((p) => parseFocus(p).full);
}

/** The zoomed window (`?t=`), or null. */
export function useFocusWindow(): TimeWindow | null {
  const text = useFocusSlice((p) => {
    const t = parseFocus(p).t;
    return t ? formatWindow(t) : null;
  });
  return useMemo(() => parseWindow(text), [text]);
}

/** The playhead (`?t=` as one moment, or a window's start), fight ms, or null. */
export function useFocusPlayhead(): number | null {
  return useFocusSlice((p) => parseFocus(p).playhead);
}

/** The focus player (`?follow=`, an actor ID), or null. */
export function useFocusFollow(): number | null {
  return useFocusSlice((p) => parseFocus(p).follow);
}

/** The query string without `ref`, `c`, `f` and `t`, which an evidence chip's href keeps. */
export function useFocusBaseSearch(): string {
  return useFocusSlice((p) => {
    p.delete("ref");
    p.delete("c");
    p.delete("f");
    p.delete("t");
    return p.toString();
  });
}

/** The query string a tab or rail link is drawn with: `follow` and `full`, never what changes as the page is used. */
export function useFocusCarried(): string {
  return useFocusSlice((p) => {
    const { follow, full } = parseFocus(p);
    return focusSearch(new URLSearchParams(), { follow, full });
  });
}

export interface FocusActions {
  /** Apply a change in place, adding no history entry. */
  setFocus: (change: FocusChange) => void;
  setRef: (ref: string | null) => void;
  /** Select a mechanic's ref at one of its clusters (1-based), in one replace. */
  setRefAtCluster: (ref: string, c: number) => void;
  /** Select a mechanic's ref at one of its failures outside clusters (1-based), in one replace. */
  setRefAtFailure: (ref: string, f: number) => void;
  setWindow: (t: TimeWindow | null) => void;
  /** Put the playhead at one moment (`?t=ms`), replacing a window; null clears `t`. */
  setPlayhead: (ms: number | null) => void;
  setFull: (full: boolean) => void;
  setFollow: (actorId: number | null) => void;
}

const ACTIONS: FocusActions = {
  setFocus: replaceFocus,
  setRef: (ref) => replaceFocus({ ref }),
  setRefAtCluster: (ref, c) => replaceFocus({ ref, c }),
  setRefAtFailure: (ref, f) => replaceFocus({ ref, f }),
  setWindow: (t) => replaceFocus({ t }),
  setPlayhead: (playhead) => replaceFocus({ playhead }),
  setFull: (full) => replaceFocus({ full }),
  setFollow: (follow) => {
    const code = reportOnScreen();
    if (code) rememberFollow(code, follow);
    replaceFocus({ follow });
  },
};

/** The focus setters: stable, and holding them never re-renders a component on a focus change. */
export function useFocusActions(): FocusActions {
  return ACTIONS;
}

export interface UseFocus extends Focus, FocusActions {
  /** The selected ref, parsed; null when there is none or it has no known shape. */
  parsedRef: ParsedRef | null;
  /** The href a change would lead to (the current page unless `pathname` is given), for links. */
  hrefFor: (change: FocusChange, pathname?: string) => string;
}

/** The whole focus and its setters. Re-renders on any focus change; prefer a slice where one is enough. */
export function useFocus(): UseFocus {
  const ref = useFocusRef();
  const c = useFocusCluster();
  const f = useFocusFailure();
  const t = useFocusWindow();
  const full = useFocusFull();
  const playhead = useFocusPlayhead();
  const follow = useFocusFollow();
  const parsedRef = useMemo(() => (ref ? parseRef(ref) : null), [ref]);
  const hrefFor = useCallback(
    (change: FocusChange, path?: string) =>
      focusHref(path ?? window.location.pathname, new URLSearchParams(currentSearch()), change),
    [],
  );
  return { ref, c, f, t, playhead, full, follow, parsedRef, hrefFor, ...ACTIONS };
}
