// apps/web/src/components/timeline/chart/pan.ts
//
// The geometry of the track's pointer gestures and of the whole-pull strip, without the DOM so it can be tested: the
// time under the pointer at any zoom and scroll (the crosshair), the part of the pull in view and the scroll that shows
// a given part (the strip's view box, both ways), what a press on the track starts (a pan, or the brush that picks a
// window for `?t`), when a press becomes a drag, and how the view box's keys move it.
//
// The track is `zoom` times the viewport's width and scrolls sideways; the pull's time maps linearly onto it.

import type { TimeWindow } from "@/lib/focus";
import { formatClock } from "@/lib/format";

/** A press that moves this far, px, is a drag (a pan or a brush), and the click that ends it selects nothing. */
export const DRAG_PX = 4;

/** Where the track is: its viewport's left edge on screen, its scroll, its viewport's width and its zoom. */
export interface TrackGeometry {
  viewportLeft: number;
  scrollLeft: number;
  viewportPx: number;
  zoom: number;
}

/** The fight time under a pointer at `clientX`, clamped to the pull; 0 while the track has no width. */
export function pointerToMs(clientX: number, g: TrackGeometry, durationMs: number): number {
  const trackPx = g.viewportPx * g.zoom;
  if (trackPx <= 0 || durationMs <= 0) return 0;
  const x = clientX - g.viewportLeft + g.scrollLeft;
  return Math.min(durationMs, Math.max(0, (x / trackPx) * durationMs));
}

/** The part of the pull in view: from the scroll offset to one viewport's width further. */
export function visibleWindow(scrollLeft: number, viewportPx: number, zoom: number, durationMs: number): TimeWindow {
  const trackPx = viewportPx * Math.max(1, zoom);
  if (trackPx <= 0 || durationMs <= 0) return { startMs: 0, endMs: Math.max(0, durationMs) };
  const startMs = Math.min(durationMs, Math.max(0, (scrollLeft / trackPx) * durationMs));
  return { startMs, endMs: Math.min(durationMs, startMs + durationMs / Math.max(1, zoom)) };
}

/** The scroll offset that puts `startMs` at the viewport's left edge, clamped to what the track can scroll. */
export function scrollForStart(startMs: number, viewportPx: number, zoom: number, durationMs: number): number {
  const z = Math.max(1, zoom);
  if (viewportPx <= 0 || durationMs <= 0) return 0;
  const max = viewportPx * z - viewportPx;
  return Math.min(max, Math.max(0, (startMs / durationMs) * viewportPx * z));
}

/** The view's start that centres `atMs`, kept inside the pull. */
export function startCentredOn(atMs: number, spanMs: number, durationMs: number): number {
  return Math.min(Math.max(0, durationMs - spanMs), Math.max(0, atMs - spanMs / 2));
}

/** Whether a press has moved far enough to be a drag. */
export function isDrag(dx: number, dy: number): boolean {
  return Math.hypot(dx, dy) >= DRAG_PX;
}

export type TrackGesture = "pan" | "brush";

/**
 * What a press on the track starts. On the rulers (the phases band at the top, the time axis at the bottom) or with
 * Shift held anywhere, the brush, which picks a window for `?t`; anywhere else, a pan.
 */
export function gestureAt(yInTrack: number, shiftKey: boolean, rulers: { top: number; bottom: number }): TrackGesture {
  if (shiftKey) return "brush";
  return yInTrack < rulers.top || yInTrack >= rulers.bottom ? "brush" : "pan";
}

/** The view box's next start for a key (arrows a tenth of the view, Page Up/Down a whole view, Home, End); null for other keys. */
export function stepView(key: string, view: TimeWindow, durationMs: number): number | null {
  const span = view.endMs - view.startMs;
  const max = Math.max(0, durationMs - span);
  const step = Math.max(1000, span / 10);
  const to = (ms: number) => Math.min(max, Math.max(0, ms));
  switch (key) {
    case "ArrowLeft":
    case "ArrowDown":
      return to(view.startMs - step);
    case "ArrowRight":
    case "ArrowUp":
      return to(view.startMs + step);
    case "PageUp":
      return to(view.startMs - span);
    case "PageDown":
      return to(view.startMs + span);
    case "Home":
      return 0;
    case "End":
      return max;
    default:
      return null;
  }
}

/** The view box's accessible name: "Visible: 1:40 to 2:40 of 7:57". */
export function visibleText(view: TimeWindow, durationMs: number): string {
  return `Visible: ${formatClock(view.startMs)} to ${formatClock(view.endMs)} of ${formatClock(durationMs)}`;
}
