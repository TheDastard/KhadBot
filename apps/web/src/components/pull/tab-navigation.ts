// apps/web/src/components/pull/tab-navigation.ts
//
// Moving between a pull's tabs and to another pull. Tabs and rail rows are real links; these are what a plain click
// on one does.
//
// A tab change is `history.pushState`, which Next.js folds into its router (`usePathname` follows), not a router
// navigation: the route is one optional catch-all segment, so the server has nothing to add, and a navigation would
// wait for it, because `?t` differs almost every time (docs/decisions/web-pull.md, WEB-75). The playhead is written to
// the entry being left first, so both entries hold it and Back finds the tab as it was.
//
// A link's drawn `href` leaves out what changes while the page is used (`t`, the selected ref), so scrubbing re-renders
// no link. `freshenHref` writes the whole address into the element as the reader reaches for it (pointer down, focus),
// for the browser's own uses of it: open in a new tab, copy the link.

"use client";

import { useLayoutEffect, type FocusEvent, type PointerEvent } from "react";

import { currentSearch, pushFocusHref } from "@/lib/focus";
import { commitPlayhead, currentPlayhead } from "@/lib/playhead";
import { parsePullPath, pullSearch, pullTabPath, tabSearch, type PullTabId } from "@/lib/pull-route";

export const withSearch = (path: string, search: string) => (search ? `${path}?${search}` : path);

const params = () => new URLSearchParams(currentSearch());

/** Write the playhead into the current entry's `t`, so the entry holds what the page shows. */
export function settlePlayhead(): void {
  const ms = currentPlayhead();
  if (ms !== null) commitPlayhead(ms);
}

/** The path whose first render should start at the top: a tab opened by a click, not one Back returned to. */
let startAtTop: string | null = null;

/**
 * Open a tab of the pull on screen, or one subject's page on it, adding a history entry; `add` is what its address
 * holds besides what every tab keeps. Nothing happens on the page already shown.
 */
export function openTab(tab: PullTabId, add: Record<string, string> = {}, subject: string | null = null): void {
  const here = parsePullPath(window.location.pathname);
  if (!here) return;
  const path = pullTabPath(here.code, here.fight, tab, subject);
  if (path === window.location.pathname) return;
  settlePlayhead();
  startAtTop = path;
  const search = new URLSearchParams(tabSearch(params()));
  Object.entries(add).forEach(([key, value]) => search.set(key, value));
  pushFocusHref(withSearch(path, search.toString()));
}

/** Scroll to the top when `pathname` was opened by `openTab`. Back and Forward keep the browser's restored scroll. */
export function useStartAtTop(pathname: string): void {
  useLayoutEffect(() => {
    if (startAtTop === pathname) window.scrollTo(0, 0);
    startAtTop = null;
  }, [pathname]);
}

/** Link props that keep the element's own `href` whole while the reader reaches for it. */
export function freshenHref(href: () => string) {
  const write = (event: PointerEvent<HTMLAnchorElement> | FocusEvent<HTMLAnchorElement>) => {
    event.currentTarget.setAttribute("href", href());
  };
  return { onPointerDown: write, onFocus: write };
}

/** A tab's whole address now, for `freshenHref`. */
export function tabHrefNow(path: string): string {
  const now = params();
  const ms = currentPlayhead();
  // A zoomed window stays a window, as it does for the click.
  if (ms !== null && !now.get("t")?.includes("-")) now.set("t", String(Math.round(ms)));
  return withSearch(path, tabSearch(now));
}

/** Another pull's whole address now: its path, at the playhead when that pull lasts so long (lib/pull-route.ts). */
export function pullHrefNow(path: string, durationMs: number): string {
  return withSearch(path, pullSearch(params(), currentPlayhead(), durationMs));
}
