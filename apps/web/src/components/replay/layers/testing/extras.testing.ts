// apps/web/src/components/replay/layers/testing/extras.testing.ts
//
// What the tests of the kicks, drops, tanks, stack limit and shield layers share: a made-up pull, and one frame of the
// real floor with what the layer alone asked for.

import type { Schema } from "@khadbot/api-client";

import { buildFrame, drawScene, type Palette, type SceneOptions } from "../../floor/draw";
import { makeView } from "../../floor-geometry";
import { LabelPlacer } from "../../labels";
import { DEFAULT_LAYERS } from "../../settings";
import type { Unit } from "../../tracks";

import { buildOverlay } from "../index";
import type { Layer, LayerFrame, LayerSource, SceneData } from "../layer";

/** A unit standing still at (`x`, `y`), dead from `diedMs`. */
export function unit(key: string, x: number, y: number, o: { npc?: boolean; diedMs?: number } = {}): Unit {
  const [actor, instance] = key.split(":");
  // A dead unit's samples stop at its death, so the floor holds it there.
  const t = Array.from({ length: 100 }, (_, i) => i * 1000).filter((ms) => ms <= (o.diedMs ?? Infinity));
  return {
    key, actorId: Number(actor), instance: instance ? Number(instance) : null, name: `U${key}`,
    kind: o.npc ? "npc" : "player", className: null,
    track: { t_ms: t, x: t.map(() => x), y: t.map(() => y), uimap_id: t.map(() => 1) },
    health: { t_ms: [], pct: [] },
    deaths: o.diedMs === undefined ? [] : [o.diedMs],
  }; // prettier-ignore
}

export const npcRef = (actor_id: number, instance: number | null = null): Schema<"Unit"> => ({ actor_id, instance });

/** Two players near each other, a third far off, and an enemy. */
export const UNITS = [unit("1", 40, 40), unit("2", 60, 40), unit("3", 40, 70), unit("9", 60, 70, { npc: true })];

export function source(
  scene: Partial<SceneData> = {},
  o: { units?: readonly Unit[]; debuffs?: LayerSource["positions"]["debuffs"] } = {},
): LayerSource {
  const units = o.units ?? UNITS;
  const byKey = new Map(units.map((u) => [u.key, u]));
  return {
    scene: { gaps: [], unplaced_units: [], casts: [], kicks: [], drops: [], holds: [], shields: [], lethal: [], stack_bursts: [], ...scene } as unknown as SceneData,
    positions: { debuffs: o.debuffs ?? [] } as unknown as LayerSource["positions"],
    timeline: {} as LayerSource["timeline"],
    units: byKey,
    names: {
      spell: (id) => `Spell ${id}`,
      mechanic: (id) => id,
      unit: (ref) => byKey.get(typeof ref === "number" ? String(ref) : String(ref.actor_id))?.name ?? "Unknown",
    },
    followed: null,
  };
}

/** A canvas that writes down every call. */
export function recorder() {
  const calls: string[] = [];
  const ctx = new Proxy({} as Record<string, unknown>, {
    get: (own, k) =>
      own[k as string] ??
      ((...a: unknown[]) => {
        calls.push(`${String(k)}(${a.join()})`);
        return k === "measureText" ? { width: String(a[0]).length * 6 } : undefined;
      }),
    set: (own, k, v) => {
      calls.push(`${String(k)}=${String(v)}`);
      own[k as string] = v;
      return true;
    },
  });
  return { calls, ctx: ctx as unknown as CanvasRenderingContext2D };
}

export const PALETTE = { cls: {}, bg: "bg", s1: "s1", s2: "s2", s3: "s3", ink: "ink", mut: "mut", line: "line", acc: "acc", bad: "bad", warn: "warn", info: "info", ok: "ok", portrait: "portrait" } as Palette; // prettier-ignore

/**
 * One frame of a floor of 400 by 400 px, 100 yd across, at `ms`: the calls `layer` alone made, and the labels placed.
 * `before` are layers that draw ahead of it, for what it has to keep clear of.
 */
export function render(layer: Layer, src: LayerSource, ms: number, o: Partial<SceneOptions> = {}, before: Layer[] = []) {
  const { calls, ctx } = recorder();
  const own: string[] = [];
  const spy: Layer = {
    ...layer,
    prepare: (source) => {
      const prepared = layer.prepare(source);
      if (!prepared) return null;
      const draw = Object.entries(prepared.draw).map(([pass, paint]) => {
        const watched = (f: LayerFrame) => {
          const from = calls.length;
          paint(f);
          own.push(...calls.slice(from));
        };
        return [pass, watched];
      });
      return { id: prepared.id, draw: Object.fromEntries(draw) };
    },
  };
  const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400);
  const units = [...src.units.values()];
  const drawn = drawScene(ctx, {
    view, floor: 1, frame: buildFrame(units, ms, 1, view, true), marks: [],
    layers: { ...DEFAULT_LAYERS, trails: true, names: true, shields: true, tanks: true, drops: true },
    followKey: null, reducedMotion: false, palette: PALETTE, hoverKey: null, placer: new LabelPlacer(), now: 0,
    overlay: buildOverlay(src, [...before, spy]),
    ...o,
  }); // prettier-ignore
  return { calls: own, labels: drawn?.labels ?? [], texts: (drawn?.labels ?? []).map((l) => l.text), view };
}

export const arcs = (calls: readonly string[]) => calls.filter((c) => c.startsWith("arc(")).map((c) => c.slice(4, -1).split(",").map(Number));
export const words = (calls: readonly string[]) => calls.filter((c) => c.startsWith("fillText(")).map((c) => c.slice(9, -1).split(",")[0]!);
