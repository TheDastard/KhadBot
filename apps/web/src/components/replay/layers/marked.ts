// apps/web/src/components/replay/layers/marked.ts
//
// Players with a debuff that leads to something (the scene's `mechanics.debuffs`, docs/encounter/replay-fields.md):
//
//   - a ring that runs down over the debuff's normal length, never to the logged end, with what comes next ("Waves:
//     3.7 s") and, where a radius is sourced, the circle it reaches. Without a length the ring stays full and the label
//     counts up; once reapplied or past its length it shows no number (debuffs.ts, `timeLeft`);
//   - one gone before its length breaks off as "Ended early", unless a dispel or its carrier's death removed it;
//   - with more than `CROWD` of one mechanic on at once, rings only.
//
// A debuff the file says to dispel is drawn the same way by dispels.ts, which builds on this file. One with a
// `stack_limit` or `tank_stacks`, or that players merge, is the business of the layers that draw those.

import { endingOf, refreshedAt, timeLeft } from "../debuffs";
import { LABEL_PRIORITY, type Tone } from "../labels";
import { deathAt, type Unit } from "../tracks";
import { say, seconds } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource, type SceneData } from "./layer";
import { ring } from "./paint";

type Debuff = SceneData["mechanics"]["debuffs"][string];
type Effect = NonNullable<Debuff["then"]>["effect"];

/** More players than this with one mechanic's debuff at once are only ringed. */
export const CROWD = 5;
/** How long a debuff that ended too soon, or wasn't dispelled, is still marked. */
export const EARLY_MS = 1200;
export const NOT_DISPELLED_MS = 1500;
/** A removal this close to a dispel of it was that dispel's. */
export const DISPEL_MATCH_MS = 100;
/** A removal this close to the carrier's death was the death's. */
const DIED_MS = 200;
/** An interval that ends this close to the pull's end wasn't removed. */
const OVER_MS = 50;
/** A countdown ring's radius, and how much further out each other ring on the same player sits. */
const MARK_R = 15;
const SLOT_PX = 5;
/** Further out where another layer rings the same player close in: a boss's target, one stack short of a limit, control. */
const HELD_PX = 2;
const ONE_SHORT_PX = 6;
/** Outside the crowd-control ring and its blocks (control.ts). */
const CONTROL_PX = 8;

const TONES: Record<Effect, Tone> = {
  drop: "warn",
  spread: "info",
  stack: "ok",
  explode: "bad",
  scream: "bad",
  wave: "warn",
  launch: "info",
  control: "bad",
};
/** A countdown to one of these is a warning to act on, which is never dropped for room. */
const URGENT: ReadonlySet<Effect> = new Set<Effect>(["drop", "explode", "scream"]);

/** One debuff on one player. */
export interface Mark {
  key: string;
  player: number;
  start: number;
  end: number;
  lastsMs: number | null;
  refreshedMs: number | null;
  dispellable: boolean;
  /** What it leads to, or that it needs a dispel. */
  words: string;
  tone: Tone;
  urgent: boolean;
  radiusYd: number | null;
  /** What may be said once it is gone; null when the log doesn't settle it. */
  ending: "early" | "not_dispelled" | null;
  /** From when more than `CROWD` had it, so it is only ringed; Infinity when never. */
  crowdedMs: number;
  /** How many other rings its player already had when it went on. */
  slot: number;
  /** When its player has another layer's ring, and how far out this one then sits. */
  taken: ReadonlyArray<{ start: number; end: number; px: number }>;
}

/** Whether these layers draw a debuff; the ones with stacks to a limit, tank stacks or a merge have their own. */
function drawn(debuff: Debuff, abilityId: number, merged: ReadonlySet<number>): boolean {
  return (!!debuff.then || debuff.dispellable) && !debuff.stack_limit && !debuff.tank_stacks && !merged.has(abilityId);
}

/** What it leads to. One with no length that can go off at a dispel says so: "Explodes on dispel". */
function wordsFor({ then, dispellable, no_fixed_length }: Debuff): string {
  if (!then) return "Needs dispel";
  return dispellable && no_fixed_length && then.when.includes("dispel") ? `${then.label} on dispel` : then.label;
}

/** Each mark's crowd, from what was on when each one landed: no later moment is read. */
function crowd(marks: ReadonlyArray<Mark & { mechanicId: string }>) {
  const on = new Map<string, Array<Mark & { mechanicId: string }>>();
  for (let i = 0; i < marks.length; ) {
    const start = marks[i]!.start;
    const landed: Array<Mark & { mechanicId: string }> = [];
    for (; i < marks.length && marks[i]!.start === start; i++) landed.push(marks[i]!);
    for (const mark of landed) on.set(mark.mechanicId, [...(on.get(mark.mechanicId) ?? []), mark]);
    for (const id of new Set(landed.map((m) => m.mechanicId))) {
      const now = on.get(id)!.filter((m) => m.end > start);
      on.set(id, now);
      if (new Set(now.map((m) => m.player)).size > CROWD) for (const m of now) m.crowdedMs = Math.min(m.crowdedMs, start);
    }
  }
}

/** When each player has a ring of the tanks, lethal or control layer. */
function ringsTaken(scene: LayerSource["scene"]): Map<number, Mark["taken"]> {
  const out = new Map<number, Array<Mark["taken"][number]>>();
  const add = (player: number, start: number, end: number, px: number) => {
    out.set(player, [...(out.get(player) ?? []), { start, end, px }]);
  };
  for (const h of scene.holds ?? []) add(h.player_id, h.start_ms, h.end_ms, HELD_PX);
  for (const c of scene.control ?? []) add(c.player_id, c.start_ms, c.end_ms ?? Infinity, CONTROL_PX);
  for (const l of scene.lethal ?? []) if (l.stacks === l.limit - 1) add(l.player_id, l.start_ms, l.end_ms, ONE_SHORT_PX);
  return out;
}

/** Every mark of the pull, in the order they went on. */
export function marksOf({ scene, positions, timeline, units }: LayerSource): Mark[] {
  const taken = ringsTaken(scene);
  const debuffs = scene.mechanics?.debuffs ?? {};
  const merged = new Set((scene.merges ?? []).map((m) => m.ability_id));
  const dispels = new Map<string, number[]>();
  for (const event of scene.dispels ?? []) {
    for (const r of event.removed) {
      const key = `${r.player_id}:${r.aura_id}`;
      dispels.set(key, [...(dispels.get(key) ?? []), event.t_ms]);
    }
  }
  // With dispels missing, one that was dispelled would read as not.
  const dispelsMissing = (scene.gaps ?? []).some((g) => g.section === "dispels");
  const marks: Array<Mark & { mechanicId: string }> = [];
  for (const { actor_id: player, intervals } of positions.debuffs ?? []) {
    const unit: Unit | undefined = units.get(String(player));
    for (const interval of intervals) {
      const { ability_id: ability, start_ms: start, end_ms: end } = interval;
      const debuff = debuffs[String(ability)];
      if (!unit || !debuff || !drawn(debuff, ability, merged)) continue;
      const lastsMs = debuff.lasts_ms;
      const removed =
        end >= timeline.duration_ms - OVER_MS ||
        (dispels.get(`${player}:${ability}`) ?? []).some((t) => Math.abs(t - end) <= DISPEL_MATCH_MS) ||
        unit.deaths.some((t) => Math.abs(t - end) <= DIED_MS) ||
        deathAt(unit, end) !== null ||
        intervals.some((o) => o !== interval && o.ability_id === ability && Math.abs(o.start_ms - end) <= DISPEL_MATCH_MS);
      const how = removed ? null : endingOf(interval, lastsMs);
      const notDispelled = how === "ran_out" && debuff.dispellable && !dispelsMissing;
      const then = debuff.then;
      marks.push({
        key: `mark:${player}:${ability}:${start}`,
        mechanicId: debuff.mechanic_id,
        player,
        start,
        end,
        lastsMs,
        refreshedMs: refreshedAt(interval),
        dispellable: debuff.dispellable,
        words: wordsFor(debuff),
        tone: debuff.dispellable ? "bad" : TONES[then!.effect],
        urgent: !!then && URGENT.has(then.effect),
        radiusYd: debuff.radius?.yd ?? null,
        ending: how === "early" ? "early" : notDispelled ? "not_dispelled" : null,
        crowdedMs: Infinity,
        slot: 0,
        taken: taken.get(player) ?? [],
      });
    }
  }
  marks.sort((a, b) => a.start - b.start || a.player - b.player || a.key.localeCompare(b.key));
  crowd(marks);
  const worn = new Map<number, Mark[]>();
  for (const mark of marks) {
    const others = (worn.get(mark.player) ?? []).filter((m) => m.end > mark.start);
    const taken = new Set(others.map((m) => m.slot));
    while (taken.has(mark.slot)) mark.slot += 1;
    worn.set(mark.player, [...others, mark]);
  }
  return marks;
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------

/** The circle each debuff with a radius reaches, round its carrier. */
export function drawAreas(marks: readonly Mark[], f: LayerFrame) {
  const { ctx } = f;
  for (const m of marks) {
    if (m.radiusYd === null || f.ms < m.start || f.ms >= m.end) continue;
    const u = f.unitAt(m.player);
    if (!u || u.at.dead) continue;
    const colour = f.palette[m.tone];
    const alpha = f.alpha(m.player);
    ctx.save();
    ctx.beginPath();
    ctx.arc(u.x, u.y, m.radiusYd * f.pxPerYd, 0, Math.PI * 2);
    if (f.ms < m.crowdedMs) {
      ctx.globalAlpha = 0.11 * alpha;
      ctx.fillStyle = colour;
      ctx.fill();
    }
    ctx.globalAlpha = 0.75 * alpha;
    ctx.strokeStyle = colour;
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.stroke();
    ctx.restore();
  }
}

/** The countdown rings with their words, and the broken ring of one that ended too soon or wasn't dispelled. */
export function drawRings(marks: readonly Mark[], f: LayerFrame) {
  for (const m of marks) {
    if (f.ms < m.start) break; // in start order
    const on = f.ms < m.end;
    const gone = m.ending === "early" ? EARLY_MS : NOT_DISPELLED_MS;
    if (!on && (m.ending === null || f.ms >= m.end + gone)) continue;
    const u = f.unitAt(m.player);
    if (!u || u.at.dead) continue;
    const room = m.taken.reduce((px, t) => (f.ms >= t.start && f.ms < t.end ? Math.max(px, t.px) : px), 0);
    const r = Math.max(MARK_R, f.radius(m.player) + 4) + m.slot * SLOT_PX + room;
    const alpha = f.alpha(m.player);
    const crowded = (on ? f.ms : m.end) >= m.crowdedMs;
    const at = { x: u.x, y: u.y, gap: r + 3 };
    if (!on) {
      const fade = alpha * (1 - (f.ms - m.end) / gone);
      ring(f.ctx, u.x, u.y, r, { colour: f.palette.mut, width: 2, sure: false, alpha: fade });
      if (crowded) continue;
      const what = m.ending === "early" ? "Ended early" : "Not dispelled";
      f.label({ key: `${m.key}:end`, what, ...at, tone: "mut", priority: LABEL_PRIORITY.note, alpha: fade });
      continue;
    }
    const left = timeLeft({ startMs: m.start, refreshedMs: m.refreshedMs }, f.ms, m.lastsMs);
    const part = left === null ? 1 : left / m.lastsMs!;
    ring(f.ctx, u.x, u.y, r, { colour: f.palette[m.tone], width: crowded ? 2 : 4, alpha }, part);
    if (crowded) continue;
    const up = m.lastsMs === null ? `Up ${seconds(f.ms - m.start)}` : null;
    f.label({
      key: m.key,
      what: up === null ? m.words : say(m.words, up),
      detail: left === null ? null : { leftMs: left },
      ...at,
      tone: m.tone,
      priority: m.urgent && left !== null ? LABEL_PRIORITY.act : LABEL_PRIORITY.now,
      alpha,
    });
  }
}

export const marked = defineLayer({
  id: "marked",
  sections: [],
  prepare: (source) => {
    const marks = marksOf(source).filter((m) => !m.dispellable);
    return marks.length ? marks : null;
  },
  draw: { ground: drawAreas, under: drawRings },
});
