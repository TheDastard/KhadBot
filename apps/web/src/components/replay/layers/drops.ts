// apps/web/src/components/replay/layers/drops.ts
//
// Where each debuff that leaves something behind ended: a small cross in a ring of one screen size, so it says where and
// never how big, with what was left and who carried it. A drop whose place the log doesn't tell has no mark.

import { defineLayer, type LayerSource, type Spot } from "./layer";
import { crossOut, ring } from "./paint";

/** How long a mark stays, and how long it is at full strength. */
export const DROP_MS = 20_000;
const FRESH_MS = 3000;
const CROSS_R = 6;
const RING_R = 12;

export interface Drop {
  key: string;
  t: number;
  at: Spot;
  /** Who carried the debuff, and what was left ("Cyst"). */
  player: number;
  what: string;
  who: string;
}

export function prepareDrops({ scene, names }: LayerSource): Drop[] | null {
  const out = (scene.drops ?? []).flatMap((d): Drop[] => {
    if (!d.at) return [];
    const then = scene.mechanics?.debuffs[d.ability_id]?.then;
    return [{ key: d.event_ref, t: d.t_ms, at: d.at, player: d.player_id, what: then?.mark ?? then?.label ?? names.mechanic(d.mechanic_id), who: names.unit(d.player_id) }];
  });
  return out.length ? out : null;
}

export const drops = defineLayer({
  id: "drops",
  sections: ["drops"],
  prepare: prepareDrops,
  draw: {
    under: (data, f) => {
      for (const d of data) {
        const age = f.ms - d.t;
        if (age < 0 || age >= DROP_MS) continue;
        const spot = f.spot(d.at);
        if (!spot) continue;
        const [x, y] = spot;
        const alpha = (age < FRESH_MS ? 1 : 0.7) * f.alpha(d.player);
        f.ctx.globalAlpha = alpha;
        crossOut(f.ctx, x, y, CROSS_R, f.palette.warn);
        f.ctx.globalAlpha = 1;
        ring(f.ctx, x, y, RING_R, { colour: f.palette.warn, width: 1.5, sure: false, alpha });
        f.solid({ x: x - CROSS_R, y: y - CROSS_R, w: 2 * CROSS_R, h: 2 * CROSS_R });
        f.label({ key: `drop:${d.key}`, what: d.what, detail: d.who, x, y, gap: RING_R, side: "below", tone: "warn", priority: 1, alpha });
      }
    },
  },
});
