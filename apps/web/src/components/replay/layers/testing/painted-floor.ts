// apps/web/src/components/replay/layers/testing/painted-floor.ts
//
// For the tests of casts.ts and frontals.ts: a small floor with a boss, an add and four players, and a canvas that
// writes down what was painted, with the colour, dash and path each paint had. The floor is 100 yd square at 4 px a yard,
// X north (up) and Y west (left) as the positions route gives them, so world (50, 50) is pixel (200, 200).

import { buildFrame, type Palette, type SceneOptions } from "../../floor/draw";
import { makeView } from "../../floor-geometry";
import { LabelPlacer, type PlacedLabel } from "../../labels";
import { DEFAULT_LAYERS } from "../../settings";
import type { Unit } from "../../tracks";

import { OverlayPainter } from "../frame";
import { buildOverlay } from "../index";
import type { Layer, LayerSource, SceneData } from "../layer";

const TIMES = Array.from({ length: 31 }, (_, i) => i * 1000);

function unit(key: string, kind: "player" | "npc", x: number, y: number, more: Partial<Unit> = {}): Unit {
  const same = (v: number) => TIMES.map(() => v);
  return {
    key,
    actorId: Number(key),
    instance: null,
    name: `U${key}`,
    kind,
    className: null,
    track: { t_ms: TIMES, x: same(x), y: same(y), uimap_id: same(1) },
    health: { t_ms: [], pct: [] },
    deaths: [],
    ...more,
  };
}

/** From the boss: player 1 is 20 yd south, 2 is 20 yd east, 3 (a tank) by 2, 4 is 5 yd south; add 8 is 3 yd east. */
export const UNITS: readonly Unit[] = [
  unit("9", "npc", 50, 50, { boss: true }),
  unit("8", "npc", 50, 47),
  unit("1", "player", 30, 50),
  unit("2", "player", 50, 30),
  unit("3", "player", 52, 30, { role: "tank" }),
  unit("4", "player", 45, 50),
];

const SPELLS: Record<number, string> = { 100: "Ravage", 200: "Screech", 300: "Breath" };

export function source(scene: Record<string, unknown>): LayerSource {
  return {
    scene: { gaps: [], unplaced_units: [], casts: [], aims: [], mechanics: { frontals: {} }, ...scene } as unknown as SceneData,
    positions: {} as LayerSource["positions"],
    timeline: {} as LayerSource["timeline"],
    units: new Map(UNITS.map((u) => [u.key, u])),
    names: {
      spell: (id) => SPELLS[id] ?? String(id),
      mechanic: String,
      unit: (ref) => `U${typeof ref === "number" ? ref : ref.actor_id}`,
    },
    followed: null,
  };
}

export interface Paint {
  op: "fill" | "stroke" | "fillRect" | "strokeRect" | "fillText";
  style: string;
  dash: number[];
  alpha: number;
  width: number;
  /** A path's corners, or a rectangle's `[x, y, w, h]`, or a text's `[x, y]`. */
  at: number[][];
  text?: string;
  /** The radius of an arc in the path. */
  r?: number;
}

function canvas() {
  const paints: Paint[] = [];
  let state = { fillStyle: "", strokeStyle: "", lineWidth: 1, globalAlpha: 1, dash: [] as number[] };
  const stack: (typeof state)[] = [];
  let path: number[][] = [];
  let radius: number | undefined;
  const paint = (op: Paint["op"], style: string, at: number[][], text?: string) =>
    paints.push({ op, style, dash: state.dash, alpha: state.globalAlpha, width: state.lineWidth, at, text, r: radius });
  const calls: Record<string, (...a: never[]) => unknown> = {
    save: () => void stack.push({ ...state }),
    restore: () => void (state = stack.pop() ?? state),
    setLineDash: (dash: number[]) => void (state.dash = dash),
    beginPath: () => void ((path = []), (radius = undefined)),
    moveTo: (x: number, y: number) => void path.push([x, y]),
    lineTo: (x: number, y: number) => void path.push([x, y]),
    arc: (x: number, y: number, r: number) => void ((path = [...path, [x, y]]), (radius = r)),
    closePath: () => undefined,
    measureText: (text: string) => ({ width: 6 * text.length }),
    fill: () => void paint("fill", state.fillStyle, path),
    stroke: () => void paint("stroke", state.strokeStyle, path),
    fillRect: (x: number, y: number, w: number, h: number) => void paint("fillRect", state.fillStyle, [[x, y, w, h]]),
    strokeRect: (x: number, y: number, w: number, h: number) => void paint("strokeRect", state.strokeStyle, [[x, y, w, h]]),
    fillText: (text: string, x: number, y: number) => void paint("fillText", state.fillStyle, [[x, y]], text),
    strokeText: () => undefined,
  };
  const ctx = new Proxy({} as Record<string, unknown>, {
    get: (own, k: string) => calls[k] ?? (k in state ? state[k as keyof typeof state] : own[k]),
    set: (own, k: string, v) => {
      if (k in state) Object.assign(state, { [k]: v });
      else own[k] = v;
      return true;
    },
  });
  return { paints, ctx: ctx as unknown as CanvasRenderingContext2D };
}

const palette = { cls: {}, bg: "bg", s2: "s2", ink: "ink", mut: "mut", line: "line", bad: "bad", warn: "warn", info: "info", ok: "ok" }; // fmt: skip
const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400);

export interface Painted {
  paints: Paint[];
  labels: readonly PlacedLabel[];
}

/** What `layer` alone paints at `ms`, its labels placed; null when it has nothing for the scene. */
export function paint(layer: Layer, scene: Record<string, unknown>, ms: number, more: Partial<SceneOptions> = {}): Painted | null {
  const overlay = buildOverlay(source(scene), [layer]);
  if (!overlay.layers.length) return null;
  const { ctx, paints } = canvas();
  const options: SceneOptions = {
    view, floor: 1, frame: buildFrame(UNITS, ms, 1, view, true), marks: [], layers: DEFAULT_LAYERS, followKey: null,
    reducedMotion: false, palette: palette as unknown as Palette, hoverKey: null, placer: new LabelPlacer(), now: 0, ...more,
  }; // prettier-ignore
  const painter = new OverlayPainter(ctx, options, overlay, []);
  for (const pass of ["ground", "under", "over", "hud"] as const) painter.pass(pass);
  const before = paints.length;
  const { labels } = painter.labels();
  return { paints: paints.slice(0, before), labels };
}
