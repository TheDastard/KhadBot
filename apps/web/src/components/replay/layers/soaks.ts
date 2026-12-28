// apps/web/src/components/replay/layers/soaks.ts
//
// Soaks: who took each, and what was missed.
//
//   - A tick where each landing was, from where the players it hit stood: a player's own for an orb, the middle of the
//     group for a shared hit (dashed, being worked out). A check, or "!" for too few or too many in it.
//   - At the moment, a ring spreads from the players who took it, with their name ("Soaked: Aria") or the count of a
//     shared hit ("3 in", "4 in, 6 needed", "2 in, 1 needed"). A small group also has a dashed circle round it; one
//     of more than `MANY_HIT` would cover the raid, so it has its rings and its count alone.
//   - A player hit while a debuff made that hit worse is ringed: "Hit with <debuff>".
//   - A box in the top left counts the mechanic: taken, missed ("Missed: 2"), and hit while vulnerable where the
//     scene says a landing lists the hit. The log never says where a missed one was, so nothing marks it on the floor.

import { LABEL_PRIORITY, type Box } from "../labels";

import { MANY_HIT } from "./casts";
import { defineLayer, type LayerFrame, type LayerSource, type Spot } from "./layer";
import { ring, textWidth } from "./paint";

/** How long a landing flashes and is named, and a hit on a vulnerable player is marked. */
const FLASH_MS = 1500;
const HIT_MS = 3500;
/** Ticks and the box stay this long after an occurrence's last row, the ticks fading. */
const TAIL_MS = 5000;
const TICK_R = 7.5;
/** Below this width the floor has room for one box. */
const SMALL_W = 500;

const BOX_FONT = "600 13px 'IBM Plex Sans', sans-serif";
const BOX_PAD = 10;
const BOX_GAP = 14;
const BOX_H = 42;

export type BoxTone = "ink" | "mut" | "ok" | "bad" | "warn";

/** A summary box in the top left corner (merges.ts draws one too): a title, and counts under it, each in its tone. */
export function summaryBox(f: LayerFrame, title: string, parts: ReadonlyArray<readonly [string, BoxTone]>): Box {
  const { ctx, palette: p } = f;
  const widths = parts.map(([text]) => textWidth(ctx, BOX_FONT, text));
  const row = widths.reduce((sum, w) => sum + w, 0) + BOX_GAP * Math.max(0, parts.length - 1);
  const box = f.corner("top-left", Math.ceil(Math.max(textWidth(ctx, BOX_FONT, title), row)) + 2 * BOX_PAD + 3, BOX_H);
  ctx.save();
  ctx.globalAlpha = 0.93;
  ctx.fillStyle = p.s1;
  ctx.fillRect(box.x, box.y, box.w, box.h);
  ctx.globalAlpha = 1;
  ctx.fillStyle = parts.some(([, tone]) => tone === "bad") ? p.bad : p.ok;
  ctx.fillRect(box.x, box.y, 3, box.h);
  ctx.font = BOX_FONT;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  const x = box.x + 3 + BOX_PAD;
  ctx.fillStyle = p.ink;
  ctx.fillText(title, x, box.y + 12);
  let at = x;
  parts.forEach(([text, tone], i) => {
    ctx.fillStyle = p[tone];
    ctx.fillText(text, at, box.y + 30);
    at += widths[i]! + BOX_GAP;
  });
  ctx.restore();
  return box;
}

interface Landing {
  key: string;
  t: number;
  /** When its occurrence's last row is: the ticks fade from there. */
  end: number;
  shared: boolean;
  /** Its place in the occurrence, from 1. */
  index: number;
  players: Array<{ id: number; name: string; at: Spot | null }>;
  /** Where its tick goes; null when the log places nobody in it. */
  tick: Spot | null;
  short: boolean;
  over: boolean;
  needed: number | null;
  max: number | null;
}

interface Hit {
  key: string;
  t: number;
  player: number;
  /** The soak whose landing lists this hit, if any: only its box counts it. */
  soakRef: string | null;
  debuff: string;
  at: Spot | null;
  killed: boolean;
}

interface Occurrence {
  name: string;
  shared: boolean;
  /** The first and last landing or miss. */
  first: number;
  end: number;
  landings: Landing[];
  missed: number[];
  hits: Hit[];
}

interface Soaks {
  occurrences: Occurrence[];
  hits: Hit[];
}

/** The middle of where a shared hit's players stood, those on the first one's map. */
function middle(spots: ReadonlyArray<Spot | null>): Spot | null {
  const known = spots.filter((s): s is Spot => s !== null);
  const on = known.filter((s) => s.uimap_id === known[0]!.uimap_id);
  if (!on.length) return null;
  const mean = (of: (s: Spot) => number) => on.reduce((sum, s) => sum + of(s), 0) / on.length;
  return { x: mean((s) => s.x), y: mean((s) => s.y), uimap_id: on[0]!.uimap_id };
}

function prepare({ scene, names }: LayerSource): Soaks | null {
  const hits: Hit[] = (scene.vulnerable ?? [])
    .filter((v) => !v.immune)
    .map((v) => ({
      key: `vuln:${v.event_ref}`,
      t: v.t_ms,
      player: v.player_id,
      soakRef: v.soak_ref,
      debuff: names.spell(v.aura_ability_id),
      at: v.at,
      killed: v.killed,
    }));
  const occurrences: Occurrence[] = (scene.soaks ?? []).flatMap((s) => {
    const missed = s.missed.map((m) => m.t_ms);
    const times = [...s.landings.map((l) => l.t_ms), ...missed];
    if (!times.length) return [];
    const first = Math.min(...times);
    const end = Math.max(...times);
    const landings = s.landings.map((l, i): Landing => {
      const players = l.players.map((pl) => ({ id: pl.player_id, name: names.unit(pl.player_id), at: pl.at }));
      return {
        key: `soak:${l.players[0]?.event_ref ?? `${s.event_ref}:${i}`}`,
        t: l.t_ms,
        end,
        shared: s.shared,
        index: i + 1,
        players,
        tick: players.length > 1 ? middle(players.map((pl) => pl.at)) : (players[0]?.at ?? null),
        short: l.short,
        over: l.over_soaked,
        needed: s.needed,
        max: s.max_players,
      };
    });
    const mine = hits.filter((h) => h.soakRef === s.event_ref);
    return [{ name: s.name, shared: s.shared, first, end, landings, missed, hits: mine }];
  });
  return occurrences.length || hits.length ? { occurrences, hits } : null;
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------

const wrong = (l: Landing) => l.short || l.over;

/** A tick: a disc with a check, or "!" when the landing had too few or too many. A group's is dashed. */
function drawTick(f: LayerFrame, x: number, y: number, bad: boolean, sure: boolean) {
  const { ctx, palette: p } = f;
  const colour = bad ? p.bad : p.ok;
  ctx.beginPath();
  ctx.arc(x, y, TICK_R, 0, Math.PI * 2);
  ctx.fillStyle = p.bg;
  ctx.fill();
  ring(ctx, x, y, TICK_R, { colour, width: 2, sure });
  ctx.beginPath();
  if (bad) {
    ctx.moveTo(x, y - 4);
    ctx.lineTo(x, y + 1);
    ctx.moveTo(x, y + 3.5);
    ctx.lineTo(x, y + 4);
  } else {
    ctx.moveTo(x - 3.5, y);
    ctx.lineTo(x - 1, y + 3);
    ctx.lineTo(x + 4, y - 3);
  }
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2;
  ctx.lineCap = "round";
  ctx.stroke();
}

/** Ticks of the landings so far, under the units. */
function ticks(data: Soaks, f: LayerFrame) {
  const { ctx } = f;
  for (const o of data.occurrences) {
    if (f.ms < o.first || f.ms > o.end + TAIL_MS) continue;
    const alpha = f.ms > o.end ? 0.85 * (1 - (f.ms - o.end) / TAIL_MS) : 0.85;
    for (const l of o.landings) {
      if (l.t > f.ms) continue;
      const at = f.spot(l.tick);
      if (!at) continue;
      ctx.globalAlpha = alpha * Math.max(...l.players.map((pl) => f.alpha(pl.id)));
      drawTick(f, at[0], at[1], wrong(l), l.players.length === 1);
    }
  }
}

/** Where a player of a landing is now, or where the landing had them. */
function whereNow(f: LayerFrame, player: { id: number; at: Spot | null }): readonly [number, number] | null {
  const unit = f.unitAt(player.id);
  return unit ? [unit.x, unit.y] : f.spot(player.at);
}

/** The count of a shared landing. */
function countWords(l: Landing): string {
  const n = l.players.length;
  if (l.over && l.max !== null) return `${n} in, ${l.max} needed`;
  if (l.needed !== null) return `${n} in, ${l.needed} needed`;
  return `Strike ${l.index}: ${n} in`;
}

/** The moment a soak lands: rings on who took it, and their name or the count. */
function flash(f: LayerFrame, l: Landing) {
  const { ctx, palette: p } = f;
  const age = (f.ms - l.t) / FLASH_MS;
  const fade = 1 - age;
  const tone = wrong(l) ? "bad" : "ok";
  const at = l.players.flatMap((pl) => {
    const xy = whereNow(f, pl);
    return xy ? [{ pl, xy }] : [];
  });
  if (!at.length) return;
  if (l.shared) {
    // Where they stood when it hit, not where they have run since.
    const group = l.players.flatMap((pl) => {
      const xy = f.spot(pl.at);
      return xy ? [xy] : [];
    });
    const spots = group.length ? group : at.map((a) => a.xy);
    const x = spots.reduce((sum, a) => sum + a[0], 0) / spots.length;
    const y = spots.reduce((sum, a) => sum + a[1], 0) / spots.length;
    // The group, not the soak's size, which the log doesn't say: dashed round whoever was in it.
    const small = l.players.length <= MANY_HIT;
    const r = small && spots.length > 1 ? Math.max(26, ...spots.map((a) => Math.hypot(a[0] - x, a[1] - y) + 14)) : 0;
    const colour = wrong(l) ? p.bad : p.info;
    if (r) {
      ctx.globalAlpha = fade * 0.18;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = colour;
      ctx.fill();
      ctx.globalAlpha = 1;
      ring(ctx, x, y, r, { colour, width: 2.5, sure: false, alpha: fade });
    }
    for (const a of at) {
      ring(ctx, a.xy[0], a.xy[1], 13, { colour: wrong(l) ? p.bad : p.ok, width: 2.5, alpha: fade * f.alpha(a.pl.id) });
    }
    const alone = l.players.length === 1 && !wrong(l) && l.needed === null;
    f.label({
      key: l.key,
      what: alone ? "Soaked" : countWords(l),
      detail: alone ? at[0]!.pl.name : null,
      x,
      // Over the circle, or without one over the group's topmost player, so the count still reads as theirs.
      y: small ? y - r : Math.min(...spots.map((a) => a[1])),
      gap: r ? 4 : f.radius(at[0]!.pl.id),
      tone: wrong(l) ? "bad" : "info",
      priority: wrong(l) ? LABEL_PRIORITY.now : LABEL_PRIORITY.note,
      alpha: Math.min(1, fade * 2),
    });
    return;
  }
  for (const a of at) {
    const alpha = fade * f.alpha(a.pl.id);
    ring(ctx, a.xy[0], a.xy[1], f.reducedMotion ? 14 : 9 + age * 20, { colour: p[tone], width: 3, alpha });
    f.label({
      key: l.key,
      what: "Soaked",
      detail: a.pl.name,
      x: a.xy[0],
      y: a.xy[1],
      gap: f.radius(a.pl.id),
      tone,
      priority: LABEL_PRIORITY.note,
      alpha: Math.min(1, fade * 2) * f.alpha(a.pl.id),
    });
  }
}

/** The flashes of new landings, over the units. */
function flashes(data: Soaks, f: LayerFrame) {
  for (const o of data.occurrences) {
    if (f.ms < o.first || f.ms > o.end + FLASH_MS) continue;
    for (const l of o.landings) if (l.t <= f.ms && f.ms < l.t + FLASH_MS) flash(f, l);
  }
  for (const h of data.hits) {
    if (h.t > f.ms || f.ms >= h.t + HIT_MS) continue;
    const unit = f.unitAt(h.player);
    const xy = whereNow(f, { id: h.player, at: h.at });
    if (!xy) continue;
    const alpha = f.alpha(h.player);
    ring(f.ctx, xy[0], xy[1], 15, { colour: f.palette.bad, width: 3.5, alpha });
    f.label({
      key: h.key,
      what: `Hit with ${h.debuff}`,
      // Only once the death is recorded: the log's death may follow the hit by a moment.
      detail: h.killed && unit?.at.dead ? "Died" : null,
      x: xy[0],
      y: xy[1],
      gap: f.radius(h.player),
      side: "below",
      tone: "bad",
      priority: LABEL_PRIORITY.now,
      alpha,
    });
  }
}

/** What each occurrence under way has counted so far; on a small floor, the latest one alone. */
function counts(data: Soaks, f: LayerFrame) {
  const under = data.occurrences.filter((o) => f.ms >= o.first && f.ms <= o.end + TAIL_MS);
  const boxed: Array<readonly [string, Array<readonly [string, BoxTone]>]> = [];
  for (const o of under) {
    const landed = o.landings.filter((l) => l.t <= f.ms);
    const missed = o.missed.filter((t) => t <= f.ms).length;
    const short = landed.filter((l) => l.short).length;
    const over = landed.filter((l) => l.over).length;
    const hits = o.hits.filter((h) => h.t <= f.ms);
    const parts: Array<readonly [string, BoxTone]> = [];
    // A lone shared hit with nothing wrong says it all on the floor.
    const lone = o.shared && landed.length === 1 && !(missed || short || over || hits.length);
    if (landed.length && !lone) parts.push([o.shared ? `Strikes: ${landed.length}` : `Soaked: ${landed.length}`, "ok"]);
    if (missed) parts.push([`Missed: ${missed}`, "bad"]);
    if (short) parts.push([`Short: ${short}`, "bad"]);
    if (over) parts.push([`Too many: ${over}`, "bad"]);
    if (hits.length) parts.push([`Hit with ${hits[0]!.debuff}: ${hits.length}`, "bad"]);
    if (parts.length) boxed.push([o.name, parts]);
  }
  for (const [name, parts] of f.width < SMALL_W ? boxed.slice(-1) : boxed) summaryBox(f, name, parts);
}

export const soaks = defineLayer({
  id: "soaks",
  sections: ["soaks", "vulnerable"],
  prepare,
  draw: { under: ticks, over: flashes, hud: counts },
});
