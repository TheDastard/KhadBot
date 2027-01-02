// apps/web/src/components/replay/layers/layer.ts
//
// What a layer on the replay's floor is. Each switch of the Layers tab that draws from the pull's scene
// (`GET .../scene`) is one file here, listed in index.ts:
//
//   - `prepare` runs once per scene and picks out what the layer draws, so a frame only looks things up. Null when the
//     pull has nothing for it.
//   - `draw` paints one moment, in the passes it needs. Passes go bottom to top: `ground` (areas and rings on the floor),
//     the hit and death marks, `under` (rings and lines behind the units), the units, `over` (bars and badges on them),
//     `hud` (boxes in the corners), then every label, then the selected moment. Within a pass, index.ts's order.
//
// Rules a layer keeps:
//   - It never writes on the floor itself: `label()` asks for words, and labels.ts finds them a place. Text inside a
//     badge, bar or box is the layer's own, and it reports the shape with `solid()`, or has `clear()` or `corner()`
//     find it a place, so nothing covers it.
//   - It draws by the scene's fields and classes of mechanic, never by a boss, an encounter or an ability ID.
//   - What isn't sure looks different without relying on colour: dashed (paint.ts, `sure`). What isn't known isn't drawn.

import type { ApiGet, Schema } from "@khadbot/api-client";

import type { Palette } from "../floor/draw";
import type { Box, LabelRequest } from "../labels";
import type { PullTimelineData } from "../moments/marks";
import type { LayerId } from "../settings";
import type { PullPositionsData, Unit, UnitAt } from "../tracks";

export type SceneData = ApiGet<"/v1/reports/{code}/pulls/{fight}/scene">;
export type PlayerCastsData = ApiGet<"/v1/reports/{code}/pulls/{fight}/scene/casts">;
export type SceneSection = SceneData["gaps"][number]["section"];
export type Spot = Schema<"Spot">;
/** A unit as the scene names it: a player's actor ID, or an actor and its instance. */
export type UnitRef = number | Schema<"Unit">;

/** Display names, for labels. */
export interface LayerNames {
  spell: (abilityId: number) => string;
  mechanic: (mechanicId: string) => string;
  /** A player, boss or add, the ones without a place included. */
  unit: (unit: UnitRef) => string;
}

export interface LayerSource {
  scene: SceneData;
  positions: PullPositionsData;
  timeline: PullTimelineData;
  units: ReadonlyMap<string, Unit>;
  names: LayerNames;
  /** The followed player's casts, for a layer that `follows`; null while nobody is followed or they load. */
  followed: PlayerCastsData | null;
}

export type Pass = "ground" | "under" | "over" | "hud";
export type Corner = "top-left" | "bottom-left" | "bottom-right";

/** A unit at a moment, in css pixels. */
export interface UnitPoint {
  x: number;
  y: number;
  unit: Unit;
  at: UnitAt;
}

/** One moment on the floor being drawn. */
export interface LayerFrame {
  ctx: CanvasRenderingContext2D;
  /** The playhead, ms from fight start. */
  ms: number;
  palette: Palette;
  /** Draw still shapes in place of pulses and sweeps. */
  reducedMotion: boolean;
  width: number;
  height: number;
  zoom: number;
  pxPerYd: number;
  followKey: string | null;
  /** Whether a layer is switched on and has something in this pull. */
  shows: (id: LayerId) => boolean;
  /** Where a unit is, or was at `ms`; null when the log doesn't place it then, or places it on another floor. */
  unitAt: (unit: UnitRef, ms?: number) => UnitPoint | null;
  /** A place on the drawn floor in css pixels; null without one, or on another floor. */
  spot: (spot: Spot | null | undefined) => readonly [number, number] | null;
  /** How far a unit's marker reaches from its middle, its rings included. */
  radius: (unit: UnitRef) => number;
  /** How bright the lens leaves a unit: below 1 for a player it dims. */
  alpha: (unit: UnitRef) => number;
  label: (label: LabelRequest) => void;
  /** Keep every label off this box. */
  solid: (box: Box) => void;
  /** `box` moved up or down to the nearest free place, and kept free from then on: a bar under a marker. */
  clear: (box: Box, direction: "up" | "down") => Box;
  /** Whether nothing has taken any of this box yet. */
  free: (box: Box) => boolean;
  /** A box in a corner, stacked on the ones already there, and kept free from then on. */
  corner: (corner: Corner, w: number, h: number) => Box;
}

export interface LayerSpec<T> {
  id: LayerId;
  /** The scene's sections it can't do without, to tell "none in this pull" from "not recorded". */
  sections: readonly SceneSection[];
  /** It draws the followed player's casts, which are fetched only for such a layer. */
  follows?: boolean;
  prepare: (source: LayerSource) => T | null;
  draw: Partial<Record<Pass, (data: T, f: LayerFrame) => void>>;
}

/** A layer with its prepared data inside. */
export interface PreparedLayer {
  id: LayerId;
  draw: Partial<Record<Pass, (f: LayerFrame) => void>>;
}

export interface Layer {
  id: LayerId;
  sections: readonly SceneSection[];
  follows: boolean;
  /** Whether it draws anything yet; one that doesn't has no switch. */
  built: boolean;
  prepare: (source: LayerSource) => PreparedLayer | null;
}

export function defineLayer<T>(spec: LayerSpec<T>): Layer {
  const passes = Object.entries(spec.draw) as Array<[Pass, (data: T, f: LayerFrame) => void]>;
  return {
    id: spec.id,
    sections: spec.sections,
    follows: spec.follows ?? false,
    built: passes.length > 0,
    prepare: (source) => {
      const data = spec.prepare(source);
      if (data === null) return null;
      return { id: spec.id, draw: Object.fromEntries(passes.map(([pass, draw]) => [pass, (f: LayerFrame) => draw(data, f)])) };
    },
  };
}
