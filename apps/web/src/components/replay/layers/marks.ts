// apps/web/src/components/replay/layers/marks.ts
//
// The marks under the units (../marks.ts): enemy casts as a ring at the caster, the followed player's trail, and where
// hits and deaths were.

import type { SceneOptions } from "../draw";
import { castRadius, type ActiveMark } from "../marks";
import { trailAt } from "../tracks";

import { classColour, label } from "./paint";

export const HIT_R = 13;
export const CAST_R = 22;

/** Whether enemy casts are rings at their casters: not when the scene's own casts layer draws them. */
export function castRings(o: Pick<SceneOptions, "layers" | "overlay">): boolean {
  return o.layers.casts && !o.overlay?.layers.some((l) => l.id === "casts");
}

/**
 * The enemy cast clicked at its caster, the latest first, where the casts layer draws instead of the ring: the pointer
 * is on the cast's spot, or anywhere on the marker of the enemy (`on`, the one under the pointer) standing there.
 */
export function casterMark(
  o: Pick<SceneOptions, "view" | "marks" | "floor" | "layers" | "overlay">,
  sx: number,
  sy: number,
  on: { sx: number; sy: number; r: number } | null,
): ActiveMark["mark"] | null {
  if (!o.layers.casts || castRings(o)) return null;
  for (let i = o.marks.length - 1; i >= 0; i--) {
    const { mark } = o.marks[i]!;
    if (mark.kind !== "cast" || !mark.place || mark.place.uimap_id !== o.floor) continue;
    const [x, y] = o.view.toScreen(mark.place.x, mark.place.y);
    if (Math.hypot(x - sx, y - sy) <= HIT_R || (on && Math.hypot(x - on.sx, y - on.sy) <= on.r)) return mark;
  }
  return null;
}

export function drawMarks(ctx: CanvasRenderingContext2D, o: SceneOptions) {
  const { view, frame, marks, layers, palette: p, reducedMotion } = o;
  const onFloor = (m: ActiveMark) => m.mark.place && m.mark.place.uimap_id === o.floor;

  // Enemy casts: a dashed ring at the caster, labelled.
  if (castRings(o)) {
    for (const a of marks) {
      if (a.mark.kind !== "cast" || !onFloor(a)) continue;
      const [x, y] = view.toScreen(a.mark.place!.x, a.mark.place!.y);
      ctx.globalAlpha = a.opacity;
      ctx.strokeStyle = p.warn;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.arc(x, y, castRadius(a.ageMs, CAST_R, reducedMotion), 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      label(ctx, `${a.mark.label} cast`, x, y - castRadius(a.ageMs, CAST_R, reducedMotion) - 9, p.warn, p, "", o.names);
    }
    ctx.globalAlpha = 1;
  }

  // The followed player's last 5 s.
  const followed = o.followKey ? frame.players.find((pl) => pl.unit.key === o.followKey) : undefined;
  if (followed && layers.trails && !reducedMotion && !followed.at.dead) {
    ctx.strokeStyle = classColour(p, followed.unit.className);
    ctx.globalAlpha = 0.45;
    ctx.lineWidth = 2;
    ctx.lineCap = "round";
    for (const run of trailAt(followed.unit.track, frame.ms, o.floor, followed.at)) {
      ctx.beginPath();
      run.forEach(([x, y], i) => {
        const [sx, sy] = view.toScreen(x, y);
        if (i === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      });
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // Hit marks (red when a failure and the judged layer is on) and deaths, at their own places.
  for (const a of marks) {
    const { mark } = a;
    if (!onFloor(a)) continue;
    const [x, y] = view.toScreen(mark.place!.x, mark.place!.y);
    ctx.globalAlpha = a.opacity;
    if ((mark.kind === "hit" || mark.kind === "failure") && layers.hits) {
      const failed = mark.kind === "failure" && layers.judged;
      ctx.strokeStyle = failed ? p.bad : p.mut;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, HIT_R, 0, Math.PI * 2);
      ctx.stroke();
      if (failed && mark.distanceYd !== null && mark.distanceYd !== undefined) {
        label(ctx, `${mark.distanceYd.toFixed(1)} yd`, x, y - HIT_R - 8, p.bad, p, "", o.names);
      }
    } else if (mark.kind === "death") {
      ctx.strokeStyle = p.ink;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(x, y, HIT_R + 2, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
}
