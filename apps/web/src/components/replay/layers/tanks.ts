// apps/web/src/components/replay/layers/tanks.ts
//
// Tanks: a ring and a shield badge on whoever each boss is attacking, their stacks of the debuffs the encounter file
// marks as tank stacks, and a notice when a boss changes target. A swap is normal, so it is never worded or coloured as
// a mistake; only a count past the file's limit is.

import { stacksAt, type DebuffInterval } from "../debuffs";
import { unitKey } from "../tracks";

import { defineLayer, type LayerFrame, type LayerSource, type UnitRef } from "./layer";
import { line, ring } from "./paint";

/** How long a swap is announced. */
export const SWAP_MS = 2500;
/** A new holder is a swap when the last one's hold ran to here; after a longer quiet the boss only picks somebody. */
const SWAP_GAP_MS = 2000;
const HOLD_R = 13;
/** The shield badge, from the holder's marker: its lower left, clear of a stack badge on the upper left. */
const BADGE = { dx: -14, dy: 8, r: 6 };

interface Hold {
  boss: UnitRef;
  /** The boss's key, for swaps and for telling how many bosses are held. */
  key: string;
  player: number;
  start: number;
  end: number;
}

interface Swap {
  key: string;
  boss: UnitRef;
  from: string;
  to: string;
  player: number;
  t: number;
}

interface Stacked {
  key: string;
  player: number;
  interval: DebuffInterval;
  label: string;
  limit: number | null;
}

export interface TankData {
  holds: Hold[];
  swaps: Swap[];
  stacked: Stacked[];
}

export function prepareTanks({ scene, positions, names }: LayerSource): TankData | null {
  const holds: Hold[] = (scene.holds ?? []).map((h) => ({
    boss: h.boss, key: unitKey(h.boss.actor_id, h.boss.instance), player: h.player_id, start: h.start_ms, end: h.end_ms,
  })); // prettier-ignore
  const last = new Map<string, Hold>();
  const swaps: Swap[] = [];
  for (const h of [...holds].sort((a, b) => a.start - b.start)) {
    const before = last.get(h.key);
    if (before && before.player !== h.player && h.start - before.end <= SWAP_GAP_MS) {
      swaps.push({ key: `${h.key}:${h.start}`, boss: h.boss, from: names.unit(before.player), to: names.unit(h.player), player: h.player, t: h.start });
    }
    last.set(h.key, h);
  }
  const debuffs = scene.mechanics?.debuffs ?? {};
  const stacked = (positions.debuffs ?? []).flatMap((p) =>
    p.intervals.flatMap((interval): Stacked[] => {
      const tank = debuffs[interval.ability_id]?.tank_stacks;
      if (!tank) return [];
      return [{ key: `${p.actor_id}:${interval.ability_id}`, player: p.actor_id, interval, label: tank.label, limit: tank.limit }];
    }),
  );
  return holds.length || stacked.length ? { holds, swaps, stacked } : null;
}

/** "Fangs: 2 stacks, too many", and whether it is past the limit. */
export function stackWords(label: string, n: number, limit: number | null): { detail: string; over: boolean } {
  const over = limit !== null && n > limit;
  return { detail: `${n} stack${n > 1 ? "s" : ""}${over ? ", too many" : ""}`, over };
}

const holdsAt = (data: TankData, ms: number) => data.holds.filter((h) => ms >= h.start && ms < h.end);
const swapsAt = (data: TankData, ms: number) => data.swaps.filter((s) => ms >= s.t && ms < s.t + SWAP_MS);

/** A small shield: who the boss is on, without the ring's colour. */
function badge(f: LayerFrame, x: number, y: number) {
  const { ctx, palette: p } = f;
  const { r } = BADGE;
  ctx.beginPath();
  ctx.moveTo(x - r, y - r);
  ctx.lineTo(x + r, y - r);
  ctx.lineTo(x + r, y);
  ctx.quadraticCurveTo(x + r, y + r * 0.8, x, y + r * 1.3);
  ctx.quadraticCurveTo(x - r, y + r * 0.8, x - r, y);
  ctx.closePath();
  ctx.fillStyle = p.bad;
  ctx.strokeStyle = p.bg;
  ctx.lineWidth = 1.5;
  ctx.fill();
  ctx.stroke();
}

export const tanks = defineLayer({
  id: "tanks",
  sections: ["holds"],
  prepare: prepareTanks,
  draw: {
    under: (data, f) => {
      const held = holdsAt(data, f.ms);
      // With one boss the ring says it all; with more, a faint line says which boss is on whom.
      if (held.length > 1) {
        for (const h of held) {
          const from = f.unitAt(h.boss);
          const to = f.unitAt(h.player);
          if (!from || !to || to.at.dead) continue;
          line(f.ctx, [from.x, from.y], [to.x, to.y], { colour: f.palette.bad, width: 1.5, alpha: 0.35 * f.alpha(h.player) });
        }
      }
      for (const s of swapsAt(data, f.ms)) {
        const from = f.unitAt(s.boss);
        const to = f.unitAt(s.player);
        if (!from || !to || to.at.dead) continue;
        line(f.ctx, [from.x, from.y], [to.x, to.y], { colour: f.palette.ink, width: 3, alpha: 1 - (f.ms - s.t) / SWAP_MS });
      }
    },
    over: (data, f) => {
      for (const h of holdsAt(data, f.ms)) {
        const at = f.unitAt(h.player);
        if (!at || at.at.dead) continue;
        const alpha = f.alpha(h.player);
        ring(f.ctx, at.x, at.y, HOLD_R, { colour: f.palette.bad, alpha });
        f.ctx.globalAlpha = alpha;
        badge(f, at.x + BADGE.dx, at.y + BADGE.dy);
        f.ctx.globalAlpha = 1;
        f.solid({ x: at.x + BADGE.dx - BADGE.r, y: at.y + BADGE.dy - BADGE.r, w: 2 * BADGE.r, h: 2.3 * BADGE.r });
      }
      for (const s of swapsAt(data, f.ms)) {
        const at = f.unitAt(s.player);
        if (!at || at.at.dead) continue;
        const age = f.ms - s.t;
        const alpha = 1 - age / SWAP_MS;
        ring(f.ctx, at.x, at.y, HOLD_R + (f.reducedMotion ? 6 : age / 90), { colour: f.palette.ink, width: 2.5, alpha });
        f.label({ key: `swap:${s.key}`, what: "Swap", detail: `${s.from} to ${s.to}`, x: at.x, y: at.y, gap: f.radius(s.player) + 8, side: "below", tone: "ink", priority: 2, alpha: f.alpha(s.player) });
      }
      for (const s of data.stacked) {
        const { interval } = s;
        if (f.ms < interval.start_ms || f.ms >= interval.end_ms) continue;
        const at = f.unitAt(s.player);
        if (!at || at.at.dead) continue;
        const { detail, over } = stackWords(s.label, stacksAt(interval.stacks, f.ms), s.limit);
        f.label({ key: `tank:${s.key}`, what: s.label, detail, x: at.x, y: at.y, gap: f.radius(s.player) + 2, side: "below", tone: over ? "bad" : "warn", priority: 2, alpha: f.alpha(s.player) });
      }
    },
  },
});
