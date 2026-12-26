// apps/web/src/components/replay/draw-selection.ts
//
// The selected moment on the floor, drawn over the frame (draw.ts) while its spots are visible (selection.ts,
// `spotsVisibleAt`): a ring in the accent colour at each of its places, the player charged as a dashed ring with
// their name, and for a failure judged by position a dashed line from the hit to the player charged with the distance
// the rule measured written on it (failure-geometry.ts; the record's number, never the drawn length). Spots on another
// floor are not drawn. `placeSelection` works out the screen positions, so the stage can report them to tests and the
// drawing stays a plain paint of them.

import type { Palette } from "./draw";
import { distanceLabel } from "./failure-geometry";
import type { View } from "./floor";
import type { Box } from "./labels";
import { textWidth } from "./layers/paint";
import { spotsVisibleAt, type Selection, type SpotRole } from "./selection";

export interface PlacedSpot {
  role: SpotRole;
  label: string | null;
  sx: number;
  sy: number;
}

export interface PlacedSelection {
  spots: PlacedSpot[];
  line: { x1: number; y1: number; x2: number; y2: number } | null;
  /** The distance label and where it is written; null without a judged distance on this floor. */
  distance: { text: string; sx: number; sy: number } | null;
}

/** The selection's spots, line and distance in screen pixels on `floor` at `ms`; null when nothing is drawn. */
export function placeSelection(
  selection: Selection | null,
  ms: number,
  floor: number,
  view: Pick<View, "toScreen">,
  withDistance: boolean,
): PlacedSelection | null {
  if (!selection || !spotsVisibleAt(selection, ms)) return null;
  const spots = selection.spots
    .filter((s) => s.place.uimap_id === floor)
    .map((s) => {
      const [sx, sy] = view.toScreen(s.place.x, s.place.y);
      return { role: s.role, label: s.label, sx, sy };
    });
  const g = withDistance ? selection.geometry : null;
  let line: PlacedSelection["line"] = null;
  if (g?.line && g.line.from.uimap_id === floor) {
    const [x1, y1] = view.toScreen(g.line.from.x, g.line.from.y);
    const [x2, y2] = view.toScreen(g.line.to.x, g.line.to.y);
    line = { x1, y1, x2, y2 };
  }
  let distance: PlacedSelection["distance"] = null;
  if (g?.labelAt && g.labelAt.uimap_id === floor) {
    const [sx, sy] = view.toScreen(g.labelAt.x, g.labelAt.y);
    distance = { text: distanceLabel(g.distanceYd), sx, sy };
  }
  if (!spots.length && !line && !distance) return null;
  return { spots, line, distance };
}

const SPOT_R = 19;
const TAG_FONT = "11px 'IBM Plex Sans', sans-serif";
const DISTANCE_FONT = "12px 'IBM Plex Mono', monospace";
/** Above the line's middle (or the spot), so it never covers a dot. */
const distanceY = (placed: PlacedSelection, sy: number) => (placed.line ? sy - 16 : sy - SPOT_R - 26);

/** Where the selection's words are, for the layers' labels to keep clear of (labels.ts). */
export function selectionBoxes(ctx: CanvasRenderingContext2D, placed: PlacedSelection | null): Box[] {
  if (!placed) return [];
  const boxes: Box[] = [];
  const box = (x: number, y: number, w: number, h: number) => boxes.push({ x: x - w / 2, y: y - h / 2, w, h });
  for (const s of placed.spots) {
    if (s.role === "blamed" && s.label) box(s.sx, s.sy - SPOT_R - 10, textWidth(ctx, TAG_FONT, chargedTag(s.label)) + 4, 14);
  }
  if (placed.distance) {
    const { text, sx, sy } = placed.distance;
    box(sx, distanceY(placed, sy), textWidth(ctx, DISTANCE_FONT, text) + 12, 20);
  }
  return boxes;
}

const chargedTag = (name: string) => `${name} · charged`;

export function drawSelection(ctx: CanvasRenderingContext2D, placed: PlacedSelection | null, p: Palette) {
  if (!placed) return;
  ctx.globalAlpha = 1;
  if (placed.line) {
    ctx.strokeStyle = p.bad;
    ctx.lineWidth = 1.5;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(placed.line.x1, placed.line.y1);
    ctx.lineTo(placed.line.x2, placed.line.y2);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  for (const s of placed.spots) {
    ctx.strokeStyle = p.acc;
    ctx.lineWidth = 2;
    if (s.role === "blamed") ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.arc(s.sx, s.sy, SPOT_R, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);
    if (s.role === "blamed" && s.label) tag(ctx, chargedTag(s.label), s.sx, s.sy - SPOT_R - 10, p.acc, p);
  }
  if (placed.distance) {
    const { text, sx, sy } = placed.distance;
    ctx.font = DISTANCE_FONT;
    const w = ctx.measureText(text).width + 12;
    const y = distanceY(placed, sy);
    ctx.fillStyle = p.s2;
    ctx.strokeStyle = p.bad;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.rect(sx - w / 2, y - 10, w, 20);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = p.bad;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, sx, y);
  }
}

function tag(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, colour: string, p: Palette) {
  ctx.font = TAG_FONT;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 3;
  ctx.strokeStyle = p.bg;
  ctx.strokeText(text, x, y);
  ctx.fillStyle = colour;
  ctx.fillText(text, x, y);
}

/** What the canvas reports about the drawn selection (`data-spots`), for tests: roles and rounded screen points. */
export function describePlaced(placed: PlacedSelection | null): string {
  if (!placed) return "[]";
  return JSON.stringify(placed.spots.map((s) => ({ role: s.role, x: Math.round(s.sx), y: Math.round(s.sy) })));
}

/** The drawn distance's text (`data-distance`), or "" without one. */
export function describeDistance(placed: PlacedSelection | null): string {
  return placed?.distance?.text ?? "";
}
