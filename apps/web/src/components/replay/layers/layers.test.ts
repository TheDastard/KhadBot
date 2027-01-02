import { describe, expect, it, vi } from "vitest";

import type { Schema } from "@khadbot/api-client";

import { buildFrame, drawScene, hitTest, type Palette, type SceneOptions } from "../floor/draw";
import { makeView } from "../floor-geometry";
import { LabelPlacer, overlaps, type Box } from "../labels";
import type { ActiveMark } from "../moments/marks";
import { DEFAULT_LAYERS } from "../settings";
import type { Unit } from "../tracks";
import { buildLayerNames } from "../use-scene";

import { aimAt, type SceneAim } from "./aim";
import { buildOverlay, layerNote, layerNotes, SCENE_LAYERS } from "./index";
import { defineLayer, type LayerFrame, type LayerSource, type LayerSpec, type SceneData } from "./layer";

const unit = (key: string, kind: "player" | "npc", x: number, y: number, map = 1): Unit => ({
  key, actorId: Number(key.split(":")[0]), instance: null, name: `U${key}`, kind, className: null,
  track: { t_ms: [0, 1000], x: [x, x + 10], y: [y, y], uimap_id: [map, map] }, health: { t_ms: [0], pct: [50] }, deaths: [],
}); // prettier-ignore
const units = [unit("1", "player", 50, 50), unit("2", "player", 60, 60), unit("9:2", "npc", 20, 20), unit("4", "player", 5, 5, 2)];

const scene = (o: Partial<SceneData> = {}) =>
  ({ gaps: [], unplaced_units: [], casts: [], grips: [], placed: [], utility: [], dispels: [], control: [], enemy_control: [], bursts: [], ...o }) as unknown as SceneData;
const source = (o: Partial<SceneData> = {}): LayerSource => ({
  scene: scene(o),
  positions: {} as LayerSource["positions"],
  timeline: {} as LayerSource["timeline"],
  units: new Map(units.map((u) => [u.key, u])),
  names: { spell: String, mechanic: String, unit: String },
  followed: null,
});

/** A canvas that writes down every call. */
function recorder() {
  const calls: string[] = [];
  const ctx = new Proxy({} as Record<string, unknown>, {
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
  });
  return { calls, ctx: ctx as unknown as CanvasRenderingContext2D };
}

const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400); // 4 px a yard
const cast: ActiveMark = {
  mark: { id: "c", kind: "cast", tMs: 0, place: { x: 20, y: 20, uimap_id: 1, sample_age_ms: 0 }, ref: null, cluster: null, label: "Launch" } as unknown as ActiveMark["mark"],
  ageMs: 0,
  opacity: 1,
};
const options = (o: Partial<SceneOptions> = {}): SceneOptions => ({
  view, floor: 1, frame: buildFrame(units, 0, 1, view, true), marks: [cast], layers: DEFAULT_LAYERS, followKey: "1", reducedMotion: false,
  palette: { cls: {}, ink: "ink", warn: "warn" } as Palette, hoverKey: null, placer: new LabelPlacer(), now: 0, ...o,
}); // prettier-ignore

const layer = (draw: LayerSpec<string>["draw"], id: "grips" | "casts" | "placed" = "grips") => defineLayer({ id, sections: [id], prepare: () => "data", draw });
/** Draw one frame with a layer that hands its `LayerFrame` to `look`. */
function during(look: (f: LayerFrame) => void, o: Partial<SceneOptions> = {}) {
  const { ctx } = recorder();
  return drawScene(ctx, options({ overlay: buildOverlay(source(), [layer({ over: (_, f) => look(f) })]), ...o }));
}

describe("a floor with layers", () => {
  it("is drawn exactly as without them when the scene has nothing for any", () => {
    const without = recorder();
    const withNone = recorder();
    drawScene(without.ctx, options());
    drawScene(withNone.ctx, options({ overlay: buildOverlay(source(), SCENE_LAYERS) }));
    expect(withNone.calls).toEqual(without.calls);
  });
  it("runs the passes in order, and only of layers switched on", () => {
    const order: string[] = [];
    const overlay = buildOverlay(source(), [
      layer({ hud: () => order.push("hud"), ground: (d) => order.push(`ground ${d}`), over: () => order.push("over"), under: () => order.push("under") }),
      layer({ ground: () => order.push("placed") }, "placed"),
    ]);
    drawScene(recorder().ctx, options({ overlay, layers: { ...DEFAULT_LAYERS, placed: false } }));
    expect(order).toEqual(["ground data", "under", "over", "hud"]);
  });
  it("prepares once, and leaves out a layer with nothing in this pull", () => {
    const prepare = vi.fn(() => null);
    expect(buildOverlay(source(), [defineLayer({ id: "grips", sections: [], prepare, draw: { over: () => undefined } })]).layers).toEqual([]);
    expect(prepare).toHaveBeenCalledTimes(1);
  });
  it("gives up the old cast rings once the casts layer draws", () => {
    const overlay = buildOverlay(source(), [layer({ over: () => undefined }, "casts")]);
    const { calls, ctx } = recorder();
    drawScene(ctx, options({ overlay }));
    expect(calls.join()).not.toContain("Launch cast");
    const [x, y] = view.toScreen(20, 20);
    const at = (o: SceneOptions) => hitTest(o, x + 20, y);
    expect(at(options())).toMatchObject({ kind: "mark" });
    expect(at(options({ overlay }))).not.toMatchObject({ kind: "mark" });
  });
});

describe("what a layer is given", () => {
  it("places units and spots, at the playhead or another moment, on this floor only", () => {
    during((f) => {
      expect(f.unitAt(1)).toMatchObject({ x: 200, y: 200 });
      expect(f.unitAt(1, 1000)).toMatchObject({ x: 200, y: 160 });
      expect(f.unitAt({ actor_id: 9, instance: 2 })).toMatchObject({ unit: { key: "9:2" } });
      expect(f.unitAt(4)).toBeNull();
      expect(f.unitAt(77)).toBeNull();
      expect(f.spot({ x: 50, y: 50, uimap_id: 1 })).toEqual([200, 200]);
      expect(f.spot({ x: 50, y: 50, uimap_id: 2 })).toBeNull();
      expect(f.spot(null)).toBeNull();
    });
  });
  it("tells how bright the lens leaves a player, never an enemy", () => {
    during((f) => expect([f.alpha(1), f.alpha(2), f.alpha({ actor_id: 9, instance: 2 })]).toEqual([1, 0.2, 1]), { keeps: new Set(["1"]) });
  });
  it("moves a bar clear of the ones there, and stacks boxes in a corner", () => {
    during((f) => {
      const bar: Box = { x: 100, y: 100, w: 80, h: 20 };
      const bars = [f.clear(bar, "down"), f.clear({ ...bar, x: 120 }, "down"), f.clear({ ...bar, x: 300 }, "down")];
      expect(bars.map((b) => b.y)).toEqual([100, 122, 100]);
      const boxes = [f.corner("bottom-left", 100, 30), f.corner("bottom-left", 60, 30)];
      expect(overlaps(boxes[0]!, boxes[1]!)).toBe(false);
      expect(boxes[1]!.y).toBeLessThan(boxes[0]!.y);
    });
  });
  it("writes its labels clear of names, badges and the followed player", () => {
    let badge: Box | null = null;
    const drawn = during((f) => {
      const p = f.unitAt(1)!;
      badge = { x: p.x - 20, y: p.y - 32, w: 40, h: 14 };
      f.solid(badge);
      f.label({ key: "a", what: "Gripped", x: p.x, y: p.y, gap: f.radius(1), tone: "info", priority: 2 });
    });
    expect(drawn!.labels.map((l) => l.text)).toEqual(["Gripped"]);
    const { box } = drawn!.labels[0]!;
    expect(overlaps(box, badge!)).toBe(false);
    expect(overlaps(box, { x: 180, y: 217, w: 40, h: 14 })).toBe(false); // the player's name, 24 px under them
    expect(overlaps(box, { x: 185, y: 185, w: 30, h: 30 })).toBe(false);
  });
});

describe("what a switch says of a pull", () => {
  const grips = { sections: ["grips" as const] };
  const gap = (reason: "truncated" | "not_recorded") => [{ section: "grips" as const, reason, partial: false }];
  it("tells none, not recorded and cut short apart, and nothing when all is there", () => {
    expect(layerNote(grips, scene())).toBe("None in this pull");
    expect(layerNote(grips, scene({ gaps: gap("not_recorded") }))).toBe("Not recorded for this pull");
    expect(layerNote(grips, scene({ gaps: gap("truncated") }))).toBe("Cut short: later ones weren't loaded");
    expect(layerNote(grips, scene({ grips: [{}] as SceneData["grips"] }))).toBeNull();
    expect(layerNote({ sections: ["casts"] }, scene({ gaps: gap("not_recorded"), casts: [{}] as SceneData["casts"] }))).toBeNull();
  });
  it("covers the layers that are drawn", () => {
    expect(layerNotes(scene(), [layer({ over: () => undefined })])).toEqual({ grips: "None in this pull" });
    expect(layerNotes(scene(), [layer({})])).toEqual({});
  });
});

describe("a frontal's aim", () => {
  const aim = (o: Partial<Schema<"SceneAim">> = {}) => ({ player_id: 7, preview_from_ms: 1000, settled_from_ms: 3000, settled_heading: 1.5, ...o }) as SceneAim;
  it("follows its target as a preview, then is settled", () => {
    expect([500, 1000, 2999, 3000].map((ms) => aimAt(aim(), ms)?.kind)).toEqual([undefined, "preview", "preview", "settled"]);
    expect(aimAt(aim(), 3000)).toEqual({ kind: "settled", heading: 1.5 });
  });
  it("shows nothing before the finish when only the caster's facing tells", () => {
    expect(aimAt(aim({ player_id: null, preview_from_ms: null }), 2999)).toBeNull();
  });
});

describe("names for labels", () => {
  it("come from the log, the units and the ones the log never places", () => {
    const names = buildLayerNames(
      source().units,
      { unplaced_units: [{ actor_id: 30, instance: 1, name: "Totem", game_id: null }] },
      { code: "x", abilities: [{ id: 5, name: "Rescue" }] },
      { spell: (id) => `#${id}`, mechanic: String },
    );
    expect([names.spell(5), names.spell(6)]).toEqual(["Rescue", "#6"]);
    expect([names.unit(1), names.unit({ actor_id: 30, instance: 1 }), names.unit(99)]).toEqual(["U1", "Totem", "Unknown"]);
  });
});

it("draws the stack and tank badges before the cast bars, which step round them", () => {
  const order = SCENE_LAYERS.map((l) => l.id);
  for (const id of ["lethal", "tanks"] as const) expect(order.indexOf(id)).toBeLessThan(order.indexOf("casts"));
});
