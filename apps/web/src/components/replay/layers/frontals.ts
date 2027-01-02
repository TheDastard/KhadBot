// apps/web/src/components/replay/layers/frontals.ts
//
// Frontals, from the scene's `aims` (docs/encounter/replay-aims.md), each shown as aim.ts says:
//
//   - a preview, while it still follows its target: a dashed line from the caster to that player, ringed dashed;
//   - settled: a filled cone where the encounter file sources its angle and reach, else a solid line, to where the
//     player it was aimed at stood, or an arrow where only the caster's facing tells. It stays a moment past the finish.
//
// One with no cast time has no bar (casts.ts), so its settled shape is labelled with the spell.

import { aimAt, type SceneAim } from "./aim";
import { defineLayer, type LayerFrame, type SceneData, type UnitPoint } from "./layer";
import { line, ring } from "./paint";
import { AFTER_FINISH_MS } from "./shared";

/** How far the arrow reaches for a frontal read from facing with no cone: a direction, not a reach. */
const ARROW_YD = 15;
const HEAD_PX = 9;
const LINE_W = 8;
/** The cone's arc is drawn in steps of at most this. */
const ARC_STEP = Math.PI / 36;

interface Frontal {
  aim: SceneAim;
  spell: string;
  cone: { angle: number; rangeYd: number } | null;
  fromMs: number;
}

/** A place `yd` from the caster along `heading` (the positions' frame), in css pixels. */
function toward(f: LayerFrame, from: UnitPoint, heading: number, yd: number): readonly [number, number] | null {
  return f.spot({ x: from.at.x + yd * Math.cos(heading), y: from.at.y + yd * Math.sin(heading), uimap_id: from.at.uimapId });
}

function drawCone(f: LayerFrame, from: UnitPoint, heading: number, cone: NonNullable<Frontal["cone"]>, alpha: number) {
  const { ctx, palette: p } = f;
  const steps = Math.max(2, Math.ceil(cone.angle / ARC_STEP));
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(from.x, from.y);
  for (let i = 0; i <= steps; i++) {
    const at = toward(f, from, heading + cone.angle * (i / steps - 0.5), cone.rangeYd);
    if (at) ctx.lineTo(at[0], at[1]);
  }
  ctx.closePath();
  ctx.globalAlpha = 0.16 * alpha;
  ctx.fillStyle = p.bad;
  ctx.fill();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = p.bad;
  ctx.lineWidth = 1.5;
  ctx.stroke();
  ctx.restore();
}

/** The line a frontal without a cone went along. */
function drawLine(f: LayerFrame, frontal: Frontal, from: UnitPoint, alpha: number) {
  const { ctx, palette: p } = f;
  const { aim } = frontal;
  const stood = aim.player_id === null ? null : f.unitAt(aim.player_id, aim.settled_from_ms);
  const yd = stood ? Math.hypot(stood.at.x - from.at.x, stood.at.y - from.at.y) : ARROW_YD;
  const end = toward(f, from, aim.settled_heading, yd);
  if (!end) return;
  // Wide and faint, so the cast's own line to its target (casts.ts) lies on it without hiding it.
  line(ctx, [from.x, from.y], end, { colour: p.bad, width: LINE_W, alpha: 0.55 * alpha });
  if (stood) return;
  const back = Math.atan2(from.y - end[1], from.x - end[0]);
  for (const side of [-0.5, 0.5]) {
    const tip = [end[0] + HEAD_PX * Math.cos(back + side), end[1] + HEAD_PX * Math.sin(back + side)] as const;
    line(ctx, end, tip, { colour: p.bad, width: 3, alpha });
  }
}

function drawSettled(f: LayerFrame, frontal: Frontal) {
  const { aim, cone } = frontal;
  const { ms } = f;
  if (ms < frontal.fromMs || ms >= aim.end_ms + AFTER_FINISH_MS) return;
  const shown = aimAt(aim, ms);
  if (shown?.kind !== "settled") return;
  // After the finish it stays where it went off, wherever the caster has moved to.
  const from = f.unitAt(aim.caster, Math.min(ms, aim.end_ms));
  if (!from) return;
  const alpha = ms <= aim.end_ms || f.reducedMotion ? 1 : 1 - (ms - aim.end_ms) / AFTER_FINISH_MS;
  if (cone) drawCone(f, from, shown.heading, cone, alpha);
  else drawLine(f, frontal, from, alpha);
  if (aim.cast_ref !== null) return;
  const mid = toward(f, from, shown.heading, (cone?.rangeYd ?? ARROW_YD) / 2);
  if (mid) f.label({ key: `frontal:${aim.event_ref}`, what: frontal.spell, x: mid[0], y: mid[1], gap: 4, tone: "bad", priority: 1, alpha });
}

function drawPreview(f: LayerFrame, { aim, fromMs }: Frontal) {
  if (f.ms < fromMs || f.ms > aim.end_ms) return;
  const shown = aimAt(aim, f.ms);
  if (shown?.kind !== "preview") return;
  const from = f.unitAt(aim.caster);
  const to = f.unitAt(shown.playerId);
  if (!from || !to) return;
  const dashed = { colour: f.palette.bad, sure: false };
  line(f.ctx, [from.x, from.y], [to.x, to.y], dashed);
  // A player in melee stands under the caster's disc, which hides the line; the ring stays in sight around them.
  ring(f.ctx, to.x, to.y, f.radius(shown.playerId) + 3, dashed);
}

const conesOf = (scene: SceneData) =>
  new Map(
    Object.entries(scene.mechanics?.frontals ?? {}).flatMap(([ability, { cone }]) =>
      cone ? [[Number(ability), { angle: (cone.angle_deg * Math.PI) / 180, rangeYd: cone.range_yd }] as const] : [],
    ),
  );

export const frontals = defineLayer<readonly Frontal[]>({
  id: "frontals",
  sections: ["aims"],
  prepare: ({ scene, names }) => {
    if (!scene.aims?.length) return null;
    const cones = conesOf(scene);
    return scene.aims.map((aim) => ({
      aim,
      spell: names.spell(aim.ability_id),
      cone: cones.get(aim.ability_id) ?? null,
      fromMs: Math.min(aim.preview_from_ms ?? aim.settled_from_ms, aim.settled_from_ms),
    }));
  },
  draw: {
    ground: (all, f) => {
      for (const frontal of all) drawSettled(f, frontal);
    },
    under: (all, f) => {
      for (const frontal of all) drawPreview(f, frontal);
    },
  },
});
