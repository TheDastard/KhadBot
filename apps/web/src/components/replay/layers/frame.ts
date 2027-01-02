// apps/web/src/components/replay/layers/frame.ts
//
// The scene's layers on one frame: runs each switched-on layer's pass (draw.ts, `drawScene`), hands it the moment
// (layer.ts, `LayerFrame`), then finds places for the labels they all asked for (labels.ts) and writes them.

import type { SceneOptions } from "../floor/draw";
import { scaleBarYd } from "../floor-geometry";
import { LABEL_H, LABEL_PAD, overlaps, type Box, type LabelRequest, type PlacedLabel } from "../labels";
import { lensAlpha } from "../lenses";
import { npcAt, playerAt, unitKey } from "../tracks";

import type { Overlay } from "./index";
import type { Corner, LayerFrame, Pass, UnitRef } from "./layer";
import { sans, textWidth } from "./paint";
import { CORNER_INSET, FOLLOW_R, LINKED_R, npcRadius, RING_R } from "./shared";

const LABEL_FONT = sans(12, 600);
/** Between stacked boxes and bars. */
const BETWEEN = 2;

export const refKey = (unit: UnitRef): string =>
  typeof unit === "number" ? String(unit) : unitKey(unit.actor_id, unit.instance);

/** What the layers put on one frame. */
export interface Drawn {
  labels: readonly PlacedLabel[];
  dropped: number;
}

const around = (x: number, y: number, r: number): Box => ({ x: x - r, y: y - r, w: 2 * r, h: 2 * r });

export class OverlayPainter {
  private readonly requests: LabelRequest[] = [];
  /** Badges, bars, boxes and what the page puts over the floor. */
  private readonly shapes: Box[];
  private readonly corners: Record<Corner, number>;
  private readonly frame: LayerFrame;

  /** `names` collects where the units' and marks' own words are (paint.ts, `label`), for labels to avoid. */
  constructor(
    private readonly ctx: CanvasRenderingContext2D,
    private readonly o: SceneOptions,
    private readonly overlay: Overlay,
    private readonly names: readonly Box[],
  ) {
    const { view } = o;
    const scale = scaleBarYd(view.pxPerYd) * view.pxPerYd;
    this.shapes = [...(o.keepClear ?? []), { x: view.width - 16 - scale, y: view.height - 34, w: scale, h: 24 }];
    this.corners = { "top-left": CORNER_INSET, "bottom-left": view.height - CORNER_INSET, "bottom-right": view.height - CORNER_INSET - 30 };
    this.frame = this.layerFrame();
  }

  /** Each layer starts from the same canvas state, whatever was painted before it. */
  pass(pass: Pass) {
    const { ctx } = this;
    for (const layer of this.overlay.layers) {
      const draw = layer.draw[pass];
      if (!draw || !this.o.layers[layer.id]) continue;
      ctx.save();
      ctx.globalAlpha = 1;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.lineCap = "butt";
      ctx.setLineDash([]);
      draw(this.frame);
      ctx.restore();
    }
  }

  /** Place and write every label asked for. */
  labels(): Drawn {
    const { ctx, o } = this;
    if (!o.placer) return { labels: [], dropped: 0 };
    const looked = o.frame.players.filter((p) => p.unit.key === o.followKey || o.ringed?.has(p.unit.key));
    const placed = o.placer.place(this.requests, {
      ms: o.frame.ms,
      now: o.now ?? 0,
      width: o.view.width,
      height: o.view.height,
      measure: (text) => textWidth(ctx, LABEL_FONT, text.replace(/\d/g, "0")),
      solids: [...this.shapes, ...this.names],
      never: looked.map((p) => around(p.sx, p.sy, p.unit.key === o.linkedKey ? LINKED_R : FOLLOW_R)),
      reducedMotion: o.reducedMotion,
    });
    ctx.save();
    ctx.font = LABEL_FONT;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.lineWidth = 3;
    ctx.strokeStyle = o.palette.bg;
    for (const { text, tone, alpha, box } of placed.labels) {
      ctx.globalAlpha = alpha;
      ctx.strokeText(text, box.x + LABEL_PAD, box.y + LABEL_H / 2);
      ctx.fillStyle = o.palette[tone];
      ctx.fillText(text, box.x + LABEL_PAD, box.y + LABEL_H / 2);
    }
    ctx.restore();
    return placed;
  }

  private layerFrame(): LayerFrame {
    const { ctx, o, overlay, shapes, corners } = this;
    const { view, frame } = o;
    const unitAt: LayerFrame["unitAt"] = (ref, ms = frame.ms) => {
      const unit = overlay.units.get(refKey(ref));
      const at = unit && (unit.kind === "player" ? playerAt(unit, ms) : npcAt(unit, ms));
      if (!unit || !at || at.uimapId !== o.floor) return null;
      const [x, y] = view.toScreen(at.x, at.y);
      return { x, y, unit, at };
    };
    return {
      ctx,
      ms: frame.ms,
      palette: o.palette,
      reducedMotion: o.reducedMotion,
      width: view.width,
      height: view.height,
      zoom: o.zoom ?? 1,
      pxPerYd: view.pxPerYd,
      followKey: o.followKey,
      shows: (id) => !!o.layers[id] && overlay.layers.some((l) => l.id === id),
      unitAt,
      spot: (spot) => (spot && spot.uimap_id === o.floor ? view.toScreen(spot.x, spot.y) : null),
      radius: (ref) => {
        const key = refKey(ref);
        const unit = overlay.units.get(key);
        if (unit?.kind === "npc") return npcRadius({ unit }, o);
        return key === o.linkedKey ? LINKED_R : key === o.followKey || o.ringed?.has(key) ? FOLLOW_R : RING_R;
      },
      alpha: (ref) => {
        const key = refKey(ref);
        const player = overlay.units.get(key)?.kind === "player";
        return player && key !== o.linkedKey ? lensAlpha(o.keeps ?? null, key) : 1;
      },
      label: (label) => void this.requests.push(label),
      solid: (box) => void shapes.push(box),
      free: (box) => !shapes.some((s) => overlaps(box, s)),
      clear: (box, direction) => {
        const x = Math.max(0, Math.min(view.width - box.w, box.x));
        const step = (direction === "up" ? -1 : 1) * (box.h + BETWEEN);
        let out: Box = { ...box, x };
        for (let y = box.y; y >= 0 && y + box.h <= view.height; y += step) {
          const next = { ...box, x, y };
          if (shapes.some((s) => overlaps(next, s))) continue;
          out = next;
          break;
        }
        shapes.push(out);
        return out;
      },
      corner: (corner, w, h) => {
        const top = corner === "top-left";
        const y = top ? corners[corner] : corners[corner] - h;
        corners[corner] = top ? y + h + BETWEEN : y - BETWEEN;
        const out = { x: corner === "bottom-right" ? view.width - CORNER_INSET - w : CORNER_INSET, y, w, h };
        shapes.push(out);
        return out;
      },
    };
  }
}
