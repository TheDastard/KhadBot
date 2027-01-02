// apps/web/src/components/replay/layers/control.ts
//
// Crowd control on players and enemies (docs/encounter/replay-scene.md, "Crowd control"): a broken ring with four
// blocks round whoever is held, and "Stunned: <spell>", for exactly as long as the aura holds. No timer: the log doesn't
// give the planned length. Of several on one unit, the hardest is named, then the latest.

import { LABEL_PRIORITY } from "../labels";
import { say } from "../wording";

import { refKey } from "./frame";
import { defineLayer, type LayerFrame, type LayerSource, type UnitRef } from "./layer";
import { circle } from "./paint";

type Effect = NonNullable<LayerSource["scene"]["enemy_control"][number]["effect"]>;

/** What the one held is said to be, hardest first. */
const HELD: Record<Effect, string> = {
  stun: "Stunned",
  incapacitate: "Incapacitated",
  knockback: "Knocked back",
  grip: "Gripped",
  root: "Rooted",
  slow: "Slowed",
};
const RANK = Object.keys(HELD) as Effect[];

/** One aura on one unit. */
interface Hold {
  start: number;
  end: number;
  effect: Effect | null;
  key: string;
  words: string;
}

interface Held {
  unit: UnitRef;
  holds: Hold[];
}

const rank = (e: Effect | null) => (e === null ? RANK.length : RANK.indexOf(e));

function heldOf({ scene, names }: LayerSource): Held[] | null {
  const units = new Map<string, Held>();
  const add = (unit: UnitRef, ability: number, effect: Effect | null, start: number, end: number | null) => {
    const key = refKey(unit);
    let held = units.get(key);
    if (!held) units.set(key, (held = { unit, holds: [] }));
    const spell = names.spell(ability);
    held.holds.push({
      start,
      end: end ?? Infinity,
      effect,
      key: `cc:${key}:${ability}:${start}`,
      words: effect === null ? spell : say(HELD[effect], spell),
    });
  };
  for (const c of scene.control) add(c.player_id, c.ability_id, c.effect, c.start_ms, c.end_ms);
  for (const c of scene.enemy_control) add(c.unit, c.ability_id, c.effect, c.start_ms, c.end_ms);
  return units.size ? [...units.values()] : null;
}

/** The one to name at `ms`; null when the unit is free. */
function holding(holds: readonly Hold[], ms: number): Hold | null {
  let best: Hold | null = null;
  for (const h of holds) {
    if (ms < h.start || ms >= h.end) continue;
    if (!best || rank(h.effect) < rank(best.effect) || (rank(h.effect) === rank(best.effect) && h.start > best.start)) {
      best = h;
    }
  }
  return best;
}

/** A ring with gaps and a block at each quarter, which turn unless motion is off. */
function mark(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, turn: number, colour: string) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(turn);
  ctx.beginPath();
  for (let i = 0; i < 4; i++) {
    ctx.rect(-r - 3.5, -3, 7, 6);
    ctx.rotate(Math.PI / 2);
  }
  ctx.fillStyle = colour;
  ctx.fill();
  ctx.restore();
  circle(ctx, x, y, r);
  ctx.setLineDash([5, 4]);
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2.5;
  ctx.stroke();
  ctx.setLineDash([]);
}

function draw(held: Held[], f: LayerFrame) {
  for (const { unit, holds } of held) {
    const h = holding(holds, f.ms);
    if (!h) continue;
    const u = f.unitAt(unit);
    if (!u || u.at.dead) continue;
    const r = Math.max(17, f.radius(unit) + 6);
    const alpha = f.alpha(unit);
    f.ctx.globalAlpha = alpha;
    mark(f.ctx, u.x, u.y, r, f.reducedMotion ? 0 : f.ms / 900, f.palette.cc);
    f.ctx.globalAlpha = 1;
    f.label({ key: h.key, what: h.words, x: u.x, y: u.y, gap: r + 4, side: "below", tone: "cc", priority: LABEL_PRIORITY.now, alpha });
  }
}

export const control = defineLayer({ id: "control", sections: ["control", "enemy_control"], prepare: heldOf, draw: { under: draw } });
