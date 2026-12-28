// apps/web/src/components/replay/link.ts
//
// The player pointed at, on the floor or at their raid frame, which links the two. A store rather than state of the
// replay, so pointing renders only the frames it changes (`useIsLinked`) and redraws the floor (stage.tsx) without
// rendering it. Never in the URL.

"use client";

import { useSyncExternalStore } from "react";

export interface LinkStore {
  /** The linked player's unit key, or null. */
  get: () => string | null;
  set: (key: string | null) => void;
  /** Called after each change of the linked player; returns the unsubscribe. */
  subscribe: (listener: () => void) => () => void;
}

export function createLinkStore(): LinkStore {
  let linked: string | null = null;
  const listeners = new Set<() => void>();
  return {
    get: () => linked,
    set: (key) => {
      if (key === linked) return;
      linked = key;
      listeners.forEach((listener) => listener());
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** Whether the player is the linked one; re-renders only when that answer changes. */
export function useIsLinked(link: LinkStore, key: string): boolean {
  return useSyncExternalStore(
    link.subscribe,
    () => link.get() === key,
    () => false,
  );
}
