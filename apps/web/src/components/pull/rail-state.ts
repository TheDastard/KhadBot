// apps/web/src/components/pull/rail-state.ts
//
// Whether the pull rail is collapsed to its 52 px strip, remembered per browser in localStorage like the theme
// (lib/theme.ts): a layout preference, so it never goes in the URL and a shared link opens however the reader left
// their own rail. useRailCollapsed() reads and sets it; useRailShortcut() toggles it on "[" anywhere on the page
// except while typing, with a modifier held, or from inside a dialog (the detail window) or a menu.

"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";

export const RAIL_STORAGE_KEY = "khadbot-pull-rail";
/** The key that toggles the rail. */
export const RAIL_SHORTCUT = "[";

const listeners = new Set<() => void>();
// Where the choice lives when localStorage refuses (a private window): this page keeps it until it closes.
let memoryCollapsed = false;
let storageRefused = false;

function readCollapsed(): boolean {
  if (!storageRefused) {
    try {
      return window.localStorage.getItem(RAIL_STORAGE_KEY) === "collapsed";
    } catch {
      storageRefused = true;
    }
  }
  return memoryCollapsed;
}

function writeCollapsed(collapsed: boolean) {
  memoryCollapsed = collapsed;
  if (!storageRefused) {
    try {
      window.localStorage.setItem(RAIL_STORAGE_KEY, collapsed ? "collapsed" : "open");
    } catch {
      storageRefused = true;
    }
  }
  listeners.forEach((listener) => listener());
}

function onStorage(event: StorageEvent) {
  if (event.key === RAIL_STORAGE_KEY || event.key === null) listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", onStorage);
  };
}

/** Below this window width the rail is held folded: open, it would leave the page a column too narrow to read. */
const NARROW = "(max-width: 767px)";

function subscribeNarrow(listener: () => void): () => void {
  if (typeof window.matchMedia !== "function") return () => {};
  const mq = window.matchMedia(NARROW);
  mq.addEventListener("change", listener);
  return () => mq.removeEventListener("change", listener);
}

/** Whether the window is too narrow for the open rail; false on the server. */
export function useNarrowWindow(): boolean {
  return useSyncExternalStore(
    subscribeNarrow,
    () => typeof window.matchMedia === "function" && window.matchMedia(NARROW).matches,
    () => false,
  );
}

/** Whether the rail is collapsed, and setters that remember the choice. Open on the server and by default. */
export function useRailCollapsed(): {
  collapsed: boolean;
  setCollapsed: (collapsed: boolean) => void;
  toggle: () => void;
} {
  const collapsed = useSyncExternalStore(subscribe, readCollapsed, () => false);
  const setCollapsed = useCallback((next: boolean) => writeCollapsed(next), []);
  const toggle = useCallback(() => writeCollapsed(!readCollapsed()), []);
  return { collapsed, setCollapsed, toggle };
}

/** Whether a key press should toggle the rail: "[" alone, not typed into a field, not under a dialog. */
export function isRailShortcut(event: KeyboardEvent): boolean {
  if (event.key !== RAIL_SHORTCUT || event.defaultPrevented || event.repeat) return false;
  if (event.ctrlKey || event.metaKey || event.altKey) return false;
  const target = event.target;
  // A modal dialog keeps focus inside itself, so a key pressed under it lands inside it too.
  if (target instanceof Element && target.closest('input, textarea, select, [contenteditable], [role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]')) {
    return false;
  }
  return true;
}

/** Toggles the rail on "[" while the pull page is mounted; null while the rail can't be opened (the Beside layout). */
export function useRailShortcut(toggle: (() => void) | null) {
  useEffect(() => {
    if (!toggle) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (!isRailShortcut(event)) return;
      event.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggle]);
}
