// apps/web/src/components/replay/layers/followed.ts
//
// The followed player's casts, from their own request (docs/encounter/replay-scene.md, "One player's casts"); nothing
// is drawn, or asked for, with nobody followed. The route sends casts only, so no aura of theirs is here (WEB-57).
//
//   - A bar under their marker while a cast with a cast time runs, filling over its own length. One the log gives no
//     ending has a dashed, unfilled bar.
//   - For a cast that finished, a line to whoever it was on: dashed while it is cast, since the log names them only at
//     the finish, solid from then (an instant at once), as casts.ts draws an enemy's.
//   - A box in the bottom right with their last five casts, newest first, each listed once the log has it: a finished
//     one at its finish, one without an ending when the next cast starts or they die, struck through.

import { seconds, times } from "../wording";

import { defineLayer, type LayerFrame, type LayerSource, type PlayerCastsData, type UnitRef } from "./layer";
import { line, textWidth } from "./paint";

type PlayerCast = PlayerCastsData["casts"][number];

/** How long the line to a cast's target stays. */
export const TARGET_MS = 1200;
/** The longest an unfinished cast keeps its bar: the next cast start can come long after it was given up. */
export const UNFINISHED_MS = 2500;
export const RECENT = 5;

const BAR_H = 6;
const BAR_MIN_W = 80;
const NAME_H = 14;
/** Room for the player's name, written under their marker. */
const BELOW_NAME = 18;

const BAR_FONT = "12px 'IBM Plex Sans', sans-serif";
const TITLE_FONT = "600 12px 'IBM Plex Sans', sans-serif";
const ROW_H = 17;
const BOX_PAD = 8;
/** The share of the floor's width the recent casts may take; the feed has the other side. */
const BOX_SHARE = 0.4;

interface Bar {
  start: number;
  /** When it is gone. */
  end: number;
  words: string;
  /** False when the log has no ending. */
  sure: boolean;
}

interface Line {
  /** When the cast started; `t` for an instant. */
  from: number;
  /** When it finished, naming its target. */
  t: number;
  target: UnitRef;
}

interface Row {
  t: number;
  words: string;
  struck: boolean;
}

interface Followed {
  player: number;
  title: string;
  /** Each in time order, `casting` by its start. */
  bars: Bar[];
  lines: Line[];
  casting: Line[];
  rows: Row[];
}

// ---------------------------------------------------------------------------
// Preparing
// ---------------------------------------------------------------------------

/** When the log has how a cast went; null when it never says. */
function knownAt(c: PlayerCast): number | null {
  if (c.ended === "instant") return c.t_ms;
  return c.end_ms;
}

function prepare({ followed, names, units }: LayerSource): Followed | null {
  if (!followed) return null;
  const unplaced = new Map(followed.unplaced_units.map((u) => [`${u.actor_id}:${u.instance}`, u.name]));
  const player = followed.player_id;
  const bars: Bar[] = [];
  const lines: Line[] = [];
  const rows: Row[] = [];
  for (const c of [...followed.casts].sort((a, b) => a.t_ms - b.t_ms)) {
    const spell = names.spell(c.ability_id);
    const known = knownAt(c);
    if (c.ended !== "instant") {
      const sure = c.ended === "finished";
      const end = sure ? (c.end_ms ?? c.t_ms) : Math.min(c.end_ms ?? Infinity, c.t_ms + UNFINISHED_MS);
      if (end > c.t_ms) bars.push({ start: c.t_ms, end, words: spell, sure });
    }
    if (known === null) continue;
    // Only another player is named after the spell; an add is where the line goes.
    const target = c.target;
    const isPlayer = target !== null && units.get(String(target.actor_id))?.kind === "player";
    const who = !isPlayer ? null : (unplaced.get(`${target.actor_id}:${target.instance}`) ?? names.unit(target.actor_id));
    if (target !== null && c.ended !== "not_finished") lines.push({ from: c.t_ms, t: known, target: isPlayer ? target.actor_id : target });
    rows.push({ t: known, words: who === null ? spell : `${spell}, ${who}`, struck: c.ended === "not_finished" });
  }
  if (!bars.length && !rows.length) return null;
  const casting = lines.filter((l) => l.from < l.t);
  lines.sort((a, b) => a.t - b.t);
  rows.sort((a, b) => a.t - b.t);
  return { player, title: `${names.unit(player)}: Recent casts`, bars, lines, casting, rows };
}

/** The last of `items`, in time order, at or before `ms`; -1 before the first. */
function lastAt<T>(items: readonly T[], ms: number, at: (item: T) => number): number {
  let lo = 0;
  let hi = items.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (at(items[mid]!) <= ms) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

// ---------------------------------------------------------------------------
// At the marker
// ---------------------------------------------------------------------------

function targetLine(data: Followed, f: LayerFrame) {
  const from = f.unitAt(data.player);
  if (!from || from.at.dead) return;
  const aim = (cast: Line, sure: boolean) => {
    const to = f.unitAt(cast.target);
    if (to) line(f.ctx, [from.x, from.y], [to.x, to.y], { colour: f.palette.acc, width: 1.5, sure });
  };
  // The one finished last, and the one being cast now.
  const done = data.lines[lastAt(data.lines, f.ms, (l) => l.t)];
  if (done && f.ms < done.t + TARGET_MS) aim(done, true);
  const next = data.casting[lastAt(data.casting, f.ms, (l) => l.from)];
  if (next && f.ms < next.t) aim(next, false);
}

function castBar(data: Followed, f: LayerFrame) {
  const bar = data.bars[lastAt(data.bars, f.ms, (b) => b.start)];
  if (!bar || f.ms >= bar.end) return;
  const me = f.unitAt(data.player);
  if (!me || me.at.dead) return;
  const { ctx, palette: p } = f;
  const words = bar.sure ? bar.words : `${bar.words}, up ${seconds(f.ms - bar.start)}`;
  const w = Math.min(f.width, Math.max(BAR_MIN_W, textWidth(ctx, BAR_FONT, words.replace(/\d/g, "0")) + 8));
  const h = BAR_H + 2 + NAME_H;
  const below = { x: me.x - w / 2, y: me.y + f.radius(data.player) + BELOW_NAME, w, h };
  const up = below.y + h > f.height;
  const box = f.clear(up ? { ...below, y: me.y - f.radius(data.player) - BELOW_NAME - h } : below, up ? "up" : "down");
  const x = box.x + (box.w - BAR_MIN_W) / 2;

  ctx.fillStyle = p.bg;
  ctx.fillRect(x - 1, box.y - 1, BAR_MIN_W + 2, BAR_H + 2);
  ctx.fillStyle = p.s3;
  ctx.fillRect(x, box.y, BAR_MIN_W, BAR_H);
  if (bar.sure) {
    ctx.fillStyle = p.acc;
    ctx.fillRect(x, box.y, BAR_MIN_W * Math.min(1, (f.ms - bar.start) / (bar.end - bar.start)), BAR_H);
  } else {
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = p.mut;
    ctx.lineWidth = 1;
    ctx.strokeRect(x, box.y, BAR_MIN_W, BAR_H);
    ctx.setLineDash([]);
  }
  ctx.font = BAR_FONT;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.lineWidth = 3;
  ctx.strokeStyle = p.bg;
  const mid = box.y + BAR_H + 2 + NAME_H / 2;
  ctx.strokeText(words, box.x + box.w / 2, mid);
  ctx.fillStyle = p.ink;
  ctx.fillText(words, box.x + box.w / 2, mid);
}

// ---------------------------------------------------------------------------
// The box
// ---------------------------------------------------------------------------

/** The newest rows at `ms`, the same cast over and over counted once: "3× Soul Fragment". */
export function recentRows(rows: readonly Row[], ms: number): Array<{ words: string; struck: boolean }> {
  const out: Array<{ words: string; struck: boolean; n: number }> = [];
  for (let i = lastAt(rows, ms, (r) => r.t); i >= 0; i--) {
    const row = rows[i]!;
    const last = out.at(-1);
    if (last && last.words === row.words && last.struck === row.struck) last.n += 1;
    else if (out.length === RECENT) break;
    else out.push({ words: row.words, struck: row.struck, n: 1 });
  }
  return out.map((r) => ({ words: times(r.n, r.words), struck: r.struck }));
}

function recentBox(data: Followed, f: LayerFrame) {
  const rows = recentRows(data.rows, f.ms);
  if (!rows.length) return;
  const { ctx, palette: p } = f;
  const widest = Math.max(textWidth(ctx, TITLE_FONT, data.title), ...rows.map((r) => textWidth(ctx, BAR_FONT, r.words)));
  const w = Math.min(Math.floor(f.width * BOX_SHARE), Math.ceil(widest) + 2 * BOX_PAD);
  const box = f.corner("bottom-right", w, (rows.length + 1) * ROW_H + 6);
  ctx.save();
  ctx.globalAlpha = 0.93;
  ctx.fillStyle = p.s1;
  ctx.fillRect(box.x, box.y, box.w, box.h);
  ctx.globalAlpha = 1;
  const right = box.x + box.w - BOX_PAD;
  const room = box.w - 2 * BOX_PAD;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.font = TITLE_FONT;
  ctx.fillStyle = p.acc;
  ctx.fillText(data.title, right, box.y + 3 + ROW_H / 2, room);
  ctx.font = BAR_FONT;
  rows.forEach((row, i) => {
    const y = box.y + 3 + (i + 1.5) * ROW_H;
    ctx.fillStyle = i === 0 && !row.struck ? p.ink : p.mut;
    ctx.fillText(row.words, right, y, room);
    if (row.struck) {
      const length = Math.min(room, textWidth(ctx, BAR_FONT, row.words));
      ctx.fillRect(right - length, y, length, 1.5);
    }
  });
  ctx.restore();
}

export const followed = defineLayer({
  id: "followed",
  sections: [],
  follows: true,
  prepare,
  draw: {
    under: targetLine,
    over: castBar,
    hud: recentBox,
  },
});
