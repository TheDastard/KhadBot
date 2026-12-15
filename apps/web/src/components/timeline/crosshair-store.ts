// apps/web/src/components/timeline/crosshair-store.ts
//
// Two small stores the chart shares with what follows the pointer and the scroll, so a pointer move or a scroll step
// re-renders none of the marker layer: the crosshair's time (`CrosshairStore`: the fight ms under the pointer, or under
// the keyboard-focused marker, null when neither) and the part of the pull in view (`ViewStore`, which the whole-pull
// strip's box follows). The crosshair line itself is moved by its own subscription, without React; the series label
// subscribes to the crosshair's whole second (`useCrosshairSecond`), so it re-renders once a second of pointer travel.

"use client";

import { useSyncExternalStore } from "react";

import type { TimeWindow } from "@/lib/focus";

/** A value with listeners; `set` notifies only when the value changes (by `equal`, `Object.is` by default). */
export class ValueStore<T> {
  private value: T;
  private listeners = new Set<() => void>();
  private readonly equal: (a: T, b: T) => boolean;

  constructor(initial: T, equal: (a: T, b: T) => boolean = Object.is) {
    this.value = initial;
    this.equal = equal;
  }

  get = (): T => this.value;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  set(next: T) {
    if (this.equal(this.value, next)) return;
    this.value = next;
    this.listeners.forEach((listener) => listener());
  }
}

/** The crosshair's fight time, ms, or null while it is hidden. */
export class CrosshairStore extends ValueStore<number | null> {
  constructor() {
    super(null);
  }
}

/** The part of the pull in view. */
export class ViewStore extends ValueStore<TimeWindow> {
  constructor(durationMs: number) {
    super({ startMs: 0, endMs: durationMs }, (a, b) => a.startMs === b.startMs && a.endMs === b.endMs);
  }
}

/** A slice of a store's value; the component re-renders only when the slice changes. */
export function useStoreValue<T, S>(store: ValueStore<T>, select: (value: T) => S, server: S): S {
  return useSyncExternalStore(
    store.subscribe,
    () => select(store.get()),
    () => server,
  );
}

/** The crosshair's whole second, or null while it is hidden. */
export function useCrosshairSecond(store: CrosshairStore): number | null {
  return useStoreValue(store, (ms) => (ms === null ? null : Math.floor(ms / 1000)), null);
}

/** The view, for the strip's box. */
export function useView(store: ViewStore): TimeWindow {
  return useSyncExternalStore(store.subscribe, store.get, store.get);
}
