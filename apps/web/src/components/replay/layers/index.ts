// apps/web/src/components/replay/layers/index.ts
//
// Every layer drawn from the pull's scene, bottom to top within a pass (layer.ts), and what a floor draws of one pull.

import type { LayerId } from "../settings";
import type { Unit } from "../tracks";

import { bursts } from "./bursts";
import { casts } from "./casts";
import { control } from "./control";
import { dispels } from "./dispels";
import { drops } from "./drops";
import { feed } from "./feed";
import { followed } from "./followed";
import { frontals } from "./frontals";
import { grips } from "./grips";
import { kicks } from "./kicks";
import type { Layer, LayerSource, PreparedLayer, SceneData } from "./layer";
import { lethal } from "./lethal";
import { marked } from "./marked";
import { merges } from "./merges";
import { placed } from "./placed";
import { shields } from "./shields";
import { soaks } from "./soaks";
import { tanks } from "./tanks";

export const SCENE_LAYERS: readonly Layer[] = [
  placed,
  drops,
  frontals,
  bursts,
  soaks,
  grips,
  dispels,
  marked,
  merges,
  control,
  shields,
  followed,
  // The badges before the cast bars, which step round them.
  lethal,
  tanks,
  casts,
  kicks,
  feed,
];

/** Whether any layer draws from the scene yet; until one does, nothing is fetched for it. */
export const SCENE_NEEDED = SCENE_LAYERS.some((l) => l.built);
export const FOLLOWED_NEEDED = SCENE_LAYERS.some((l) => l.built && l.follows);

export function isBuilt(id: LayerId): boolean {
  return SCENE_LAYERS.some((l) => l.id === id && l.built);
}

// ---------------------------------------------------------------------------
// A pull's layers
// ---------------------------------------------------------------------------

/** What the stage draws over and under the units: the layers with something in this pull, bottom to top. */
export interface Overlay {
  layers: readonly PreparedLayer[];
  units: ReadonlyMap<string, Unit>;
}

export function buildOverlay(source: LayerSource, layers: readonly Layer[] = SCENE_LAYERS): Overlay {
  return { layers: layers.flatMap((l) => (l.built ? (l.prepare(source) ?? []) : [])), units: source.units };
}

/**
 * What a layer's switch says instead of its usual note when rows it draws from are missing or the pull has none;
 * nothing when all is there. A layer can still draw something when some of its rows were cut short.
 */
export function layerNote(layer: Pick<Layer, "sections">, scene: Pick<SceneData, "gaps"> & Partial<SceneData>): string | null {
  const gaps = scene.gaps.filter((g) => layer.sections.includes(g.section));
  const none = layer.sections.every((s) => {
    const rows = scene[s];
    return !Array.isArray(rows) || rows.length === 0;
  });
  if (gaps.some((g) => g.reason === "not_recorded")) return none ? "Not recorded for this pull" : "Partly recorded for this pull";
  if (gaps.length) return "Cut short: later ones weren't loaded";
  return layer.sections.length && none ? "None in this pull" : null;
}

/** The notes of every built layer that needs one, by layer. */
export function layerNotes(scene: SceneData, layers: readonly Layer[] = SCENE_LAYERS): Partial<Record<LayerId, string>> {
  const notes = layers.flatMap((l) => {
    const note = l.built ? layerNote(l, scene) : null;
    return note ? [[l.id, note] as const] : [];
  });
  return Object.fromEntries(notes);
}
