// apps/web/src/components/timeline/chart/label-column.tsx
//
// The handle that resizes the row labels' column: a 10 px separator in the gap between the labels and the track, with
// a grip halfway down the chart and a line the length of the chart on hover, focus and drag. Dragging it sets the width between
// LABEL_COL_MIN and LABEL_COL_MAX (channels.ts); a double-click (or Enter) fits the column to the widest label text
// on screen, and again goes back to the narrowest; ← and → move it 10 px, Home and End go to either end. While a drag
// is held the chart is told each width (`onChange`), and the width is saved once, on release (`onCommit`), so a drag
// writes to the browser's storage once, not on every pointer move.

"use client";

import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { cn } from "@/lib/utils";

import { clampLabelWidth, LABEL_COL_MAX, LABEL_COL_MIN } from "../channels";

/** The gap between the labels and the track (the grid's gap-x-2.5), which the handle fills. */
export const LABEL_GAP_PX = 10;
/** The CSS variable the chart and the whole-pull strip read the column's width from. */
export const LABEL_COL_VAR = "--label-col";
/** How far ← and → move the column, px. */
export const LABEL_KEY_STEP = 10;

/**
 * The column width that shows every truncated text in the label column in full: for each `.truncate` element that
 * starts inside the column, where it starts plus its whole text's width, and a little room. Kept within the limits.
 */
export function fitLabelWidth(grid: HTMLElement | null, width: number): number {
  if (!grid) return LABEL_COL_MIN;
  const left = grid.getBoundingClientRect().left;
  let need = LABEL_COL_MIN;
  grid.querySelectorAll<HTMLElement>(".truncate").forEach((el) => {
    const start = el.getBoundingClientRect().left - left;
    if (start < 0 || start >= width) return; // not in the label column
    need = Math.max(need, Math.ceil(start + el.scrollWidth + 4));
  });
  return clampLabelWidth(need);
}

/** What a double-click or Enter does: fit the column, or, when it already fits, go back to the narrowest. */
export function toggledWidth(width: number, fit: number): number {
  return width === fit ? LABEL_COL_MIN : fit;
}

export interface LabelColumnHandleProps {
  /** The column's width now, px (the drag's live width while one is held). */
  width: number;
  /** A drag moved the column (not saved yet). */
  onChange: (width: number) => void;
  /** Save this width: a drag ended, a key moved it, or a double-click fitted it. */
  onCommit: (width: number) => void;
  /** The width that shows every label in full (`fitLabelWidth`). */
  fit: () => number;
}

export function LabelColumnHandle({ width, onChange, onCommit, fit }: LabelColumnHandleProps) {
  const drag = useRef<{ x: number; w: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const widthAt = (clientX: number) => clampLabelWidth(drag.current!.w + clientX - drag.current!.x);
  const end = (w: number) => {
    drag.current = null;
    setDragging(false);
    onCommit(w);
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault(); // no text selection while dragging
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { x: event.clientX, w: width };
    setDragging(true);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    let next: number;
    if (event.key === "ArrowLeft") next = width - LABEL_KEY_STEP;
    else if (event.key === "ArrowRight") next = width + LABEL_KEY_STEP;
    else if (event.key === "Home") next = LABEL_COL_MIN;
    else if (event.key === "End") next = LABEL_COL_MAX;
    else if (event.key === "Enter") next = toggledWidth(width, fit());
    else return;
    event.preventDefault();
    onCommit(clampLabelWidth(next));
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Label column width"
      aria-valuemin={LABEL_COL_MIN}
      aria-valuemax={LABEL_COL_MAX}
      aria-valuenow={width}
      aria-valuetext={`${width} pixels`}
      tabIndex={0}
      title="Drag to resize the labels · double-click to fit them"
      data-testid="label-column-handle"
      data-dragging={dragging ? "" : undefined}
      className="group absolute inset-y-0 z-10 cursor-col-resize touch-none outline-none"
      style={{ left: width, width: LABEL_GAP_PX }}
      onPointerDown={onPointerDown}
      onPointerMove={(event) => {
        if (drag.current) onChange(widthAt(event.clientX));
      }}
      onPointerUp={(event) => {
        if (drag.current) end(widthAt(event.clientX));
      }}
      onPointerCancel={() => {
        if (drag.current) end(width);
      }}
      onDoubleClick={() => onCommit(toggledWidth(width, fit()))}
      onKeyDown={onKeyDown}
    >
      <span
        aria-hidden
        className={cn(
          "absolute inset-y-0 left-1 w-0.5 rounded-[1px] bg-transparent transition-colors",
          "group-hover:bg-acc group-focus-visible:bg-acc group-data-[dragging]:bg-acc",
        )}
      />
      <span
        aria-hidden
        className={cn(
          "absolute top-1/2 left-1/2 flex h-10 w-3 -translate-1/2 items-center justify-center gap-0.5 rounded-sm border",
          "border-line bg-s3 shadow-sm transition-colors",
          "group-hover:border-acc group-focus-visible:border-acc group-data-[dragging]:border-acc",
        )}
      >
        <i className="h-4 w-px bg-mut" />
        <i className="h-4 w-px bg-mut" />
      </span>
    </div>
  );
}
