// apps/web/src/components/replay/layers/shields.ts
//
// Shields and enrages: a ring round an enemy for as long as the log says a buff the encounter file names holds, with the
// file's label and the time it has been up. The kind sets the shape, so it never rests on colour: a shield is a filled
// bubble, an enrage a jagged ring, an immunity two rings, and a buff with no kind one thin ring. A shield or immunity
// whose end wasn't its unit's death says how long it held; the log doesn't say whether it was broken or ran out.

import type { Tone } from "../labels";
import { unitKey } from "../tracks";
import { seconds } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource, type SceneData, type UnitRef } from "./layer";
import { ring } from "./paint";

/** How long an ended shield is announced. */
export const ENDED_MS = 2000;
/** From the unit's marker to the first ring, and between the rings of two buffs on one unit. */
const GAP = 5;
const NEXT = 9;

export type ShieldKind = "shield" | "enrage" | "immunity" | null;

export interface Shield {
  key: string;
  unit: UnitRef;
  /** The unit's key, to nest the rings of one unit's buffs. */
  on: string;
  kind: ShieldKind;
  label: string;
  start: number;
  /** Infinity when it was never removed. */
  end: number;
  /** The unit's death is what ended it, so its end isn't announced. */
  endedByDeath: boolean;
}

export function prepareShields({ scene }: LayerSource): Shield[] | null {
  const buffs: Partial<SceneData["mechanics"]["enemy_buffs"]> = scene.mechanics?.enemy_buffs ?? {};
  const out = (scene.shields ?? []).map((s): Shield => {
    const buff = buffs[s.ability_id];
    return {
      key: s.event_ref,
      unit: s.unit,
      on: unitKey(s.unit.actor_id, s.unit.instance),
      kind: buff?.kind ?? null,
      label: buff?.label ?? buff?.name ?? "Buff",
      start: s.start_ms,
      end: s.end_ms ?? Infinity,
      endedByDeath: s.ended_by_death === true,
    };
  });
  return out.length ? out.sort((a, b) => a.start - b.start) : null;
}

const TONES: Record<"shield" | "enrage" | "immunity" | "none", Tone> = { shield: "info", enrage: "bad", immunity: "ink", none: "warn" };

/** How far the shape of a kind reaches past its ring's radius. */
const reach = (kind: ShieldKind) => (kind === "enrage" || kind === "immunity" ? 5 : 2);

function jagged(f: LayerFrame, x: number, y: number, r: number, colour: string) {
  const { ctx } = f;
  const points = Math.max(20, 2 * Math.round(r * 0.6));
  ctx.save();
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2;
  ctx.lineJoin = "miter";
  ctx.beginPath();
  for (let i = 0; i <= points; i++) {
    const a = (i / points) * 2 * Math.PI;
    const d = i % 2 ? r + 5 : r - 1;
    if (i === 0) ctx.moveTo(x + d * Math.cos(a), y + d * Math.sin(a));
    else ctx.lineTo(x + d * Math.cos(a), y + d * Math.sin(a));
  }
  ctx.stroke();
  ctx.restore();
}

/** The ring of one buff. Always solid: a stale marker already shows that the unit's place is old; the buff is logged. */
function draw(f: LayerFrame, kind: ShieldKind, x: number, y: number, r: number) {
  const { ctx, palette: p } = f;
  const colour = p[TONES[kind ?? "none"]];
  if (kind === "enrage") jagged(f, x, y, r, colour);
  else if (kind === "immunity") {
    ring(ctx, x, y, r, { colour, width: 2 });
    ring(ctx, x, y, r + 4, { colour, width: 2 });
  } else if (kind === "shield") {
    // A bubble: the fill stops at the unit's own marker, so its portrait and number stay clear.
    ctx.save();
    ctx.globalAlpha *= 0.3;
    ctx.fillStyle = colour;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.arc(x, y, Math.max(0, r - GAP), 0, Math.PI * 2, true);
    ctx.fill();
    ctx.restore();
    ring(ctx, x, y, r, { colour, width: 4 });
  } else ring(ctx, x, y, r, { colour, width: 1.5 });
}

export const shields = defineLayer({
  id: "shields",
  sections: ["shields"],
  prepare: prepareShields,
  draw: {
    over: (data, f) => {
      const live = data.filter((s) => f.ms >= s.start && f.ms < s.end);
      const sameLabel = new Map<string, number>();
      for (const s of live) sameLabel.set(s.label, (sameLabel.get(s.label) ?? 0) + 1);
      const onUnit = new Map<string, number>();
      for (const s of live) {
        const at = f.unitAt(s.unit);
        if (!at || at.at.dead) continue;
        const nth = onUnit.get(s.on) ?? 0;
        onUnit.set(s.on, nth + 1);
        const r = f.radius(s.unit) + GAP + nth * NEXT;
        draw(f, s.kind, at.x, at.y, r);
        // A pack with one buff reads as one label and a count; a single one also says how long it has been up.
        const detail = sameLabel.get(s.label) === 1 ? `Up ${seconds(f.ms - s.start)}` : null;
        f.label({ key: `shield:${s.key}`, what: s.label, detail, x: at.x, y: at.y, gap: r + reach(s.kind), tone: TONES[s.kind ?? "none"], priority: 2 });
      }
      for (const s of data) {
        const age = f.ms - s.end;
        if (age < 0 || age >= ENDED_MS || s.endedByDeath || (s.kind !== "shield" && s.kind !== "immunity")) continue;
        const at = f.unitAt(s.unit);
        if (!at || at.at.dead) continue;
        const r = f.radius(s.unit) + GAP + (f.reducedMotion ? 4 : age / 80);
        ring(f.ctx, at.x, at.y, r, { colour: f.palette.ok, width: 3, alpha: 1 - age / ENDED_MS });
        f.label({ key: `ended:${s.key}`, what: s.label, detail: `Ended, ${seconds(s.end - s.start)}`, x: at.x, y: at.y, gap: r + 2, tone: "ok", priority: 1, alpha: 1 - age / ENDED_MS });
      }
    },
  },
});
