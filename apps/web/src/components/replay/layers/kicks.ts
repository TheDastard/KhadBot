// apps/web/src/components/replay/layers/kicks.ts
//
// Kicks: a list in the top left corner, newest first, of every cast that must be kicked and every interrupt of an enemy,
// each ending as kicked (with who), gone off or its caster dead; and, at the moment of a kick, a ring on the kicker.
//
//   - A cast that must be kicked is listed from its start, as running; any other only from the moment it was kicked, so
//     the list never tells what is to come. One the log gives no ending for leaves without a word about it.
//   - The kicker is labelled with what they kicked, unless the cast's bar (casts.ts) is there to say it.
//   - The rows are placed with `clear`, after the casts layer has placed its bars (an earlier pass), so the list moves
//     down past a bar instead of covering it.

import { indexAtOrBefore, unitKey } from "../tracks";
import { seconds } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource, type UnitRef } from "./layer";
import { line, ring, textWidth } from "./paint";

const KICKED_MS = 5000;
const ENDED_MS = 3000;
/** How long a cast with no known end is listed as running. */
const OPEN_MS = 5000;
/** Interrupt rows this close to each other stopped one cast. */
const TOGETHER_MS = 100;
/** The ring on the kicker. */
const FLASH_MS = 1500;

const ROW_H = 22;
const HEAD_H = 18;
const MAX_ROWS = 8;
/** Below this width the floor is the pop-up replay's, where the list is the newest row alone and narrower. */
const SMALL_W = 500;
const PAD = 9;
const EDGE = 10;
const NAME_FONT = "600 12px 'IBM Plex Sans', sans-serif";
const NOTE_FONT = "500 11px 'IBM Plex Sans', sans-serif";

/** `open` while nothing says how it ended. */
type Outcome = "kicked" | "went_off" | "caster_died" | "open";

export interface KickRow {
  key: string;
  /** When the row appears: the start of a cast that must be kicked, else the moment it was kicked. */
  fromMs: number;
  startMs: number;
  /** When the outcome is known: the kick, the finish, or the last moment the cast can have run. */
  endMs: number;
  goneMs: number;
  name: string;
  lengthMs: number | null;
  outcome: Outcome;
  /** Who kicked it; empty when nobody did or the log doesn't say. */
  by: string[];
}

interface Flash {
  key: string;
  t: number;
  player: number;
  caster: UnitRef;
  spell: string;
  /** The cast's bar names this kicker. */
  barred: boolean;
}

export interface KickData {
  /** Newest first. */
  rows: KickRow[];
  flashes: Flash[];
  /** When each interrupt, and each cast that got through, happened; ascending. */
  landed: number[];
  missed: number[];
}

type Row = Omit<KickRow, "name" | "goneMs"> & { abilityId: number; ability: string };

const goneMs = (outcome: Outcome, endMs: number) =>
  endMs + (outcome === "kicked" ? KICKED_MS : outcome === "open" ? 0 : ENDED_MS);

export function prepareKicks({ scene, names }: LayerSource): KickData | null {
  const kicks = scene.kicks ?? [];
  const casts = (scene.casts ?? []).filter((c) => c.must_kick || c.kick);
  const rows: Row[] = [];
  const stopped = new Map<string, Array<{ from: number; to: number; row: Row; barred?: number | null }>>();
  const missed: number[] = [];

  for (const c of casts) {
    const at = c.kick?.t_ms ?? c.end_ms ?? c.start_ms + OPEN_MS;
    const outcome: Outcome = c.kick
      ? "kicked"
      : c.ended === "finished"
        ? "went_off"
        : c.ended === "caster_died"
          ? "caster_died"
          : "open";
    const by = c.kick?.player_id != null ? [names.unit(c.kick.player_id)] : [];
    const row: Row = {
      key: c.event_ref,
      fromMs: c.must_kick ? c.start_ms : at,
      startMs: c.start_ms,
      endMs: at,
      lengthMs: c.length_ms,
      outcome,
      by,
      abilityId: c.ability_id,
      ability: names.spell(c.ability_id),
    };
    rows.push(row);
    if (outcome === "went_off") missed.push(at);
    if (c.kick) {
      const key = `${unitKey(c.caster.actor_id, c.caster.instance)}:${c.ability_id}`;
      const list = stopped.get(key) ?? [];
      list.push({ from: c.start_ms, to: at + TOGETHER_MS, row, barred: c.kick.player_id });
      stopped.set(key, list);
    }
  }

  const flashes: Flash[] = [];
  const landed: number[] = [];
  for (const k of kicks) {
    const spell = names.spell(k.ability_id);
    if (k.outcome === "got_through") {
      missed.push(k.t_ms);
      rows.push({ key: k.event_ref, fromMs: k.t_ms, startMs: k.t_ms, endMs: k.t_ms, lengthMs: null, outcome: "went_off", by: [], abilityId: k.ability_id, ability: spell });
      continue;
    }
    landed.push(k.t_ms);
    const who = k.player_id === null ? null : names.unit(k.player_id);
    const key = `${unitKey(k.caster.actor_id, k.caster.instance)}:${k.ability_id}`;
    const list = stopped.get(key) ?? [];
    const found = list.find((s) => k.t_ms >= s.from && k.t_ms <= s.to);
    if (k.player_id !== null) flashes.push({ key: k.event_ref, t: k.t_ms, player: k.player_id, caster: k.caster, spell, barred: found?.barred === k.player_id });
    const row = found?.row;
    if (row) {
      if (who !== null && !row.by.includes(who)) row.by.push(who);
      continue;
    }
    // No bar: a channel or an instant.
    const own: Row = { key: k.event_ref, fromMs: k.t_ms, startMs: k.t_ms, endMs: k.t_ms, lengthMs: null, outcome: "kicked", by: who === null ? [] : [who], abilityId: k.ability_id, ability: spell };
    rows.push(own);
    list.push({ from: k.t_ms, to: k.t_ms + TOGETHER_MS, row: own });
    stopped.set(key, list);
  }
  if (!rows.length) return null;

  // Each spell's casts are numbered in the order they began, so two of one spell can be told apart.
  const seen = new Map<number, number>();
  const named = rows
    .sort((a, b) => a.startMs - b.startMs || a.key.localeCompare(b.key))
    .map(({ abilityId, ability, ...row }): KickRow => {
      const n = (seen.get(abilityId) ?? 0) + 1;
      seen.set(abilityId, n);
      return { ...row, name: n > 1 ? `${ability} ${n}` : ability, goneMs: goneMs(row.outcome, row.endMs) };
    });
  return {
    rows: named.sort((a, b) => b.fromMs - a.fromMs || a.key.localeCompare(b.key)),
    flashes,
    landed: landed.sort((a, b) => a - b),
    missed: missed.sort((a, b) => a - b),
  };
}

/** The rows listed at `ms`, newest first, at most `max`. */
export function kickRowsAt(data: Pick<KickData, "rows">, ms: number, max: number): KickRow[] {
  const out: KickRow[] = [];
  for (const r of data.rows) {
    if (ms < r.fromMs || ms >= r.goneMs) continue;
    out.push(r);
    if (out.length === max) break;
  }
  return out;
}

/** What a row says at its right end. */
export function kickNote(row: KickRow, ms: number): { text: string; tone: "ink" | "ok" | "bad" | "mut" } {
  if (ms < row.endMs) return { text: seconds(ms - row.startMs), tone: "ink" };
  if (row.outcome === "kicked") return { text: row.by.length ? `Kicked: ${row.by.join(", ")}` : "Kicked", tone: "ok" };
  if (row.outcome === "went_off") return { text: "Went off", tone: "bad" };
  return { text: "Caster died", tone: "mut" };
}

const count = (times: readonly number[], ms: number) => indexAtOrBefore(times, ms) + 1;

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------

/** `text`, cut with "…" to at most `room` pixels; a cast's number at its end stays, as it tells the rows apart. */
function cut(ctx: CanvasRenderingContext2D, font: string, text: string, room: number): string {
  if (textWidth(ctx, font, text) <= room) return text;
  const number = / \d+$/.exec(text)?.[0] ?? "";
  let out = text.slice(0, text.length - number.length);
  while (out.length > 1 && textWidth(ctx, font, `${out}…${number}`) > room) out = out.slice(0, -1).trimEnd();
  return `${out}…${number}`;
}

function panel(f: LayerFrame, x: number, y: number, w: number, h: number) {
  const { ctx, palette: p } = f;
  ctx.globalAlpha = 0.94;
  ctx.fillStyle = p.s1;
  ctx.fillRect(x, y, w, h);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = p.line;
  ctx.lineWidth = 1;
  ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
}

function drawList(data: KickData, f: LayerFrame) {
  const small = f.width < SMALL_W;
  const max = small ? 1 : Math.max(1, Math.min(MAX_ROWS, Math.floor((f.height * 0.45) / (ROW_H + 2))));
  const rows = kickRowsAt(data, f.ms, max);
  if (!rows.length) return;
  const { ctx, palette: p } = f;
  const w = Math.round(Math.min(f.width - 2 * EDGE, 270, Math.max(180, f.width * (small ? 0.45 : 0.42))));
  const title = `Kicks: ${count(data.landed, f.ms)} landed, ${count(data.missed, f.ms)} missed`;
  const head = f.clear({ x: EDGE, y: EDGE, w: Math.ceil(textWidth(ctx, NAME_FONT, title)) + 2 * PAD, h: HEAD_H }, "down");
  panel(f, head.x, head.y, head.w, head.h);
  ctx.font = NAME_FONT;
  ctx.textAlign = "left";
  ctx.fillStyle = p.ink;
  ctx.fillText(title, head.x + PAD, head.y + head.h / 2 + 0.5);

  for (const row of rows) {
    const { x, y } = f.clear({ x: EDGE, y: head.y, w, h: ROW_H }, "down");
    panel(f, x, y, w, ROW_H);
    const live = f.ms < row.endMs;
    const note = kickNote(row, f.ms);
    if (live && row.lengthMs) {
      ctx.globalAlpha = 0.35;
      ctx.fillStyle = p.warn;
      ctx.fillRect(x, y, w * Math.min(1, (f.ms - row.startMs) / row.lengthMs), ROW_H);
      ctx.globalAlpha = 1;
    }
    ctx.fillStyle = live ? p.warn : p[note.tone === "ink" ? "mut" : note.tone];
    ctx.fillRect(x, y, 3, ROW_H);
    const right = cut(ctx, NOTE_FONT, note.text, w * 0.6);
    const room = w - 2 * PAD - textWidth(ctx, NOTE_FONT, right) - 6;
    const name = cut(ctx, NAME_FONT, row.name, room);
    const mid = y + ROW_H / 2 + 0.5;
    ctx.font = NAME_FONT;
    ctx.textAlign = "left";
    ctx.fillStyle = p.ink;
    ctx.fillText(name, x + PAD, mid);
    ctx.font = NOTE_FONT;
    ctx.textAlign = "right";
    ctx.fillStyle = p[note.tone];
    ctx.fillText(right, x + w - PAD + 2, mid);
  }
}

/** Whether a caster has a bar under them: casts.ts draws none for one off the floor's view. */
function onFloor(f: LayerFrame, caster: UnitRef): boolean {
  const at = f.unitAt(caster);
  const r = f.radius(caster);
  return !!at && at.x >= -r && at.x <= f.width + r && at.y >= -r && at.y <= f.height + r;
}

const flashing = (data: KickData, ms: number) => data.flashes.filter((k) => ms >= k.t && ms < k.t + FLASH_MS);

export const kicks = defineLayer({
  id: "kicks",
  sections: ["kicks"],
  prepare: prepareKicks,
  draw: {
    under: (data, f) => {
      for (const k of flashing(data, f.ms)) {
        const from = f.unitAt(k.player);
        const to = f.unitAt(k.caster);
        if (!from || !to) continue;
        line(f.ctx, [from.x, from.y], [to.x, to.y], { colour: f.palette.ok, width: 2.5, alpha: (1 - (f.ms - k.t) / FLASH_MS) * f.alpha(k.player) });
      }
    },
    over: (data, f) => {
      for (const k of flashing(data, f.ms)) {
        const at = f.unitAt(k.player);
        if (!at) continue;
        const age = f.ms - k.t;
        const alpha = (1 - age / FLASH_MS) * f.alpha(k.player);
        ring(f.ctx, at.x, at.y, f.reducedMotion ? 15 : 11 + age / 90, { colour: f.palette.ok, width: 3, alpha });
        if (k.barred && f.shows("casts") && onFloor(f, k.caster)) continue;
        f.label({ key: `kick:${k.key}`, what: "Kick", detail: k.spell, x: at.x, y: at.y, gap: f.radius(k.player) + 6, tone: "ok", priority: 1, alpha: f.alpha(k.player) });
      }
    },
    hud: drawList,
  },
});
