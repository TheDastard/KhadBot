// apps/web/src/components/timeline/chart/use-marker-group.ts
//
// One group of markers as a single tab stop: which marker is selected, focused and under the pointer (marker-store.ts),
// the handlers every marker shares, and the keys that step between them. The arrow keys, Home and End move focus
// through `ordered`; what a press means, and any other key, belongs to whoever draws the group. The handlers are stable
// for the group's life, so a selection re-renders only the markers whose own flags change.

"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from "react";

import { MarkerUiStore, type MarkerActions } from "../marker-store";
import { indexOfRef, isStepKey, stepIndex } from "../marker-links";
import type { Marker } from "../markers";

export interface MarkerGroupOptions {
  /** The markers the keys step through, in order. */
  ordered: readonly Marker[];
  selectedRef: string | null;
  /** The ids the selection links to, or null when nothing dims. */
  linked: Set<string> | null;
  /** Whether a press opens a window, rather than selecting the marker. Read once. */
  opensWindow?: boolean;
  /** A click on a marker, or Enter with it focused. */
  onPress: (m: Marker) => void;
  /** Keyboard focus reached a marker, or left one (null). */
  onFocus?: (m: Marker | null) => void;
  /** A key pressed without a modifier that isn't a step; `at` is the focused marker. */
  onKey?: (event: KeyboardEvent<HTMLDivElement>, at: Marker | null) => void;
}

export interface MarkerGroup {
  store: MarkerUiStore;
  actions: MarkerActions;
  /** The selected marker's place in `ordered`, or -1. */
  selectedIndex: number;
  groupRef: RefObject<HTMLDivElement | null>;
  onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => void;
}

export function useMarkerGroup(options: MarkerGroupOptions): MarkerGroup {
  const { ordered, selectedRef, linked } = options;
  const groupRef = useRef<HTMLDivElement>(null);
  const [opensWindow] = useState(options.opensWindow ?? false);
  const [store] = useState(() => new MarkerUiStore());
  const selectedIndex = indexOfRef(ordered, selectedRef);
  const defaultTabId = ordered[Math.max(0, selectedIndex)]?.id ?? null;

  const latest = useRef(options);
  useLayoutEffect(() => {
    latest.current = options;
  });

  useLayoutEffect(() => {
    store.set({ selectedRef, defaultTabId, linked });
  }, [store, selectedRef, defaultTabId, linked]);

  // A change of what is drawn can hide the marker that was the tab stop: fall back to the default one.
  useLayoutEffect(() => {
    const { activeId } = store.get();
    if (activeId && !ordered.some((m) => m.id === activeId)) store.set({ activeId: null });
  }, [store, ordered]);

  const actions = useMemo<MarkerActions>(
    () => ({
      store,
      opensWindow,
      select: (m) => {
        store.set({ activeId: m.id });
        latest.current.onPress(m);
      },
      focus: (m, el) => {
        store.set({ activeId: m.id, tip: { id: m.id, anchor: el } });
        latest.current.onFocus?.(m);
      },
      blur: (m) => {
        if (store.get().tip?.id === m.id) store.set({ tip: null });
        latest.current.onFocus?.(null);
      },
      hover: (m, el) => store.set({ tip: { id: m.id, anchor: el } }),
      leave: (m) => {
        const tip = store.get().tip;
        // Keyboard focus keeps its tooltip when the pointer moves off another marker.
        if (tip?.id === m.id && document.activeElement !== tip.anchor) store.set({ tip: null });
      },
    }),
    [store, opensWindow],
  );

  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const { ordered, onKey } = latest.current;
      const { activeId } = store.get();
      const activeIndex = activeId ? ordered.findIndex((m) => m.id === activeId) : -1;
      if (!isStepKey(event.key)) return onKey?.(event, ordered[activeIndex] ?? null);
      event.preventDefault();
      const next = ordered[stepIndex(ordered.length, activeIndex, event.key)];
      if (next) focusMarker(groupRef.current, next.id);
    },
    [store],
  );

  return { store, actions, selectedIndex, groupRef, onKeyDown };
}

/** Focus a marker by id (the buttons carry it as data-marker). */
export function focusMarker(group: HTMLElement | null, id: string, options?: FocusOptions): void {
  group?.querySelectorAll<HTMLElement>("[data-marker]").forEach((el) => {
    if (el.dataset.marker === id) el.focus(options);
  });
}
