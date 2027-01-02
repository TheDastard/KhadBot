// apps/web/src/components/replay/layers/testing/test-frame.ts
//
// For layer tests: a `LayerFrame` that writes down what a layer asks of it, over players placed by hand.

import type { Palette } from "../../floor/draw";
import type { Box, LabelRequest } from "../../labels";
import type { Unit } from "../../tracks";

import type { Layer, LayerFrame, LayerSource, Pass, SceneData, UnitRef } from "../layer";

export interface Placed {
  x: number;
  y: number;
  dead?: boolean;
}

export const PALETTE = {
  cls: {}, bg: "bg", s1: "s1", ink: "ink", mut: "mut", bad: "bad", warn: "warn", info: "info", ok: "ok", cc: "cc",
} as unknown as Palette; // prettier-ignore

/** A source whose players are `ids`, named "P1", "P2"... and whose spells are "Spell 7". */
export function makeSource(ids: readonly number[], scene: Partial<SceneData>): LayerSource {
  const units = new Map(ids.map((id) => [String(id), { key: String(id), actorId: id, kind: "player" } as Unit]));
  return {
    scene: { gaps: [], soaks: [], merges: [], vulnerable: [], ...scene } as unknown as SceneData,
    positions: {} as LayerSource["positions"],
    timeline: {} as LayerSource["timeline"],
    units,
    names: { spell: (id) => `Spell ${id}`, mechanic: String, unit: (ref: UnitRef) => `P${typeof ref === "number" ? ref : ref.actor_id}` },
    followed: null,
  };
}

/** A canvas that writes down every call and setting. */
function recorder(calls: string[]) {
  return new Proxy({} as Record<string, unknown>, {
    get: (own, k) =>
      own[k as string] ??
      ((...a: unknown[]) => {
        calls.push(`${String(k)}(${a.join()})`);
        return k === "measureText" ? { width: 40 } : undefined;
      }),
    set: (own, k, v) => {
      calls.push(`${String(k)}=${String(v)}`);
      own[k as string] = v;
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
}

/**
 * Draw `layer` at `ms`, pass by pass, with its players at `at` (css pixels; a `Spot` is at its own x and y). `prepared`
 * keeps the layer's data between calls, as between frames.
 */
export function drawAt(prepared: ReturnType<Layer["prepare"]>, ms: number, at: Record<number, Placed> = {}, o: Partial<LayerFrame> = {}) {
  const calls: string[] = [];
  const labels: LabelRequest[] = [];
  const solids: Box[] = [];
  const corners: Box[] = [];
  const frame: LayerFrame = {
    ctx: recorder(calls),
    ms,
    palette: PALETTE,
    reducedMotion: false,
    width: 800,
    height: 600,
    zoom: 1,
    pxPerYd: 4,
    followKey: null,
    shows: () => false,
    unitAt: (ref) => {
      const p = at[typeof ref === "number" ? ref : ref.actor_id];
      return p ? { x: p.x, y: p.y, unit: {} as Unit, at: { x: p.x, y: p.y, uimapId: 1, ageMs: 0, held: false, dead: p.dead ?? false } } : null;
    },
    spot: (spot) => (spot ? [spot.x, spot.y] : null),
    radius: () => 10,
    alpha: () => 1,
    label: (l) => void labels.push(l),
    solid: (b) => void solids.push(b),
    clear: (b) => b,
    free: () => true,
    corner: (_, w, h) => {
      const box = { x: 10, y: 10 + corners.length * 44, w, h };
      corners.push(box);
      return box;
    },
    ...o,
  };
  for (const pass of ["ground", "under", "over", "hud"] satisfies Pass[]) prepared?.draw[pass]?.(frame);
  /** The words of each label, as labels.ts writes them. */
  const said = labels.map((l) => (typeof l.detail === "string" ? `${l.what}: ${l.detail}` : l.what));
  const texts = calls.filter((c) => c.startsWith("fillText(")).map((c) => c.slice("fillText(".length).replace(/(,-?[\d.]+){2}\)$/, ""));
  return { calls, labels, said, texts, solids };
}
