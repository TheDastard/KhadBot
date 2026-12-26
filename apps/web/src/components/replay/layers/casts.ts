// apps/web/src/components/replay/layers/casts.ts
//
// Enemy casts, from the scene's `casts` (docs/encounter/replay-scene.md). It takes the place of marks.ts's rings:
//
//   - A bar under each caster's marker from the cast's start until it ends (WEB-71), filling over the cast's usual
//     length with the time left; without one, how long it has been up. It turns green and names the kicker when
//     the cast is interrupted. A cast the log gives no ending has a dashed bar, up to the last moment it can have run.
//   - For a cast that finished, a line to the target its finish names: dashed while it is cast, since the log doesn't
//     say who it pointed at before the finish. Where the cast's aim has a preview, that line is frontals.ts's.
//   - From the finish, the line turns solid with a reticle and the target's name, and each player hit is ringed. A
//     raid-wide hit is the bursts layer's, so it has no rings unless the cast is a frontal meant to be soaked.

import { overlaps, type Box } from "../labels";
import { unitKey, type Unit } from "../tracks";
import { received, seconds } from "../wording";

import { defineLayer, type LayerFrame, type SceneData } from "./layer";
import { line, ring, textWidth } from "./paint";

type SceneCast = SceneData["casts"][number];

/** How long the target, the hits and a frontal (frontals.ts) stay after a finish. */
export const AFTER_FINISH_MS = 1200;
export const KICKED_MS = 1800;
/** A cast that hit more players than this hit the raid: no ring on each. */
export const MANY_HIT = 6;

interface Hit {
  player: number;
  /** In a frontal meant for one player, someone else who isn't a tank. */
  wrong: boolean;
}

interface Cast {
  key: string;
  caster: SceneCast["caster"];
  spell: string;
  startMs: number;
  /** The bar runs until here; its start when nothing says how long it ran. */
  endMs: number;
  lengthMs: number | null;
  /** False when the log has no ending, so the bar is dashed. */
  sure: boolean;
  kick: { atMs: number; words: string } | null;
  /** Null unless it finished. */
  finishMs: number | null;
  target: SceneCast["target"];
  targetName: string;
  /** Its aim follows a player before the finish (frontals.ts draws that), so no line of its own until then. */
  previewed: boolean;
  hits: readonly Hit[];
}

// ---------------------------------------------------------------------------
// Preparing
// ---------------------------------------------------------------------------

const keyOf = (unit: { actor_id: number; instance: number | null }) => unitKey(unit.actor_id, unit.instance);

function hitsOf(cast: SceneCast, scene: SceneData, units: ReadonlyMap<string, Unit>): Hit[] {
  const frontal = scene.mechanics?.frontals?.[cast.ability_id];
  if (cast.hit.length > MANY_HIT && frontal?.meant_for !== "soakers") return [];
  const target = cast.target && units.get(keyOf(cast.target));
  const meant = frontal?.meant_for === "target" && target?.kind === "player" ? target.actorId : null;
  const tank = (player: number) => units.get(String(player))?.role === "tank";
  return cast.hit.map((player) => ({ player, wrong: meant !== null && player !== meant && !tank(player) }));
}

// ---------------------------------------------------------------------------
// Bars
// ---------------------------------------------------------------------------

const BAR = { boss: { minW: 130, h: 21, size: 13 }, add: { minW: 80, h: 17, size: 11.5 } };
/** Room kept at the bar's right for the time left, and for how long a cast of unknown length has been up. */
const LEFT_W = 40;
const UP_W = 58;
const PAD = 6;
const EDGE = 4;
const GAP = 3;
/** Room above a marker for the name written there, for a bar that has to go over it. */
const NAME_H = 16;

interface Bar {
  cast: Cast;
  words: string;
  time: string;
  /** The share of the bar filled; null without a usual length. */
  part: number | null;
  kicked: boolean;
}

function barAt(cast: Cast, ms: number): Bar | null {
  if (cast.kick && ms >= cast.kick.atMs && ms < cast.kick.atMs + KICKED_MS) {
    return { cast, words: cast.kick.words, time: "", part: null, kicked: true };
  }
  if (ms < cast.startMs || ms >= cast.endMs) return null;
  const run = ms - cast.startMs;
  const { lengthMs } = cast;
  if (lengthMs === null || lengthMs <= 0) return { cast, words: cast.spell, time: `Up ${seconds(run)}`, part: null, kicked: false };
  return { cast, words: cast.spell, time: seconds(lengthMs - run), part: Math.min(1, run / lengthMs), kicked: false };
}

function drawBar(f: LayerFrame, bar: Bar, followed: Box | null) {
  const { ctx, palette: p } = f;
  const at = f.unitAt(bar.cast.caster);
  if (!at) return;
  const r = f.radius(bar.cast.caster);
  // A caster off the floor's view has no bar at its edge.
  if (at.x < -r || at.x > f.width + r || at.y < -r || at.y > f.height + r) return;

  const size = at.unit.boss ? BAR.boss : BAR.add;
  const font = `600 ${size.size}px 'IBM Plex Sans', sans-serif`;
  const words = textWidth(ctx, font, bar.words.replace(/\d/g, "0"));
  const timeW = bar.kicked ? 0 : bar.part === null ? UP_W : LEFT_W;
  const w = Math.min(f.width - 2 * EDGE, Math.max(size.minW, words + 2 * PAD + timeW));
  const left = Math.max(EDGE, Math.min(f.width - EDGE - w, at.x - w / 2));
  const below = { x: left, y: at.y + r + GAP, w, h: size.h };
  // Over the marker when there is no room under it: at the floor's edge, or where the followed player stands.
  const up = below.y + size.h > f.height - EDGE || (followed !== null && overlaps(below, followed));
  const { x, y, h } = f.clear(up ? { ...below, y: Math.max(0, at.y - r - NAME_H - size.h) } : below, up ? "up" : "down");

  ctx.fillStyle = p.bg;
  ctx.fillRect(x - 1, y - 1, w + 2, h + 2);
  ctx.fillStyle = p.s2;
  ctx.fillRect(x, y, w, h);
  if (bar.kicked || bar.part !== null) {
    ctx.save();
    ctx.globalAlpha = bar.kicked ? 0.3 : 0.4;
    ctx.fillStyle = bar.kicked ? p.ok : p.warn;
    ctx.fillRect(x, y, bar.kicked ? w : w * bar.part!, h);
    ctx.restore();
  }
  ctx.save();
  ctx.lineWidth = bar.kicked ? 1.5 : 1;
  ctx.strokeStyle = bar.kicked ? p.ok : bar.cast.sure ? p.line : p.mut;
  if (!bar.cast.sure && !bar.kicked) ctx.setLineDash([4, 3]);
  ctx.strokeRect(x, y, w, h);
  ctx.restore();

  const mid = y + h / 2 + 0.5;
  ctx.fillStyle = p.ink;
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  ctx.font = font;
  ctx.fillText(bar.words, x + PAD, mid, w - 2 * PAD - timeW);
  if (bar.time) {
    ctx.textAlign = "right";
    ctx.font = `${size.size - 1}px 'IBM Plex Sans', sans-serif`;
    ctx.fillText(bar.time, x + w - 5, mid);
  }
}

/** The followed player's marker and name, kept free of bars. */
function keepFollowed(f: LayerFrame): Box | null {
  if (f.followKey === null) return null;
  const player = Number(f.followKey);
  const me = f.unitAt(player);
  if (!me) return null;
  const r = f.radius(player);
  const box = { x: me.x - r, y: me.y - r, w: 2 * r, h: 2 * r + NAME_H };
  f.solid(box);
  return box;
}

// ---------------------------------------------------------------------------
// The target and the hits
// ---------------------------------------------------------------------------

const RETICLE_R = 16;

/** Four arcs around the target, so it differs from a hit's whole ring by shape. */
function reticle(ctx: CanvasRenderingContext2D, x: number, y: number, colour: string, alpha: number) {
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.strokeStyle = colour;
  ctx.lineWidth = 3;
  for (let q = 0; q < 4; q++) {
    ctx.beginPath();
    ctx.arc(x, y, RETICLE_R, q * (Math.PI / 2) + 0.35, q * (Math.PI / 2) + 1.22);
    ctx.stroke();
  }
  ctx.restore();
}

/** The line to the target the finish names; `sure` from the finish on. */
function aimLine(f: LayerFrame, cast: Cast, sure: boolean) {
  const from = f.unitAt(cast.caster);
  const to = cast.target === null ? null : f.unitAt(cast.target);
  if (from && to) line(f.ctx, [from.x, from.y], [to.x, to.y], { colour: f.palette.warn, sure, alpha: f.alpha(cast.target!) });
}

function drawOutcome(f: LayerFrame, cast: Cast) {
  const { ctx, palette: p, ms } = f;
  if (cast.finishMs === null || ms < cast.startMs || ms >= cast.finishMs + AFTER_FINISH_MS) return;
  if (ms < cast.finishMs) {
    if (!cast.previewed) aimLine(f, cast, false);
    return;
  }
  aimLine(f, cast, true);
  const target = cast.target === null ? null : f.unitAt(cast.target);
  if (cast.target !== null && target) {
    const alpha = f.alpha(cast.target);
    reticle(ctx, target.x, target.y, p.warn, alpha);
    if (target.unit.key !== f.followKey) {
      const key = `cast:${cast.key}:target`;
      f.label({ key, what: cast.targetName, x: target.x, y: target.y, gap: RETICLE_R + 1, side: "below", tone: "warn", priority: 1, alpha });
    }
  }
  for (const hit of cast.hits) {
    const at = f.unitAt(hit.player);
    if (!at) continue;
    const alpha = f.alpha(hit.player);
    const r = f.radius(hit.player) + 2;
    ring(ctx, at.x, at.y, r, { colour: hit.wrong ? p.bad : p.info, width: 3, alpha });
    if (hit.wrong) {
      f.label({ key: `cast:${cast.key}:hit:${hit.player}`, what: "Hit", x: at.x, y: at.y, gap: r, side: "below", tone: "bad", priority: 1, alpha });
    }
  }
}

// ---------------------------------------------------------------------------
// The layer
// ---------------------------------------------------------------------------

export const casts = defineLayer<readonly Cast[]>({
  id: "casts",
  sections: ["casts"],
  prepare: ({ scene, units, names }) => {
    if (!scene.casts.length) return null;
    const previewed = new Set((scene.aims ?? []).filter((a) => a.preview_from_ms !== null && a.player_id !== null).map((a) => a.cast_ref));
    const out = scene.casts.map((c): Cast => {
      const spell = names.spell(c.ability_id);
      const by = c.kick && c.kick.player_id !== null ? `, ${names.unit(c.kick.player_id)}` : "";
      return {
        key: c.event_ref,
        caster: c.caster,
        spell,
        startMs: c.start_ms,
        endMs: c.end_ms ?? c.start_ms,
        lengthMs: c.length_ms,
        sure: c.ended !== "not_logged",
        kick: c.kick ? { atMs: c.kick.t_ms, words: received("kick", `${spell}${by}`) } : null,
        finishMs: c.ended === "finished" ? c.end_ms : null,
        target: c.target,
        targetName: c.target === null ? "" : names.unit(c.target),
        previewed: previewed.has(c.event_ref),
        hits: c.ended === "finished" ? hitsOf(c, scene, units) : [],
      };
    });
    // A boss takes its place under its marker first, then whoever has been casting longest, so bars don't swap places.
    const boss = (c: Cast) => Number(units.get(keyOf(c.caster))?.boss ?? false);
    return out.sort((a, b) => boss(b) - boss(a) || a.startMs - b.startMs || a.key.localeCompare(b.key));
  },
  draw: {
    under: (all, f) => {
      for (const cast of all) drawOutcome(f, cast);
    },
    over: (all, f) => {
      const bars = all.flatMap((cast) => barAt(cast, f.ms) ?? []);
      if (!bars.length) return;
      const followed = keepFollowed(f);
      for (const bar of bars) drawBar(f, bar, followed);
    },
  },
});
