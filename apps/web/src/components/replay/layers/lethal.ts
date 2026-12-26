// apps/web/src/components/replay/layers/lethal.ts
//
// Stack limits: the count on a player close to a debuff's limit, growing as it nears; one short of it, a ring and what
// the next stack does (wording.ts, `nextStack`): it kills, or it bursts. A burst is a pulse on the one player whose
// stacks went, and is never worded as lethal. An unchecked limit draws its ring dashed.
//
// The badge sits on the marker's upper left; the merges layer's numbers are on the upper right.

import type { Palette } from "../draw";
import { nextStack, type StackOutcome } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource } from "./layer";
import { ring } from "./paint";

/** How long a burst's pulse shows. */
export const BURST_MS = 1500;
const BADGE = { dx: -12, dy: -11, r: 9, near: 11 };
const NEAR_R = 15;

interface Count {
  key: string;
  player: number;
  stacks: number;
  limit: number;
  outcome: StackOutcome;
  verified: boolean;
  start: number;
  end: number;
}

interface Burst {
  key: string;
  player: number;
  t: number;
  stacks: number;
}

export interface LethalData {
  counts: Count[];
  bursts: Burst[];
}

export function prepareLethal({ scene }: LayerSource): LethalData | null {
  const counts = (scene.lethal ?? []).map((r) => ({
    key: r.event_ref, player: r.player_id, stacks: r.stacks, limit: r.limit, outcome: r.outcome, verified: r.verified, start: r.start_ms, end: r.end_ms,
  })); // prettier-ignore
  const bursts = (scene.stack_bursts ?? []).map((b) => ({ key: b.event_ref, player: b.player_id, t: b.t_ms, stacks: b.stacks }));
  return counts.length || bursts.length ? { counts, bursts } : null;
}

/** The count to show on each player at `ms`: of several debuffs, the one closest to its limit. */
export function countsAt(data: Pick<LethalData, "counts">, ms: number): Count[] {
  const out = new Map<number, Count>();
  for (const c of data.counts) {
    if (ms < c.start || ms >= c.end) continue;
    const had = out.get(c.player);
    if (!had || c.limit - c.stacks < had.limit - had.stacks) out.set(c.player, c);
  }
  return [...out.values()];
}

const tone = (outcome: StackOutcome): "bad" | "warn" => (outcome === "kills" ? "bad" : "warn");

/** The number in its disc: solid one short of the limit, fainter the further off. */
function badge(f: LayerFrame, x: number, y: number, c: Count, colour: string, p: Palette) {
  const { ctx } = f;
  const left = c.limit - c.stacks;
  const r = left <= 1 ? BADGE.near : BADGE.r;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = p.s1;
  ctx.fill();
  const alpha = ctx.globalAlpha;
  ctx.globalAlpha = alpha * (left <= 1 ? 1 : left === 2 ? 0.45 : 0.2);
  ctx.fillStyle = colour;
  ctx.fill();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = left <= 1 ? p.bg : colour;
  ctx.lineWidth = 1.5;
  ctx.stroke();
  ctx.fillStyle = left <= 1 ? p.bg : p.ink;
  ctx.font = `600 ${left <= 1 ? 13 : 11}px 'IBM Plex Sans', sans-serif`;
  ctx.textAlign = "center";
  ctx.fillText(String(c.stacks), x, y + 0.5);
  f.solid({ x: x - r, y: y - r, w: 2 * r, h: 2 * r });
}

export const lethal = defineLayer({
  id: "lethal",
  sections: ["lethal", "stack_bursts"],
  prepare: prepareLethal,
  draw: {
    over: (data, f) => {
      const { ctx, palette: p } = f;
      for (const c of countsAt(data, f.ms)) {
        const at = f.unitAt(c.player);
        if (!at || at.at.dead) continue;
        const colour = p[tone(c.outcome)];
        const alpha = f.alpha(c.player);
        // At the limit or past it the limit is wrong for this player: the count is shown, and nothing is foretold.
        if (c.stacks === c.limit - 1) {
          const r = f.reducedMotion ? NEAR_R + 1 : NEAR_R + 2 * Math.sin(f.ms / 160);
          ring(ctx, at.x, at.y, r, { colour, width: 3, sure: c.verified, alpha });
          f.label({ key: `stack:${c.key}`, what: nextStack(c.outcome), x: at.x, y: at.y, gap: f.radius(c.player) + 6, side: "below", tone: tone(c.outcome), priority: 3, alpha });
        }
        ctx.globalAlpha = alpha;
        badge(f, at.x + BADGE.dx, at.y + BADGE.dy, c, colour, p);
        ctx.globalAlpha = 1;
      }
      for (const b of data.bursts) {
        const age = f.ms - b.t;
        if (age < 0 || age >= BURST_MS) continue;
        const at = f.unitAt(b.player);
        if (!at) continue;
        const alpha = (f.reducedMotion ? 1 : 1 - (age / BURST_MS) * 0.8) * f.alpha(b.player);
        ring(ctx, at.x, at.y, f.reducedMotion ? 22 : 12 + (age / BURST_MS) * 26, { colour: p.warn, width: 4, alpha });
        if (!f.reducedMotion) ring(ctx, at.x, at.y, 8 + (age / BURST_MS) * 14, { colour: p.warn, width: 2, alpha });
        f.label({ key: `burst:${b.key}`, what: "Burst", detail: `${b.stacks} stacks`, x: at.x, y: at.y, gap: 18, tone: "warn", priority: 2, alpha: f.alpha(b.player) });
      }
    },
  },
});
