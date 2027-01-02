// apps/web/src/components/timeline/chart/track-gestures.ts
//
// The track's pointer gestures (pan.ts holds their geometry):
//   - the crosshair follows a mouse or pen over the track (and the time under it as the track scrolls or zooms), and
//     hides when the pointer leaves;
//   - a press that moves `DRAG_PX` becomes a drag: on the rulers (the phases band, the time axis) or with Shift held,
//     the brush, which picks a window for `?t` (30 s at most) and shows it while it moves; anywhere else a pan, which
//     scrolls the track sideways (nothing to scroll at the whole pull);
//   - the click that ends a drag is swallowed before it reaches a marker, so a drag never selects or opens one; a
//     press without movement is an ordinary click, and one off the markers moves the shared playhead there
//     (`onScrub`). The track never starts a text selection or a native drag.
// Touch is left to the browser: a finger scrolls the track natively and there is no hover to follow.

"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, type PointerEvent, type RefObject } from "react";

import type { TimeWindow } from "@/lib/focus";

import { showBrush } from "./crosshair";
import type { CrosshairStore } from "../crosshair-store";
import { gestureAt, isDrag, pointerToMs, type TrackGesture } from "./pan";
import { clampWindow } from "../scale";

interface Press {
  pointerId: number;
  clientX: number;
  clientY: number;
  scrollLeft: number;
  gesture: TrackGesture;
  startMs: number;
  dragging: boolean;
}

export interface TrackGestureOptions {
  viewportRef: RefObject<HTMLDivElement | null>;
  trackRef: RefObject<HTMLDivElement | null>;
  brushRef: RefObject<HTMLDivElement | null>;
  /** The zoom the track is drawn at. */
  zoomRef: RefObject<number>;
  /** The rulers' edges, px from the track's top: below `top` is the phases band, from `bottom` the time axis. */
  rulersRef: RefObject<{ top: number; bottom: number }>;
  durationMs: number;
  crosshair: CrosshairStore;
  onBrush: (window: TimeWindow) => void;
  /** A click on the track off the markers: the playhead goes to the time under it. */
  onScrub?: (ms: number) => void;
}

export function useTrackGestures(options: TrackGestureOptions) {
  const { viewportRef, trackRef, brushRef, zoomRef, rulersRef, durationMs, crosshair } = options;
  const onBrushRef = useRef(options.onBrush);
  const onScrubRef = useRef(options.onScrub);
  useLayoutEffect(() => {
    onBrushRef.current = options.onBrush;
    onScrubRef.current = options.onScrub;
  });
  const press = useRef<Press | null>(null);
  // The pointer's last x over the track, null while it is elsewhere.
  const hoverX = useRef<number | null>(null);
  const swallowClick = useRef(false);

  const msAt = useCallback(
    (clientX: number) => {
      const vp = viewportRef.current;
      if (!vp) return 0;
      const g = {
        viewportLeft: vp.getBoundingClientRect().left,
        scrollLeft: vp.scrollLeft,
        viewportPx: vp.clientWidth,
        zoom: zoomRef.current,
      };
      return pointerToMs(clientX, g, durationMs);
    },
    [viewportRef, zoomRef, durationMs],
  );

  /** The crosshair at the pointer again, after a scroll or zoom moved the time under it. */
  const refreshCrosshair = useCallback(() => {
    if (hoverX.current !== null) crosshair.set(msAt(hoverX.current));
  }, [crosshair, msAt]);

  const handlers = useMemo(() => {
    const isTouch = (e: PointerEvent) => e.pointerType === "touch";
    const end = (e: PointerEvent<HTMLDivElement>, commit: boolean) => {
      const p = press.current;
      if (!p || p.pointerId !== e.pointerId) return;
      press.current = null;
      if (e.currentTarget.hasPointerCapture?.(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
      delete e.currentTarget.dataset.gesture;
      showBrush(brushRef.current, null, durationMs);
      if (!p.dragging) {
        const onMarker = (e.target as Element | null)?.closest?.("button, a, [data-marker]");
        if (commit && !onMarker) onScrubRef.current?.(msAt(e.clientX));
        return;
      }
      // The click this drag ends in (if any) must not select a marker; one that never comes must not eat the next.
      swallowClick.current = true;
      window.setTimeout(() => {
        swallowClick.current = false;
      }, 0);
      if (commit && p.gesture === "brush") {
        const next = clampWindow(p.startMs, msAt(e.clientX), durationMs);
        if (next) onBrushRef.current(next);
      }
    };
    return {
      onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
        if (isTouch(e) || e.button !== 0) return;
        const vp = viewportRef.current;
        const track = trackRef.current;
        if (!vp || !track) return;
        const y = e.clientY - track.getBoundingClientRect().top;
        press.current = {
          pointerId: e.pointerId,
          clientX: e.clientX,
          clientY: e.clientY,
          scrollLeft: vp.scrollLeft,
          gesture: gestureAt(y, e.shiftKey, rulersRef.current),
          startMs: msAt(e.clientX),
          dragging: false,
        };
      },
      onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
        if (isTouch(e)) return;
        hoverX.current = e.clientX;
        crosshair.set(msAt(e.clientX));
        const p = press.current;
        if (!p || p.pointerId !== e.pointerId) return;
        if (!p.dragging) {
          if (!isDrag(e.clientX - p.clientX, e.clientY - p.clientY)) return;
          p.dragging = true;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          e.currentTarget.dataset.gesture = p.gesture;
        }
        if (p.gesture === "pan") {
          const vp = viewportRef.current;
          if (vp) vp.scrollLeft = p.scrollLeft - (e.clientX - p.clientX);
        } else {
          // What a release here would pick (the earlier edge kept, 30 s at most), or the raw span while too short.
          const at = msAt(e.clientX);
          const picked = clampWindow(p.startMs, at, durationMs) ?? {
            startMs: Math.min(p.startMs, at),
            endMs: Math.max(p.startMs, at),
          };
          showBrush(brushRef.current, picked, durationMs);
        }
      },
      onPointerUp: (e: PointerEvent<HTMLDivElement>) => end(e, true),
      onPointerCancel: (e: PointerEvent<HTMLDivElement>) => end(e, false),
      onPointerLeave: (e: PointerEvent<HTMLDivElement>) => {
        if (isTouch(e) || press.current?.dragging) return;
        hoverX.current = null;
        crosshair.set(null);
      },
      onClickCapture: (e: React.MouseEvent<HTMLDivElement>) => {
        if (!swallowClick.current) return;
        swallowClick.current = false;
        e.preventDefault();
        e.stopPropagation();
      },
      onDragStart: (e: React.DragEvent<HTMLDivElement>) => e.preventDefault(),
    };
  }, [viewportRef, trackRef, brushRef, rulersRef, durationMs, crosshair, msAt]);

  /** Whether a mouse or pen is over the track (it then drives the crosshair, not keyboard focus). */
  const pointerOver = useCallback(() => hoverX.current !== null, []);
  return { handlers, refreshCrosshair, pointerOver };
}
