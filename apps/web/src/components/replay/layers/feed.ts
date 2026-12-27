// apps/web/src/components/replay/layers/feed.ts
//
// The utility feed: up to six lines in the bottom left, the newest nearest the corner, each for 4.5 s. It lists what one
// of the raid did for others, as the scene chose it (no personal or self-cast spell is in these sections):
//
//   - raid cooldowns and spells on another player (`utility`), grips, and every placed spell. One whose place the log
//     doesn't give says so: this line is the only place it shows;
//   - a dispel that removed three or more at once (a single one is the dispels layer's);
//   - crowd control, counted per cast ("4 caught"), but none on a boss and none of a placed spell or a grip, which have
//     their own lines.

import { feedLine, PLACE_NOT_KNOWN } from "../wording";

import { refKey } from "./frame";
import { defineLayer, type LayerFrame, type LayerSource, type UnitRef } from "./layer";
import { textWidth } from "./paint";

export const LINE_MS = 4500;
export const MAX_LINES = 6;
/** A dispel that takes this many at once is a group dispel. */
const GROUP_DISPEL = 3;
/** Crowd control by one player with one spell this close together is one cast's. */
const SAME_CAST_MS = 700;

const FONT = "500 13px 'IBM Plex Sans', sans-serif";
const PAD = 10;
const LINE_H = 24;
/** A line and the gap above it. */
const STEP = LINE_H + 2;
/** From the floor's left and bottom edges, as the boxes in the corners are (frame.ts). */
const EDGE = 10;
/** Below this width, as on the pop-up's floor or a narrow window, the feed has a line or two, and wider ones. */
const SMALL_W = 500;
const SMALL_LINES = 2;
const SMALL_WIDTH_SHARE = 0.8;
/** The shares of the floor the feed may take: the recent casts have the other side. */
const WIDTH_SHARE = 0.55;
const HEIGHT_SHARE = 0.5;

export type FeedTone = "ok" | "info" | "cc";

export interface Entry {
  t: number;
  tone: FeedTone;
  words: string;
  /** For crowd control: when each one caught was, so the count never runs ahead. */
  caught?: number[];
}

// ---------------------------------------------------------------------------
// Preparing
// ---------------------------------------------------------------------------

/** Every line of the pull, in time order. */
export function entriesOf({ scene, names, units }: LayerSource): Entry[] {
  const out: Entry[] = [];
  const who = (unit: UnitRef) => names.unit(unit);
  const placed = new Map(scene.placed.map((p) => [p.event_ref, p]));
  const line = (t: number, tone: FeedTone, by: number, spell: number, ...details: Array<string | null>) =>
    out.push({ t, tone, words: feedLine(who(by), names.spell(spell), ...details) });

  for (const u of scene.utility) {
    if (placed.has(u.event_ref)) continue;
    line(u.t_ms, u.target ? "info" : "ok", u.by, u.ability_id, u.target ? who(u.target) : null);
  }
  for (const p of placed.values()) line(p.t_ms, "ok", p.by, p.ability_id, p.place === "unknown" ? PLACE_NOT_KNOWN : null);
  for (const g of scene.grips) line(g.t_ms, "info", g.by, g.ability_id, g.target ? who(g.target) : null);
  for (const d of scene.dispels) {
    if (d.by !== null && d.removed.length >= GROUP_DISPEL) line(d.t_ms, "ok", d.by, d.ability_id, `${d.removed.length} removed`);
  }

  // Their spells' own control auras would say them twice.
  const said = new Set([...scene.placed, ...scene.grips].map((s) => names.spell(s.ability_id)));
  const holds = [
    ...scene.control.map((c) => ({ by: c.by, ability: c.ability_id, start: c.start_ms, unit: c.player_id as UnitRef })),
    ...scene.enemy_control.map((c) => ({ by: c.by, ability: c.ability_id, start: c.start_ms, unit: c.unit as UnitRef })),
  ].sort((a, b) => a.start - b.start);
  const casts = new Map<string, { t: number; by: number; spell: string; units: Set<string>; caught: number[] }>();
  const done: Array<{ t: number; by: number; spell: string; caught: number[] }> = [];
  for (const h of holds) {
    const spell = names.spell(h.ability);
    if (h.by === null || said.has(spell) || units.get(refKey(h.unit))?.boss) continue;
    const key = `${h.by}:${spell}`;
    let cast = casts.get(key);
    if (!cast || h.start - cast.t > SAME_CAST_MS) {
      cast = { t: h.start, by: h.by, spell, units: new Set(), caught: [] };
      casts.set(key, cast);
      done.push(cast);
    }
    if (cast.units.has(refKey(h.unit))) continue;
    cast.units.add(refKey(h.unit));
    cast.caught.push(h.start);
  }
  for (const c of done) out.push({ t: c.t, tone: "cc", words: feedLine(who(c.by), c.spell), caught: c.caught });

  return out.sort((a, b) => a.t - b.t);
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------

/** The lines at `ms`, newest first, the same words only once. */
export function linesAt(entries: readonly Entry[], ms: number, most = MAX_LINES): Array<{ words: string; tone: FeedTone }> {
  let lo = 0;
  let hi = entries.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (entries[mid]!.t <= ms) lo = mid + 1;
    else hi = mid;
  }
  const out: Array<{ words: string; tone: FeedTone }> = [];
  for (let i = lo - 1; i >= 0 && out.length < most && ms < entries[i]!.t + LINE_MS; i--) {
    const { words, tone, caught } = entries[i]!;
    const text = caught ? `${words}, ${caught.filter((t) => t <= ms).length} caught` : words;
    if (!out.some((line) => line.words === text)) out.push({ words: text, tone });
  }
  return out;
}

function draw(entries: Entry[], f: LayerFrame) {
  const { ctx, palette: p } = f;
  // A small floor, as in the pop-up, has room for fewer.
  const small = f.width < SMALL_W;
  const share = small ? HEIGHT_SHARE / 2 : HEIGHT_SHARE;
  const most = Math.max(1, Math.min(small ? SMALL_LINES : MAX_LINES, Math.floor((f.height * share) / STEP)));
  const widest = Math.floor(f.width * (small ? SMALL_WIDTH_SHARE : WIDTH_SHARE));
  // Up from the bottom edge, past whatever is there: the kick list comes down this side and can be long.
  let y = f.height - EDGE - LINE_H;
  for (const { words, tone } of linesAt(entries, f.ms, most)) {
    const w = Math.min(widest, Math.ceil(textWidth(ctx, FONT, words)) + 2 * PAD + 3);
    while (y >= EDGE && !f.free({ x: EDGE, y, w, h: LINE_H })) y -= STEP;
    if (y < EDGE) return;
    const box = { x: EDGE, y, w, h: LINE_H };
    f.solid(box);
    y -= STEP;
    ctx.save();
    ctx.globalAlpha = 0.93;
    ctx.fillStyle = p.s1;
    ctx.fillRect(box.x, box.y, box.w, box.h);
    ctx.globalAlpha = 1;
    ctx.fillStyle = p[tone];
    ctx.fillRect(box.x, box.y, 3, box.h);
    ctx.font = FONT;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = p.ink;
    ctx.fillText(words, box.x + 3 + PAD, box.y + box.h / 2 + 0.5, box.w - 3 - 2 * PAD);
    ctx.restore();
  }
}

export const feed = defineLayer({
  id: "feed",
  sections: ["utility", "grips", "dispels", "control", "enemy_control", "placed"],
  prepare: (source) => {
    const entries = entriesOf(source);
    return entries.length ? entries : null;
  },
  draw: { hud: draw },
});
