// apps/web/src/components/replay/layers/placed.ts
//
// Spells the raid placed (docs/encounter/replay-placed.md): each known spot, a ring where its size is settled, and its
// time left where its length is. A ring whose fit is loose is dashed. A cast with no spot gets no mark here, only its
// line in the feed; where its caster stood never stands in for it. One that is over at once fades where it was cast.

import { LABEL_PRIORITY } from "../labels";

import { defineLayer, type LayerFrame, type LayerSource, type SceneData } from "./layer";
import { ring } from "./paint";

type Placed = SceneData["placed"][number];
type PlacedSpot = Placed["spots"][number];

/** How long a spell that is over at once stays. */
export const INSTANT_MS = 2500;
/** The ripple as a standing spell goes down. */
const LANDING_MS = 700;

/** One spell standing in one place for a while. */
interface Stand {
  spell: Placed;
  spot: PlacedSpot;
  to: number;
  instant: boolean;
  name: string;
}

function standsOf({ scene, names }: LayerSource): Stand[] | null {
  const out = scene.placed.flatMap((spell) =>
    spell.spots.map((spot) => ({
      spell,
      spot,
      to: spot.to_ms ?? spot.from_ms + INSTANT_MS,
      instant: spot.to_ms === null,
      name: names.spell(spell.ability_id),
    })),
  );
  return out.length ? out.sort((a, b) => a.spot.from_ms - b.spot.from_ms) : null;
}

/** The mark at the spot itself: a small diamond, hollow with a dashed edge when the place is loose. */
function diamond(ctx: CanvasRenderingContext2D, x: number, y: number, colour: string, edge: string, sure: boolean) {
  ctx.beginPath();
  ctx.moveTo(x, y - 7);
  ctx.lineTo(x + 6, y);
  ctx.lineTo(x, y + 7);
  ctx.lineTo(x - 6, y);
  ctx.closePath();
  ctx.fillStyle = sure ? colour : edge;
  ctx.fill();
  ctx.strokeStyle = sure ? edge : colour;
  ctx.lineWidth = sure ? 1.5 : 2;
  ctx.setLineDash(sure ? [] : [3, 2]);
  ctx.stroke();
  ctx.setLineDash([]);
}

function draw(stands: Stand[], f: LayerFrame) {
  const { ctx, ms, palette: p } = f;
  for (const { spell, spot, to, instant, name } of stands) {
    if (ms < spot.from_ms || ms >= to) continue;
    const o = f.spot(spot.at);
    if (!o) continue;
    const [x, y] = o;
    const age = ms - spot.from_ms;
    const fade = instant && !f.reducedMotion ? 1 - age / INSTANT_MS : 1;
    const r = spell.radius_yd === null ? null : spell.radius_yd * f.pxPerYd;
    const sure = spot.fit !== "loose";
    if (r !== null) {
      ctx.globalAlpha = 0.14 * fade;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = p.ok;
      ctx.fill();
      ctx.globalAlpha = 1;
      ring(ctx, x, y, r, { colour: p.ok, width: 2.5, sure, alpha: fade });
      if (!instant && !f.reducedMotion && age < LANDING_MS) {
        ring(ctx, x, y, r * (1 + age / 900), { colour: p.ok, width: 3, sure, alpha: 1 - age / LANDING_MS });
      }
    }
    ctx.globalAlpha = fade;
    diamond(ctx, x, y, p.ok, p.bg, sure);
    ctx.globalAlpha = 1;
    f.label({
      key: `placed:${spell.event_ref}:${spot.from_ms}`,
      what: name,
      detail: spell.length_ms === null ? null : { leftMs: spell.t_ms + spell.length_ms - ms },
      x,
      y,
      gap: Math.max(9, r ?? 0),
      tone: "ok",
      priority: LABEL_PRIORITY.note,
      alpha: fade,
    });
  }
}

export const placed = defineLayer({ id: "placed", sections: ["placed"], prepare: standsOf, draw: { ground: draw } });
