// apps/web/src/components/replay/floor/floor-cache.ts
//
// The floor under everything else (stage.tsx): the arena background or a grid of round yards, and the yard scale,
// painted to an offscreen canvas and copied each frame.

import { formatNumber } from "@/lib/format";

import type { Palette } from "./draw";
import { artRect, gridStepYd, scaleBarYd, type Bounds, type FloorSource, type View } from "../floor-geometry";

/**
 * Each floor drawn once per view, size and theme to an offscreen canvas, which the stage copies each frame. Every
 * background keeps its own (a pull has one to three), so going back and forth between two phases repaints neither.
 */
export class FloorCache {
  private readonly kept = new Map<string, { canvas: HTMLCanvasElement; key: string }>();

  /** `floor`'s painting, made again only when `key` changed. */
  painted(
    floor: string,
    key: string,
    view: View,
    dpr: number,
    bounds: Bounds,
    source: FloorSource,
    image: HTMLCanvasElement | null,
    palette: Palette,
  ): HTMLCanvasElement {
    let kept = this.kept.get(floor);
    if (!kept || key !== kept.key) {
      kept = { canvas: kept?.canvas ?? document.createElement("canvas"), key };
      kept.canvas.width = Math.max(1, Math.round(view.width * dpr));
      kept.canvas.height = Math.max(1, Math.round(view.height * dpr));
      const off = kept.canvas.getContext("2d");
      if (off) {
        off.setTransform(dpr, 0, 0, dpr, 0, 0);
        paintFloor(off, view, bounds, source, image, palette);
      }
      this.kept.set(floor, kept);
    }
    return kept.canvas;
  }
}

function paintFloor(
  ctx: CanvasRenderingContext2D,
  view: View,
  bounds: Bounds,
  source: FloorSource,
  image: HTMLCanvasElement | null,
  p: Palette,
) {
  ctx.fillStyle = p.bg;
  ctx.fillRect(0, 0, view.width, view.height);
  if (image && "url" in source) {
    const r = artRect(source.bounds, view);
    ctx.imageSmoothingQuality = "high"; // an arena background is drawn at a fraction of its size
    ctx.drawImage(image, 0, 0, 1, 1, 0, 0, view.width, view.height); // its corner's colour carries on past its edges
    ctx.drawImage(image, r.x, r.y, r.w, r.h);
  } else {
    // The pull's own box, then a grid of round yards across the canvas.
    const [x0, y0] = view.toScreen(bounds.maxX, bounds.maxY);
    const [x1, y1] = view.toScreen(bounds.minX, bounds.minY);
    ctx.fillStyle = p.s1;
    ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    const step = gridStepYd(view.pxPerYd);
    const [wx0, wy0] = view.toWorld(0, 0);
    const [wx1, wy1] = view.toWorld(view.width, view.height);
    ctx.strokeStyle = p.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let y = Math.ceil(wy1 / step) * step; y <= wy0; y += step) {
      const sx = Math.round(view.toScreen(0, y)[0]) + 0.5;
      ctx.moveTo(sx, 0);
      ctx.lineTo(sx, view.height);
    }
    for (let x = Math.ceil(wx1 / step) * step; x <= wx0; x += step) {
      const sy = Math.round(view.toScreen(x, 0)[1]) + 0.5;
      ctx.moveTo(0, sy);
      ctx.lineTo(view.width, sy);
    }
    ctx.stroke();
  }
  // The yard scale, bottom right.
  const yd = scaleBarYd(view.pxPerYd);
  const len = yd * view.pxPerYd;
  const right = view.width - 16;
  const base = view.height - 16;
  ctx.strokeStyle = p.mut;
  ctx.fillStyle = p.mut;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(right - len, base);
  ctx.lineTo(right, base);
  ctx.moveTo(right - len, base - 4);
  ctx.lineTo(right - len, base + 4);
  ctx.moveTo(right, base - 4);
  ctx.lineTo(right, base + 4);
  ctx.stroke();
  ctx.font = "10px 'IBM Plex Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  ctx.fillText(`${formatNumber(yd)} yd`, right - len / 2, base - 6);
}
