// apps/web/src/components/replay/layers/testing/utility-test-frame.ts
//
// For the tests of the bursts, placed, grips and control layers: a scene, units that stand or walk, and a layer frame
// that writes down what a layer asks of it. One yard is one css pixel.

import type { Palette } from "../../floor/draw";
import type { LabelRequest } from "../../labels";
import { npcAt, playerAt, unitKey, type Unit } from "../../tracks";

import type { Layer, LayerFrame, LayerSource, Pass, SceneData, UnitRef } from "../layer";

/** A unit on map 1 at these places, one a `step` of ms apart. */
export function walker(key: string, kind: "player" | "npc", places: ReadonlyArray<readonly [number, number]>, step = 200): Unit {
  const t_ms = places.map((_, i) => i * step);
  return {
    key, actorId: Number(key.split(":")[0]), instance: null, name: `U${key}`, kind, className: null,
    track: { t_ms, x: places.map((p) => p[0]), y: places.map((p) => p[1]), uimap_id: places.map(() => 1) },
    health: { t_ms: [0], pct: [50] }, deaths: [],
  }; // prettier-ignore
}

export function source(scene: Partial<SceneData>, units: readonly Unit[] = []): LayerSource {
  const all = { gaps: [], bursts: [], placed: [], grips: [], control: [], enemy_control: [], ...scene };
  return {
    scene: all as unknown as SceneData,
    positions: {} as LayerSource["positions"],
    timeline: {} as LayerSource["timeline"],
    units: new Map(units.map((u) => [u.key, u])),
    names: { spell: (id) => `S${id}`, mechanic: String, unit: (u) => (typeof u === "number" ? `P${u}` : u.instance === null && u.actor_id < 9 ? `P${u.actor_id}` : `N${u.actor_id}`) },
    followed: null,
  };
}

/** Draw `layer` once at `ms`: the labels it asked for and every canvas call, colours as their token names. */
export function frameAt(layer: Layer, from: LayerSource, ms: number, o: { reducedMotion?: boolean } = {}) {
  const calls: string[] = [];
  const ctx = new Proxy({ globalAlpha: 1 } as Record<string, unknown>, {
    get: (own, k) => own[k as string] ?? ((...a: unknown[]) => void calls.push(`${String(k)}(${a.join()})`)),
    set: (own, k, v) => {
      calls.push(`${String(k)}=${String(v)}`);
      own[k as string] = v;
      return true;
    },
  });
  const labels: LabelRequest[] = [];
  const unitAt = (ref: UnitRef, at = ms) => {
    const key = typeof ref === "number" ? String(ref) : unitKey(ref.actor_id, ref.instance);
    const unit = from.units.get(key);
    const place = unit && (unit.kind === "player" ? playerAt(unit, at) : npcAt(unit, at));
    return unit && place ? { x: place.x, y: place.y, unit, at: place } : null;
  };
  const frame: LayerFrame = {
    ctx: ctx as unknown as CanvasRenderingContext2D,
    ms,
    palette: { bg: "bg", ok: "ok", info: "info", warn: "warn", cc: "cc" } as Palette,
    reducedMotion: o.reducedMotion ?? false,
    width: 1000,
    height: 1000,
    zoom: 1,
    pxPerYd: 1,
    followKey: null,
    shows: () => false,
    unitAt,
    spot: (s) => (s && s.uimap_id === 1 ? [s.x, s.y] : null),
    radius: () => 10,
    alpha: () => 1,
    label: (l) => void labels.push(l),
    solid: () => undefined,
    clear: (box) => box,
    free: () => true,
    corner: (_, w, h) => ({ x: 0, y: 0, w, h }),
  };
  const prepared = layer.prepare(from);
  for (const pass of ["ground", "under", "over", "hud"] satisfies Pass[]) prepared?.draw[pass]?.(frame);
  const count = (text: string) => calls.filter((c) => c.startsWith(text)).length;
  return { calls, count, labels, texts: labels.map((l) => l.what), prepared };
}

/** The radius of every circle drawn. */
export const radii = (calls: readonly string[]) => calls.filter((c) => c.startsWith("arc(")).map((c) => Number(c.slice(4).split(",")[2]));
