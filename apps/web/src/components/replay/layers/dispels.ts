// apps/web/src/components/replay/layers/dispels.ts
//
// Dispels (docs/encounter/replay-scene.md, "Dispels"). A debuff the file says to dispel counts down like any marked one
// (marked.ts): "Screams: 3.7 s", then "Not dispelled" if it ran out. At the dispel, who lost an aura flashes; for one of
// those debuffs a line comes from the dispeller and "Dispelled: Purify, 4.7 s" says how long it was on. One cast that
// removes several is a pulse from the dispeller with the count. Any other cleanse is the flash alone. Nothing is called
// late or early: no file has a rule for that.

import { LABEL_PRIORITY } from "../labels";
import { acted, received, seconds } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource } from "./layer";
import { DISPEL_MATCH_MS, drawAreas, drawRings, marksOf, type Mark } from "./marked";
import { line, ring } from "./paint";

export const FLASH_MS = 1800;
/** A dispel event with this many auras is one cast's, told as one (the scene joins no fewer). */
const MASS = 3;

interface Removed {
  player: number;
  /** A debuff the file says to dispel, which is named; any other is only flashed. */
  worded: boolean;
  /** How long it had been on; null when no interval of it ends here. */
  onMs: number | null;
}

interface Cast {
  key: string;
  t: number;
  by: number | null;
  spell: string;
  removed: Removed[];
}

interface Dispels {
  marks: Mark[];
  casts: Cast[];
}

function prepare(source: LayerSource): Dispels | null {
  const { scene, positions, names } = source;
  const debuffs = scene.mechanics?.debuffs ?? {};
  const intervals = new Map((positions.debuffs ?? []).map((d) => [d.actor_id, d.intervals]));
  const casts = (scene.dispels ?? []).map((event): Cast => ({
    key: event.event_ref,
    t: event.t_ms,
    by: event.by,
    spell: names.spell(event.ability_id),
    removed: event.removed.map((r) => {
      const ended = intervals
        .get(r.player_id)
        ?.find((i) => i.ability_id === r.aura_id && Math.abs(i.end_ms - event.t_ms) <= DISPEL_MATCH_MS);
      return {
        player: r.player_id,
        worded: debuffs[String(r.aura_id)]?.dispellable ?? false,
        onMs: ended ? event.t_ms - ended.start_ms : null,
      };
    }),
  }));
  const marks = marksOf(source).filter((m) => m.dispellable);
  return marks.length || casts.length ? { marks, casts: casts.sort((a, b) => a.t - b.t) } : null;
}

function drawFlash(cast: Cast, f: LayerFrame) {
  const a = (f.ms - cast.t) / FLASH_MS;
  const colour = f.palette.ok;
  const by = cast.by === null ? null : f.unitAt(cast.by);
  const mass = cast.removed.length >= MASS;
  if (mass && by) {
    const alpha = f.alpha(cast.by!);
    for (const r of f.reducedMotion ? [34] : [14 + a * 70, 14 + a * 45]) {
      ring(f.ctx, by.x, by.y, r, { colour, width: 3, alpha: (1 - a) * alpha });
    }
    f.label({
      key: `dispel:${cast.key}`,
      what: acted("dispel", `${cast.spell}, ${cast.removed.length} removed`),
      x: by.x,
      y: by.y,
      gap: f.radius(cast.by!) + 8,
      side: "below",
      tone: "ok",
      priority: LABEL_PRIORITY.now,
      alpha,
    });
  }
  for (const { player, worded, onMs } of cast.removed) {
    const at = f.unitAt(player);
    if (!at) continue;
    const alpha = f.alpha(player);
    const r = f.reducedMotion ? 13 : 10 + a * 10;
    ring(f.ctx, at.x, at.y, r, { colour, width: worded ? 3.5 : 2.5, alpha: (1 - a) * alpha });
    if (mass || !worded) continue;
    if (by && by.unit !== at.unit) line(f.ctx, [by.x, by.y], [at.x, at.y], { colour, width: 2.5, alpha: (1 - a) * alpha });
    f.label({
      key: `dispelled:${cast.key}:${player}`,
      what: received("dispel", onMs === null ? cast.spell : `${cast.spell}, ${seconds(onMs)}`),
      x: at.x,
      y: at.y,
      gap: f.radius(player) + 8,
      side: "below",
      tone: "ok",
      priority: LABEL_PRIORITY.now,
      alpha,
    });
  }
}

function drawUnder({ marks, casts }: Dispels, f: LayerFrame) {
  drawRings(marks, f);
  for (const cast of casts) {
    if (cast.t > f.ms) break; // in time order
    if (f.ms < cast.t + FLASH_MS) drawFlash(cast, f);
  }
}

export const dispels = defineLayer({
  id: "dispels",
  sections: ["dispels"],
  prepare,
  draw: { ground: ({ marks }, f) => drawAreas(marks, f), under: drawUnder },
});
