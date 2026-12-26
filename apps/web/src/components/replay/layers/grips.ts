// apps/web/src/components/replay/layers/grips.ts
//
// Grips (docs/encounter/replay-scene.md, "Grips"). A gripped player gets an arrow from where they stood to where they
// landed, followed by their own marker while in the air; under `SHORT_YD` yards only words. A gripped add gets a line
// to whoever gripped it, and a spell that pulls others a pulse where it pulls to. With an end the log doesn't settle
// there is no arrow, only words at the one who cast it.

import { LABEL_PRIORITY } from "../labels";
import { NPC_FRESH_MS, type Unit } from "../tracks";
import { acted, received } from "../wording";

import { refKey } from "./frame";
import { defineLayer, type LayerFrame, type LayerSource, type SceneData, type Spot, type UnitRef } from "./layer";
import { line, ring } from "./paint";

type Grip = SceneData["grips"][number];

export const GRIP_MS = 3500;
const FADE_FROM_MS = 2200;
/** A shorter pull is told in words. */
const SHORT_YD = 5;
/** By when a flight has landed, when the player's samples don't show the moment. */
const FLIGHT_MS = 2500;
/** A track sample this close to the landing spot is the landing: the track is coarser than the samples it came from. */
const LANDED_YD = 2;

type Kind = "player" | "add" | "around" | "words";

interface Pull {
  grip: Grip;
  kind: Kind;
  /** From when the landing is drawn. */
  landedMs: number;
  spell: string;
  by: string;
  target: string | null;
}

/** When the player was first where the log says they landed: nothing about the landing is drawn before. */
function landed(grip: Grip, unit: Unit | undefined, to: Spot | null): number {
  const late = grip.t_ms + FLIGHT_MS;
  const track = unit?.track;
  if (!track || !to) return late;
  for (let i = 0; i < track.t_ms.length && track.t_ms[i]! <= late; i++) {
    const near = Math.hypot(track.x[i]! - to.x, track.y[i]! - to.y) < LANDED_YD;
    if (track.t_ms[i]! >= grip.t_ms && track.uimap_id[i] === to.uimap_id && near) return track.t_ms[i]!;
  }
  return late;
}

/**
 * Which drawing a grip gets. Only a spell that pulls others has a landing and no start. A player with neither end is
 * just named: the log doesn't say whether they moved or others moved to them.
 */
function kindOf(grip: Grip, unit: Unit | undefined): Kind {
  if (!grip.from_spot && grip.to_spot) return "around";
  if (!grip.target) return "words";
  if (unit?.kind !== "player") return "add";
  return grip.from_spot ? "player" : "words";
}

function pullsOf({ scene, units, names }: LayerSource): Pull[] | null {
  const out = scene.grips.map((grip): Pull => {
    const unit = grip.target ? units.get(refKey(grip.target)) : undefined;
    return {
      grip,
      kind: kindOf(grip, unit),
      landedMs: landed(grip, unit, grip.to_spot),
      spell: names.spell(grip.ability_id),
      by: names.unit(grip.by),
      target: grip.target ? names.unit(grip.target) : null,
    };
  });
  return out.length ? out.sort((a, b) => a.grip.t_ms - b.grip.t_ms) : null;
}

type Point = readonly [number, number];

function pointOf(f: LayerFrame, unit: UnitRef): Point | null {
  const u = f.unitAt(unit);
  return u ? [u.x, u.y] : null;
}

function say(f: LayerFrame, grip: Grip, what: string, [x, y]: Point, gap: number, alpha: number) {
  f.label({ key: `grip:${grip.event_ref}`, what, x, y, gap: gap + 3, side: "below", tone: "info", priority: LABEL_PRIORITY.note, alpha });
}

/** An arrow that starts and ends clear of the markers it joins; nothing when they are too close. */
function arrow(ctx: CanvasRenderingContext2D, from: Point, to: Point, colour: string) {
  const length = Math.hypot(to[0] - from[0], to[1] - from[1]);
  if (length <= 28) return;
  const [ux, uy] = [(to[0] - from[0]) / length, (to[1] - from[1]) / length];
  const tip: Point = [to[0] - ux * 10, to[1] - uy * 10];
  line(ctx, [from[0] + ux * 9, from[1] + uy * 9], [tip[0] - ux * 8, tip[1] - uy * 8], { colour, width: 4 });
  ctx.beginPath();
  ctx.moveTo(tip[0], tip[1]);
  ctx.lineTo(tip[0] - ux * 13 - uy * 7, tip[1] - uy * 13 + ux * 7);
  ctx.lineTo(tip[0] - ux * 13 + uy * 7, tip[1] - uy * 13 - ux * 7);
  ctx.closePath();
  ctx.fillStyle = colour;
  ctx.fill();
}

/** Where the moved player stood, the way they went, and where they are now or landed, with the yards once down. */
function drawPlayer({ grip, landedMs, spell, by }: Pull, f: LayerFrame, alpha: number) {
  const { ctx } = f;
  const yd = grip.distance_yd;
  const target = grip.target!;
  const down = f.ms >= landedMs;
  const landing = down ? f.spot(grip.to_spot) : null;
  const now = landing ?? pointOf(f, target);
  if (yd !== null && yd >= SHORT_YD) {
    const from = f.spot(grip.from_spot);
    const colour = f.palette.info;
    if (from) {
      ctx.beginPath();
      ctx.arc(from[0], from[1], 8, 0, Math.PI * 2);
      ctx.setLineDash([2, 3]);
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (from && now) arrow(ctx, from, now, colour);
    if (landing) ring(ctx, landing[0], landing[1], 12, { colour, width: 3 });
  }
  const at = now ?? f.spot(grip.from_spot);
  if (!at) return;
  const yards = down && yd !== null ? `${yd < SHORT_YD ? Math.floor(yd) : Math.round(yd)} yd` : null;
  say(f, grip, received("grip", [spell, by, yards].filter(Boolean).join(", ")), at, f.radius(target), alpha);
}

/** The line between the one who gripped and the add: dashed when the add's place is old. */
function drawAdd({ grip, spell, target }: Pull, f: LayerFrame, alpha: number) {
  const unit = grip.target!;
  const by = pointOf(f, grip.by);
  const add = f.unitAt(unit);
  const to: Point | null = add ? [add.x, add.y] : f.spot(grip.from_spot);
  const colour = f.palette.info;
  const sure = !add || add.at.dead || add.at.ageMs <= NPC_FRESH_MS;
  if (by && to) {
    line(f.ctx, by, to, { colour, width: 3, sure });
    ring(f.ctx, to[0], to[1], add ? f.radius(unit) + 4 : 16, { colour, width: 3, sure });
  }
  const at = by ?? to;
  if (at) say(f, grip, acted("grip", `${spell}, ${target}`), at, f.radius(by ? grip.by : unit), alpha);
}

/** A pulse where the pull goes to. */
function drawAround({ grip, spell, by }: Pull, f: LayerFrame, alpha: number) {
  const spot = f.spot(grip.to_spot);
  if (!spot) return;
  const r = f.reducedMotion ? 16 : 12 + (f.ms - grip.t_ms) / 120;
  ring(f.ctx, spot[0], spot[1], r, { colour: f.palette.info, width: 2.5 });
  say(f, grip, acted("grip", `${spell}, ${by}`), spot, 16, alpha);
}

/** Only who cast it, on whom: at the caster. */
function drawWords({ grip, spell, target }: Pull, f: LayerFrame, alpha: number) {
  const at = pointOf(f, grip.by);
  if (at) say(f, grip, acted("grip", target === null ? spell : `${spell}, ${target}`), at, f.radius(grip.by), alpha);
}

const DRAW: Record<Kind, (pull: Pull, f: LayerFrame, alpha: number) => void> = {
  player: drawPlayer,
  add: drawAdd,
  around: drawAround,
  words: drawWords,
};

function draw(pulls: Pull[], f: LayerFrame) {
  for (const pull of pulls) {
    const { grip, kind } = pull;
    const age = f.ms - grip.t_ms;
    if (age < 0 || age >= GRIP_MS) continue;
    const fade = age < FADE_FROM_MS ? 1 : 1 - (age - FADE_FROM_MS) / (GRIP_MS - FADE_FROM_MS);
    const alpha = fade * f.alpha(kind === "player" ? grip.target! : grip.by);
    f.ctx.save();
    f.ctx.globalAlpha = alpha;
    DRAW[kind](pull, f, alpha);
    f.ctx.restore();
  }
}

export const grips = defineLayer({ id: "grips", sections: ["grips"], prepare: pullsOf, draw: { under: draw } });
