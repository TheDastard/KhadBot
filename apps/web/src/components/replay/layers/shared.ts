// apps/web/src/components/replay/layers/shared.ts
//
// What more than one file on the floor means the same thing by: the units' marker sizes, the corner boxes' places and
// the summary box, and the numbers two layers have to agree on.

import type { Placed, SceneOptions } from "../floor/draw";
import type { Box } from "../labels";

import type { LayerFrame } from "./layer";
import { boxFill, sans, STRIPE_W, textWidth } from "./paint";

export const RING_R = 10.5;
export const FOLLOW_R = 15;
export const LINKED_R = 18;
/** An add's marker, centre to corner. */
export const ADD_R = 10;
/** The boss's disc. */
export const BOSS_R = 18;
/**
 * The disc of an add and of a boss drawn with their own portrait: the creature's real radius on the floor, but at least
 * `min` px, large enough to recognise it, and at most `max` px, which grows with the zoom as the floor does.
 */
export const ADD_PORTRAIT_R = { min: 14, max: 20 };
export const BOSS_PORTRAIT_R = { min: 22, max: 40 };

/** An NPC's marker radius, for drawing, labels and hit-testing. */
export function npcRadius(n: Pick<Placed, "unit">, o: Pick<SceneOptions, "npcPortraits" | "view" | "zoom">): number {
  const portrait = o.npcPortraits?.get(n.unit.key);
  if (!portrait) return n.unit.boss ? BOSS_R : ADD_R;
  const { min, max } = n.unit.boss ? BOSS_PORTRAIT_R : ADD_PORTRAIT_R;
  return Math.max(min, Math.min(max * (o.zoom ?? 1), (portrait.radiusYd ?? 0) * o.view.pxPerYd));
}

/** Below this width, as on the pop-up's floor or a narrow window, a corner box keeps to a line or two. */
export const SMALL_W = 500;
/** From the floor's edges to the boxes in the corners. */
export const CORNER_INSET = 10;

const BOX_FONT = sans(13, 600);
const BOX_PAD = 10;
const BOX_GAP = 14;
const BOX_H = 42;

export type BoxTone = "ink" | "mut" | "ok" | "bad" | "warn";

/** A summary box in the top left corner: a title, and counts under it, each in its tone. */
export function summaryBox(f: LayerFrame, title: string, parts: ReadonlyArray<readonly [string, BoxTone]>): Box {
  const { ctx, palette: p } = f;
  const widths = parts.map(([text]) => textWidth(ctx, BOX_FONT, text));
  const row = widths.reduce((sum, w) => sum + w, 0) + BOX_GAP * Math.max(0, parts.length - 1);
  const box = f.corner("top-left", Math.ceil(Math.max(textWidth(ctx, BOX_FONT, title), row)) + 2 * BOX_PAD + STRIPE_W, BOX_H);
  ctx.save();
  boxFill(ctx, p, box, parts.some(([, tone]) => tone === "bad") ? p.bad : p.ok);
  ctx.font = BOX_FONT;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  const x = box.x + STRIPE_W + BOX_PAD;
  ctx.fillStyle = p.ink;
  ctx.fillText(title, x, box.y + 12);
  let at = x;
  parts.forEach(([text, tone], i) => {
    ctx.fillStyle = p[tone];
    ctx.fillText(text, at, box.y + 30);
    at += widths[i]! + BOX_GAP;
  });
  ctx.restore();
  return box;
}

/** How long the target, the hits (casts.ts) and a frontal (frontals.ts) stay after a finish. */
export const AFTER_FINISH_MS = 1200;
/** A dispel that takes this many at once is one group dispel (dispels.ts tells it as one; feed.ts lists it). */
export const GROUP_DISPEL = 3;
/** More players than this is the raid: no ring on each hit (casts.ts), no circle round a soak's group (soaks.ts). */
export const MANY_HIT = 6;
