// apps/web/src/components/replay/layers/merges.ts
//
// Merges: each player's count, and what two made by meeting.
//
//   - A badge at the corner of whoever holds the debuff, so their class colour stays visible. A count the log gives (a
//     wrong total) is a filled disc; a starting count worked out from other rows is a dashed ring, and one nobody can
//     tell is "?". A badge takes the first free corner, so a stack of players stays readable.
//   - A right merge flashes: rings, a line between the two, and "Merged: 1 + 3". A wrong one says "Merged to 5" on them.
//   - A box in the top left: the time left, how many merged to the total, how many went wrong and who still holds it.
//
// The total, the counts and the names come from the scene; nothing here knows a mechanic.

import type { Palette } from "../draw";
import { LABEL_PRIORITY, type Box } from "../labels";

import { defineLayer, type LayerFrame, type LayerSource, type SceneData } from "./layer";
import { line, ring } from "./paint";
import { summaryBox } from "./soaks";

type Wave = SceneData["merges"][number];
type Hold = Wave["holds"][number];
type Meeting = Wave["merges"][number];

/** How long a right and a wrong meeting are marked. */
const RIGHT_MS = 1800;
const WRONG_MS = 3000;
/** The box stays this long after the last debuff is gone. */
const TAIL_MS = 3000;
/** A badge's radius: a worked-out count's and a logged one's. */
const BADGE_R = 9;
const LOGGED_R = 10.5;
/** Beyond this, the two of a meeting are named each on their own. */
const TOGETHER_PX = 60;
/** A jump of the playhead larger than this, or back, forgets where the badges were. */
const SEEK_MS = 1000;

/** Where a badge can sit from its player's middle, nearest first; the first is its own place. */
const SLOTS: ReadonlyArray<readonly [number, number]> = [
  [11, -11], [-11, -11], [11, 11], [-11, 11], [17, 0], [-17, 0], [0, -18], [0, 18],
  [23, -18], [-23, -18], [23, 18], [-23, 18], [29, 0], [-29, 0], [0, -31], [0, 31],
  [35, -25], [-35, -25], [35, 25], [-35, 25], [45, 0], [-45, 0], [0, -45], [0, 45], [18, -41], [-18, -41], [18, 41], [-18, 41],
]; // prettier-ignore
/** Slots from this one on are away from their player, so a line leads back. */
const FAR = 8;

interface Merges {
  waves: Array<{ name: string; total: number; start: number; limit: number; last: number; holds: Hold[]; meetings: Meeting[] }>;
  /** Every wave's holds together. */
  holds: Hold[];
  /** Every player's actor ID, for a badge to keep off their dot. */
  players: number[];
  names: LayerSource["names"];
  /** Each badge's slot, by player, kept from frame to frame while it is free. */
  slots: Map<number, number>;
  last: number;
}

function prepare({ scene, names, units }: LayerSource): Merges | null {
  const waves = (scene.merges ?? []).map((w) => ({
    name: w.name,
    total: w.total,
    start: w.start_ms,
    limit: w.limit_ms,
    last: Math.max(w.start_ms, ...w.holds.map((h) => h.end_ms)),
    holds: w.holds,
    meetings: w.merges,
  }));
  if (!waves.length) return null;
  return {
    waves,
    holds: waves.flatMap((w) => w.holds),
    players: [...units.values()].filter((u) => u.kind === "player").map((u) => u.actorId),
    names,
    slots: new Map(),
    last: -Infinity,
  };
}

// ---------------------------------------------------------------------------
// Badges
// ---------------------------------------------------------------------------

/** What a player's badge says at `ms`: the latest total the log gave them, else the count they started with. */
export function badgeOf(hold: Hold, ms: number): { number: number | null; logged: boolean; sure: boolean } {
  const total = hold.totals.filter((t) => t.t_ms <= ms).at(-1)?.total;
  if (total !== undefined) return { number: total, logged: true, sure: true };
  // A count the debuff can only start with is no working out; every other one is.
  return { number: hold.count, logged: false, sure: hold.known === "only" };
}

/** A count's colour, so partners are found at a glance; the number says it, so the colour only helps. */
function countColour(p: Palette, count: number | null): string {
  return count === null ? p.mut : [p.info, p.warn, p.cc][(count - 1) % 3]!;
}

function drawBadge(f: LayerFrame, x: number, y: number, badge: ReturnType<typeof badgeOf>) {
  const { ctx, palette: p } = f;
  const r = badge.logged ? LOGGED_R : BADGE_R;
  const colour = badge.logged ? p.bad : countColour(p, badge.number);
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = badge.logged ? p.bad : p.bg;
  ctx.fill();
  ctx.setLineDash(badge.logged || badge.sure ? [] : [3.5, 2.5]);
  ctx.strokeStyle = badge.logged ? p.bg : colour;
  ctx.lineWidth = badge.logged ? 1.5 : 2;
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = `600 ${badge.logged ? 14 : 13}px 'IBM Plex Sans', sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = badge.logged ? p.bg : colour;
  ctx.fillText(badge.number === null ? "?" : String(badge.number), x, y + 0.5);
}

const apart = (ax: number, ay: number, bx: number, by: number) => Math.hypot(ax - bx, ay - by);

/** How badly a badge of `r` at (`x`, `y`) would hide another badge or another player's dot. */
function crowding(x: number, y: number, r: number, player: number, taken: ReadonlyArray<readonly [number, number, number]>, dots: ReadonlyArray<readonly [number, number, number]>, f: LayerFrame): number {
  let cost = 0;
  for (const [tx, ty, tr] of taken) if (apart(x, y, tx, ty) < r + tr - 1) cost += 100;
  for (const [id, dx, dy] of dots) if (id !== player && apart(x, y, dx, dy) < r + 4) cost += 10;
  if (x - r < 0 || y - r < 0 || x + r > f.width || y + r > f.height) cost += 50;
  return cost;
}

function badges(data: Merges, f: LayerFrame) {
  if (f.ms < data.last || f.ms - data.last > SEEK_MS) data.slots.clear();
  data.last = f.ms;
  const holding = data.holds.filter((h) => h.start_ms <= f.ms && f.ms < h.end_ms);
  if (!holding.length) return;
  const dots: Array<readonly [number, number, number]> = [];
  for (const id of data.players) {
    const u = f.unitAt(id);
    if (u) dots.push([id, u.x, u.y]);
  }
  // Logged totals choose first: they matter most.
  const shown = holding
    .flatMap((hold) => {
      const at = f.unitAt(hold.player_id);
      return at ? [{ hold, at, badge: badgeOf(hold, f.ms) }] : [];
    })
    .sort((a, b) => Number(b.badge.logged) - Number(a.badge.logged) || a.hold.player_id - b.hold.player_id);
  const taken: Array<readonly [number, number, number]> = [];
  const placed = shown.map(({ hold, at, badge }) => {
    const r = badge.logged ? LOGGED_R : BADGE_R;
    const cost = (i: number) => crowding(at.x + SLOTS[i]![0], at.y + SLOTS[i]![1], r, hold.player_id, taken, dots, f) + i / 10;
    let best = 0;
    let least = cost(0);
    for (let i = 1; i < SLOTS.length && least >= 1; i++) {
      const c = cost(i);
      if (c < least) [best, least] = [i, c];
    }
    // Stay where it was while that hides no more than the best does.
    const before = data.slots.get(hold.player_id);
    if (before !== undefined && before !== best && Math.floor(cost(before)) <= Math.floor(least)) best = before;
    data.slots.set(hold.player_id, best);
    const x = at.x + SLOTS[best]![0];
    const y = at.y + SLOTS[best]![1];
    taken.push([x, y, r]);
    return { hold, at, badge, x, y, r, far: best >= FAR };
  });
  const { ctx, palette: p } = f;
  for (const { hold, at, badge, x, y, far } of placed) {
    ctx.globalAlpha = f.alpha(hold.player_id);
    if (far) line(ctx, [at.x, at.y], [x, y], { colour: badge.logged ? p.bad : countColour(p, badge.number), width: 1 });
    if (badge.logged) ring(ctx, at.x, at.y, 12, { colour: p.bad, width: 2.5 });
  }
  // Every badge over every line and ring.
  for (const { hold, badge, x, y, r } of placed) {
    ctx.globalAlpha = f.alpha(hold.player_id);
    drawBadge(f, x, y, badge);
    f.solid({ x: x - r, y: y - r, w: 2 * r, h: 2 * r } satisfies Box);
  }
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------------------
// Meetings
// ---------------------------------------------------------------------------

/** "Merged: 1 + 3" when both counts were known, "Merged to 4" otherwise; a wrong one always by what it made. */
function meetingWords(m: Meeting): string {
  if (m.right && m.counts.length === 2 && m.counts.every((c) => c !== null)) return `Merged: ${m.counts.join(" + ")}`;
  return `Merged to ${m.total}`;
}

function meeting(f: LayerFrame, m: Meeting) {
  const lasts = m.right ? RIGHT_MS : WRONG_MS;
  const age = (f.ms - m.t_ms) / lasts;
  if (age < 0 || age >= 1) return;
  const { ctx, palette: p } = f;
  const fade = 1 - age * age;
  const colour = m.right ? p.ok : p.bad;
  const at = m.players.flatMap((id) => {
    const u = f.unitAt(id);
    return u ? [{ id, u }] : [];
  });
  if (!at.length) return;
  const alpha = fade * Math.max(...at.map((a) => f.alpha(a.id)));
  // A line only between two the log pairs: with more, nothing says who met whom.
  if (m.players.length === 2 && at.length === 2) line(ctx, [at[0]!.u.x, at[0]!.u.y], [at[1]!.u.x, at[1]!.u.y], { colour, width: 4, alpha });
  for (const a of at) {
    const r = f.reducedMotion ? 18 : 13 + (((f.ms - m.t_ms) % 900) / 900) * 16;
    ring(ctx, a.u.x, a.u.y, r, { colour, width: 3.5, alpha: fade * f.alpha(a.id) });
    if (!f.reducedMotion) ring(ctx, a.u.x, a.u.y, 13, { colour, width: 2, alpha: fade * f.alpha(a.id) });
  }
  const spread = Math.max(0, ...at.map((a) => apart(a.u.x, a.u.y, at[0]!.u.x, at[0]!.u.y)));
  const points =
    spread > TOGETHER_PX
      ? at.map((a) => ({ key: `merge:${m.event_ref}:${a.id}`, x: a.u.x, y: a.u.y, gap: f.radius(a.id) }))
      : [
          {
            key: `merge:${m.event_ref}`,
            x: at.reduce((s, a) => s + a.u.x, 0) / at.length,
            y: at.reduce((s, a) => s + a.u.y, 0) / at.length,
            gap: Math.max(...at.map((a) => f.radius(a.id))) + 8,
          },
        ];
  for (const point of points) {
    f.label({
      ...point,
      what: meetingWords(m),
      tone: m.right ? "ok" : "bad",
      priority: m.right ? LABEL_PRIORITY.note : LABEL_PRIORITY.now,
      alpha: Math.min(1, (1 - age) * 3),
    });
  }
}

function meetings(data: Merges, f: LayerFrame) {
  for (const w of data.waves) {
    if (f.ms < w.start || f.ms > w.last + WRONG_MS) continue;
    for (const m of w.meetings) meeting(f, m);
  }
}

// ---------------------------------------------------------------------------
// The box
// ---------------------------------------------------------------------------

function counts(data: Merges, f: LayerFrame) {
  for (const w of data.waves) {
    if (f.ms < w.start || f.ms > w.last + TAIL_MS) continue;
    const past = w.meetings.filter((m) => m.t_ms <= f.ms);
    const right = past.filter((m) => m.right).length;
    const bad = past.length - right;
    const held = w.holds.filter((h) => h.start_ms <= f.ms && f.ms < h.end_ms).length;
    const left = w.start + w.limit - f.ms;
    summaryBox(f, held && left > 0 ? `${w.name}: ${(left / 1000).toFixed(1)} s left` : w.name, [
      [`${right} merged to ${w.total}`, "ok"],
      [`${bad} wrong`, bad ? "bad" : "mut"],
      [`${held} still held`, held ? "warn" : "ok"],
    ]);
  }
}

export const merges = defineLayer({
  id: "merges",
  sections: ["merges"],
  prepare,
  draw: {
    over: (data, f) => {
      meetings(data, f);
      badges(data, f);
    },
    hud: counts,
  },
});
