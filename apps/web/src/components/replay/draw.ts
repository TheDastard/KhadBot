// apps/web/src/components/replay/draw.ts
//
// One frame of the replay on a 2D canvas, with no rendering library. `buildFrame` places every unit on the drawn floor
// at the playhead (tracks.ts); `drawScene` paints everything over the floor (floor-cache.ts) in one order, bottom to
// top: the scene layers' ground, the marks (layers/marks.ts), the layers under the units, the units (layers/units.ts),
// the layers over them and their boxes, then every label (labels.ts). `hitTest` finds what is under the pointer from
// the frame just drawn. Colours are the dashboard's tokens read from CSS (`readPalette`), so both themes work and no
// colour is written here.

import type { View } from "./floor";
import type { Box, LabelPlacer } from "./labels";
import { OverlayPainter, type Drawn } from "./layers/frame";
import type { Overlay } from "./layers/index";
import { CAST_R, casterMark, castRings, drawMarks, HIT_R } from "./layers/marks";
import { drawUnits, npcRadius, RING_R } from "./layers/units";
import { castRadius, type ActiveMark } from "./marks";
import type { NpcPortrait } from "./portraits";
import type { Layers } from "./settings";
import { healthAt, npcAt, playerAt, type NpcAt, type NpcMark, type Unit, type UnitAt } from "./tracks";

export {
  ADD_PORTRAIT_R, ADD_R, BOSS_PORTRAIT_R, BOSS_R, DOT_R, initials, INITIALS_ZOOM, npcNameLabels, npcRadius, playerLabel, RING_R,
} from "./layers/units"; // fmt: skip

export interface Palette {
  bg: string;
  /** The disc behind an NPC's portrait, dark in both themes. */
  portrait: string;
  s1: string;
  s2: string;
  s3: string;
  ink: string;
  mut: string;
  line: string;
  acc: string;
  bad: string;
  warn: string;
  info: string;
  ok: string;
  /** The quality scale's purple: crowd control, and a third count in a merge. */
  cc: string;
  /** By lowercase class name (`deathknight`). */
  cls: Record<string, string>;
}

const CLASSES = [
  "deathknight", "demonhunter", "druid", "evoker", "hunter", "mage", "monk", "paladin", "priest", "rogue", "shaman",
  "warlock", "warrior",
]; // fmt: skip

/** The tokens the canvas draws with, from the element's computed style (so the theme on <html> applies). */
export function readPalette(el: Element): Palette {
  const css = getComputedStyle(el);
  const v = (name: string) => css.getPropertyValue(`--${name}`).trim();
  return {
    bg: v("bg"),
    portrait: v("portrait"),
    s1: v("s1"),
    s2: v("s2"),
    s3: v("s3"),
    ink: v("ink"),
    mut: v("mut"),
    line: v("line"),
    acc: v("acc"),
    bad: v("bad"),
    warn: v("warn"),
    info: v("info"),
    ok: v("ok"),
    cc: v("q-epic-text"),
    cls: Object.fromEntries(CLASSES.map((c) => [c, v(`cls-${c}`)])),
  };
}

// ---------------------------------------------------------------------------
// The frame
// ---------------------------------------------------------------------------

export interface Placed {
  unit: Unit;
  /** An NPC's is an `NpcAt` (fresh, stale or dead, and its death). */
  at: UnitAt & Partial<Pick<NpcAt, "state" | "deathMs">>;
  sx: number;
  sy: number;
  /** Players: health percent at the playhead, null without a series. */
  health: number | null;
}

export interface Frame {
  ms: number;
  players: Placed[];
  npcs: Placed[];
}

/** Every unit with a sample at or before `ms` on `floor`, placed in `view`. */
export function buildFrame(units: readonly Unit[], ms: number, floor: number, view: View, withNpcs: boolean): Frame {
  const players: Placed[] = [];
  const npcs: Placed[] = [];
  for (const unit of units) {
    if (unit.kind === "npc" && !withNpcs) continue;
    const at = unit.kind === "player" ? playerAt(unit, ms) : npcAt(unit, ms);
    if (!at || at.uimapId !== floor) continue;
    const [sx, sy] = view.toScreen(at.x, at.y);
    const placed = { unit, at, sx, sy, health: unit.kind === "player" ? healthAt(unit, ms) : null };
    (unit.kind === "player" ? players : npcs).push(placed);
  }
  return { ms, players, npcs };
}

// ---------------------------------------------------------------------------
// Everything on the floor
// ---------------------------------------------------------------------------

export interface SceneOptions {
  view: View;
  floor: number;
  frame: Frame;
  marks: readonly ActiveMark[];
  layers: Layers;
  followKey: string | null;
  reducedMotion: boolean;
  palette: Palette;
  /** The NPC under the pointer, whose sample age or death is written beside it. */
  hoverKey: string | null;
  /** The players the lens keeps bright (lenses.ts); the rest are dimmed. Null or absent: nobody dimmed. */
  keeps?: ReadonlySet<string> | null;
  /** The floor's zoom (1 to 4); initials show at `INITIALS_ZOOM` and above. Absent: 1. */
  zoom?: number;
  /** The player pointed at on the floor or on their raid frame, ringed and named. */
  linkedKey?: string | null;
  /** Players ringed like the followed one and named, by unit key. */
  ringed?: ReadonlySet<string> | null;
  /** How each NPC is marked (tracks.ts `npcMarks`); an NPC missing from it is drawn as a plain add. */
  npcMarks?: ReadonlyMap<string, NpcMark>;
  /** The portrait of each NPC that has one, by unit key (portraits.ts), drawn in a disc instead of its shape. */
  npcPortraits?: ReadonlyMap<string, NpcPortrait>;
  /** The boss's journal portrait, drawn inside its disc when it has none in `npcPortraits`; null or absent: the plain disc. */
  bossImage?: HTMLImageElement | null;
  /** The pull's layers (layers/index.ts); null or absent without its scene. */
  overlay?: Overlay | null;
  /** Finds the layers' labels their places, and remembers them between frames. */
  placer?: LabelPlacer;
  /** `performance.now()`, for labels that slide. */
  now?: number;
  /** Boxes on the floor that labels avoid: the page's own buttons, the selected moment's words. */
  keepClear?: readonly Box[];
  /** Collects where the names beside units and marks are; `drawScene` sets it when there are layers. */
  names?: Box[];
}

/** Everything over the floor. With no overlay, only the marks and the units. */
export function drawScene(ctx: CanvasRenderingContext2D, scene: SceneOptions): Drawn | null {
  if (!scene.overlay?.layers.length) {
    drawMarks(ctx, scene);
    drawUnits(ctx, scene);
    return null;
  }
  const names: Box[] = [];
  const o = { ...scene, names };
  const layers = new OverlayPainter(ctx, o, scene.overlay, names);
  layers.pass("ground");
  drawMarks(ctx, o);
  layers.pass("under");
  drawUnits(ctx, o);
  layers.pass("over");
  layers.pass("hud");
  return layers.labels();
}

// ---------------------------------------------------------------------------
// What is under the pointer
// ---------------------------------------------------------------------------

export type Hit =
  | { kind: "mark"; mark: ActiveMark["mark"] }
  | { kind: "player"; placed: Placed }
  /** `mark` is the enemy cast a click on this enemy selects; hovering it still shows the enemy. */
  | { kind: "npc"; placed: Placed; mark?: ActiveMark["mark"] };

/**
 * What a click at (`sx`, `sy`) lands on: a drawn hit, death or enemy cast mark first (they sit under the players they name), then
 * the nearest player dot, then a cast's caster where no ring is drawn, then an NPC; null for the floor.
 */
export function hitTest(
  o: Pick<SceneOptions, "view" | "frame" | "marks" | "layers" | "floor" | "npcPortraits" | "zoom" | "overlay"> & { reducedMotion?: boolean },
  sx: number,
  sy: number,
): Hit | null {
  const near = (x: number, y: number, r: number) => (x - sx) ** 2 + (y - sy) ** 2 <= r * r;
  let best: Hit | null = null;
  let bestD = Infinity;
  for (const pl of o.frame.players) {
    const d = (pl.sx - sx) ** 2 + (pl.sy - sy) ** 2;
    if (d <= RING_R * RING_R && d < bestD) {
      best = { kind: "player", placed: pl };
      bestD = d;
    }
  }
  // A mark wins only on its ring, so the dot inside it can still be followed.
  for (let i = o.marks.length - 1; i >= 0; i--) {
    const { mark } = o.marks[i]!;
    if (!mark.place || mark.place.uimap_id !== o.floor) continue;
    if (mark.kind === "cast" && !castRings(o)) continue;
    if ((mark.kind === "hit" || mark.kind === "failure") && !o.layers.hits) continue;
    const [x, y] = o.view.toScreen(mark.place.x, mark.place.y);
    const r =
      mark.kind === "death"
        ? HIT_R + 2
        : mark.kind === "cast"
          ? castRadius(o.marks[i]!.ageMs, CAST_R, o.reducedMotion ?? false)
          : HIT_R;
    const d = Math.sqrt((x - sx) ** 2 + (y - sy) ** 2);
    if (Math.abs(d - r) <= 4 || (!best && d <= r)) return { kind: "mark", mark };
  }
  if (best) return best;
  const npc = o.frame.npcs.find((n) => near(n.sx, n.sy, npcRadius(n, o) + 2));
  const cast = casterMark(o, sx, sy, npc ? { sx: npc.sx, sy: npc.sy, r: npcRadius(npc, o) } : null);
  if (npc) return { kind: "npc", placed: npc, ...(cast && { mark: cast }) };
  return cast ? { kind: "mark", mark: cast } : null;
}
