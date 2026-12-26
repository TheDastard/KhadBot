// apps/web/src/components/replay/layers/paint.ts
//
// What every layer on the floor paints with: text, class colours, a cross, and lines and rings that say whether they
// are sure. Colours always come from the palette (draw.ts), so both themes work.

import type { Palette } from "../draw";
import type { Box } from "../labels";

export function classColour(p: Palette, className: string | null): string {
  return (className && p.cls[className.toLowerCase()]) || p.ink;
}

const widths = new Map<string, number>();
const MAX_WIDTHS = 2000;

/** A text's width in css pixels, remembered: measuring is slow and the same words come back every frame. */
export function textWidth(ctx: CanvasRenderingContext2D, font: string, text: string): number {
  const key = `${font}|${text}`;
  let w = widths.get(key);
  if (w === undefined) {
    ctx.font = font;
    w = ctx.measureText(text).width;
    if (widths.size >= MAX_WIDTHS) widths.clear();
    widths.set(key, w);
  }
  return w;
}

/**
 * A name, distance or age beside a unit or mark, always exactly there. `names` collects the boxes of these, for the
 * layers' labels to avoid; the layers themselves ask for labels instead (layer.ts).
 */
export function label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, colour: string, p: Palette, weight = "", names?: Box[]) {
  const font = `${weight ? `${weight} ` : ""}11px 'IBM Plex Sans', sans-serif`;
  if (names) {
    const w = textWidth(ctx, font, text) + 4;
    names.push({ x: x - w / 2, y: y - 7, w, h: 14 });
  }
  ctx.font = font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 3;
  ctx.strokeStyle = p.bg;
  ctx.strokeText(text, x, y);
  ctx.fillStyle = colour;
  ctx.fillText(text, x, y);
}

export function crossOut(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, colour: string) {
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2.5;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(x - r, y - r);
  ctx.lineTo(x + r, y + r);
  ctx.moveTo(x + r, y - r);
  ctx.lineTo(x - r, y + r);
  ctx.stroke();
}

/** How a line or ring is drawn. `sure` false dashes it, so a guess never looks like a fact. */
export interface Stroke {
  colour: string;
  width?: number;
  sure?: boolean;
  alpha?: number;
}

function stroke(ctx: CanvasRenderingContext2D, { colour, width = 2, sure = true, alpha = 1 }: Stroke) {
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.strokeStyle = colour;
  ctx.lineWidth = width;
  ctx.setLineDash(sure ? [] : [6, 5]);
  ctx.stroke();
  ctx.restore();
}

/** A ring; `part` below 1 draws that share of it, clockwise from the top, for a countdown. */
export function ring(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, s: Stroke, part = 1) {
  ctx.beginPath();
  ctx.arc(x, y, r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(1, Math.max(0, part)));
  stroke(ctx, s);
}

export function line(ctx: CanvasRenderingContext2D, from: readonly [number, number], to: readonly [number, number], s: Stroke) {
  ctx.beginPath();
  ctx.moveTo(from[0], from[1]);
  ctx.lineTo(to[0], to[1]);
  stroke(ctx, s);
}
