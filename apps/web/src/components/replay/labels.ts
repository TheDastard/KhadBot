// apps/web/src/components/replay/labels.ts
//
// Where the layers' words go on the floor. Layers ask for a label at a point (layers/layer.ts); each frame `LabelPlacer`
// decides which are drawn and where:
//
//   - the same words close together become one label with a count ("4× Launch"), countdowns showing the lowest;
//   - the highest priority chooses first, then by key. A label takes its own place, else the nearest free one above,
//     below or beside, always whole on the floor and clear of what must stay visible: the followed player, badges,
//     bars, boxes and the names already there;
//   - one with no free place isn't drawn, unless it is a warning to act on (`LABEL_PRIORITY.act`), which looks further
//     and, last, covers a name or a badge, but never the followed player or another label;
//   - a label keeps its place while it is free, goes home once that has been free for a while, and slides there. After
//     a seek everything is placed afresh, so a moment looks the same however it was reached.
//
// Pure apart from what it remembers between frames; the text's width comes from the caller.

import { say, seconds, times } from "./wording";

export type Tone = "ink" | "mut" | "acc" | "bad" | "warn" | "info" | "ok" | "cc";

/** Which label gives way when there is no room. */
export const LABEL_PRIORITY = {
  /** A warning a raider acts on: stacks about to kill, a countdown to an explosion or a drop. Always drawn. */
  act: 3,
  /** What is happening to someone now: controlled, dispelled, marked. */
  now: 2,
  /** What just happened. */
  note: 1,
} as const;

export type LabelPriority = (typeof LABEL_PRIORITY)[keyof typeof LABEL_PRIORITY];

export interface LabelRequest {
  /** The same from frame to frame for the same thing: an evidence ref and a unit, say. Unique across layers. */
  key: string;
  what: string;
  /** Written after a colon: words, or a countdown's time left. */
  detail?: string | { leftMs: number } | null;
  /** The point it belongs to, in css pixels, and how far from it the text starts (the marker's radius). */
  x: number;
  y: number;
  gap: number;
  side?: "above" | "below";
  tone: Tone;
  priority: LabelPriority;
  alpha?: number;
}

/** A box in css pixels, from its top left corner. */
export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PlacedLabel {
  key: string;
  text: string;
  tone: Tone;
  alpha: number;
  box: Box;
}

export interface PlaceOptions {
  /** The playhead. */
  ms: number;
  /** A clock that runs while the page does, for the slide: `performance.now()`. */
  now: number;
  width: number;
  height: number;
  /** A text's width in css pixels, digits all as wide as each other. */
  measure: (text: string) => number;
  /** Boxes labels stay clear of. */
  solids: readonly Box[];
  /** Boxes no label may cover, whatever its priority: the followed player. */
  never: readonly Box[];
  reducedMotion: boolean;
}

export const LABEL_H = 15;
/** Around the text, inside its box. */
export const LABEL_PAD = 3;
const EDGE = 2;
const STEP = LABEL_H + 1;
/** Equal labels this close become one; they part again only beyond `SPLIT_PX`, so they don't flicker between. */
const MERGE_PX = 46;
const SPLIT_PX = 60;
const SAME_COUNTDOWN_MS = 300;
/** A larger jump of the playhead between two frames is a seek. */
const SEEK_MS = 1000;
const HOME_AFTER_MS = 400;
const SLIDE_MS = 120;

export function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

// ---------------------------------------------------------------------------
// Merging
// ---------------------------------------------------------------------------

interface Cluster {
  seed: LabelRequest;
  members: LabelRequest[];
}

const byRank = (a: LabelRequest, b: LabelRequest) => b.priority - a.priority || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0);

function sameWords(a: LabelRequest, b: LabelRequest): boolean {
  if (a.what !== b.what || a.tone !== b.tone || a.priority !== b.priority) return false;
  const [x, y] = [a.detail ?? "", b.detail ?? ""];
  if (typeof x === "string" || typeof y === "string") return x === y;
  return Math.abs(x.leftMs - y.leftMs) <= SAME_COUNTDOWN_MS;
}

/** Requests grouped into the labels to draw, best first. `together` holds who was in whose group last frame. */
export function mergeLabels(requests: readonly LabelRequest[], together: ReadonlyMap<string, string>): Cluster[] {
  const clusters: Cluster[] = [];
  for (const r of [...requests].sort(byRank)) {
    const home = clusters.find((c) => {
      const reach = together.get(r.key) === c.seed.key ? SPLIT_PX : MERGE_PX;
      return sameWords(c.seed, r) && Math.hypot(c.seed.x - r.x, c.seed.y - r.y) <= reach;
    });
    if (home) home.members.push(r);
    else clusters.push({ seed: r, members: [r] });
  }
  return clusters;
}

function textOf({ seed, members }: Cluster): string {
  const { detail } = seed;
  const words = detail && typeof detail === "object" ? seconds(Math.min(...members.map((m) => (m.detail as { leftMs: number }).leftMs))) : detail;
  return say(times(members.length, seed.what), words);
}

// ---------------------------------------------------------------------------
// Placing
// ---------------------------------------------------------------------------

/** Offsets of a label's middle from its point, its own place first, then outward. */
function offsets(gap: number, w: number, above: boolean): Array<readonly [number, number]> {
  const up = above ? -1 : 1;
  const v = gap + LABEL_H / 2;
  const s = gap + w / 2;
  const out: Array<readonly [number, number]> = [[0, up * v], [0, -up * v], [0, up * (v + STEP)], [s, 0], [-s, 0], [0, -up * (v + STEP)]];
  for (const n of [1, 2]) for (const dy of [up * n * STEP, -up * n * STEP]) out.push([s, dy], [-s, dy]);
  for (const n of [2, 3, 4]) out.push([0, up * (v + n * STEP)], [0, -up * (v + n * STEP)]);
  return out;
}

interface Memory {
  /** From the point to the label's middle, where it belongs now. */
  dx: number;
  dy: number;
  homeFreeSince: number | null;
  /** Where it was drawn when it last moved, for the slide. */
  fromX: number;
  fromY: number;
  movedAt: number;
}

export class LabelPlacer {
  private memory = new Map<string, Memory>();
  private together = new Map<string, string>();
  private lastMs: number | null = null;

  /** This frame's labels, best first. `dropped` counts the ones there was no room for. */
  place(requests: readonly LabelRequest[], o: PlaceOptions): { labels: PlacedLabel[]; dropped: number } {
    const { lastMs } = this;
    if (lastMs === null || o.ms < lastMs || o.ms - lastMs > SEEK_MS) {
      this.memory.clear();
      this.together.clear();
    }
    const still = o.ms === lastMs;
    this.lastMs = o.ms;

    const clusters = mergeLabels(requests, this.together);
    this.together = new Map(clusters.flatMap((c) => c.members.map((m) => [m.key, c.seed.key] as const)));
    const memory = new Map<string, Memory>();
    const taken: Box[] = [];
    const labels: PlacedLabel[] = [];
    let dropped = 0;

    for (const c of clusters) {
      const { seed, members } = c;
      const { text, w } = fit(textOf(c), o);
      const x = members.reduce((sum, m) => sum + m.x, 0) / members.length;
      const y = members.reduce((sum, m) => sum + m.y, 0) / members.length;
      const gap = Math.max(...members.map((m) => m.gap));
      // Pushed in from the sides; never past the top or bottom, where it would cover its own point.
      const boxAt = (dx: number, dy: number): Box => ({
        x: Math.min(o.width - EDGE - w, Math.max(EDGE, x + dx - w / 2)),
        y: y + dy - LABEL_H / 2,
        w,
        h: LABEL_H,
      });
      const inside = (b: Box) => b.y >= EDGE && b.y + b.h <= o.height - EDGE;
      const clear = (b: Box) => !taken.some((t) => overlaps(b, t)) && !o.never.some((t) => overlaps(b, t));
      // A label pushed in from the side may end up on its own point; it only ever slides across it.
      const over = (b: Box) => x > b.x && x < b.x + b.w && y > b.y && y < b.y + b.h;
      const open = (b: Box) => inside(b) && clear(b) && !o.solids.some((t) => overlaps(b, t));
      const free = (b: Box) => open(b) && !over(b);

      const slots = offsets(gap, w, seed.side !== "below");
      const home = slots[0]!;
      const before = this.memory.get(seed.key);
      let at: readonly [number, number] | null = null;
      let homeFreeSince: number | null = null;
      if (before && free(boxAt(before.dx, before.dy))) {
        at = [before.dx, before.dy];
        if ((at[0] !== home[0] || at[1] !== home[1]) && free(boxAt(...home))) {
          homeFreeSince = before.homeFreeSince ?? o.now;
          if (!still && o.now - homeFreeSince >= HOME_AFTER_MS) {
            at = home;
            homeFreeSince = null;
          }
        }
      }
      at ??= slots.find((s) => free(boxAt(...s))) ?? null;
      if (!at && seed.priority === LABEL_PRIORITY.act) {
        at = around(o, (dx, dy) => free(boxAt(dx, dy))) ?? around(o, (dx, dy) => inside(boxAt(dx, dy)) && clear(boxAt(dx, dy)));
      }
      if (!at) {
        dropped += 1;
        continue;
      }

      const [dx, dy] = at;
      const box = boxAt(dx, dy);
      const now: Memory = { dx, dy, homeFreeSince, fromX: box.x - x, fromY: box.y - y, movedAt: -Infinity };
      let drawn = box;
      if (before && !still && !o.reducedMotion) {
        const moved = before.dx !== dx || before.dy !== dy;
        const last = moved ? slide(before, this.boxOffset(before, x, y, boxAt), o.now) : { x: before.fromX, y: before.fromY };
        now.movedAt = moved ? o.now : before.movedAt;
        now.fromX = last.x;
        now.fromY = last.y;
        const t = (o.now - now.movedAt) / SLIDE_MS;
        if (t < 1) {
          const between = { ...box, x: x + now.fromX + (box.x - x - now.fromX) * t, y: y + now.fromY + (box.y - y - now.fromY) * t };
          if (open(between)) drawn = between;
          else now.movedAt = -Infinity; // something is in the way: be there at once
        }
      }
      memory.set(seed.key, now);
      taken.push(box);
      if (drawn !== box) taken.push(drawn);
      labels.push({ key: seed.key, text, tone: seed.tone, alpha: Math.max(...members.map((m) => m.alpha ?? 1)), box: drawn });
    }
    this.memory = memory;
    return { labels, dropped };
  }

  private boxOffset(m: Memory, x: number, y: number, boxAt: (dx: number, dy: number) => Box) {
    const b = boxAt(m.dx, m.dy);
    return { x: b.x - x, y: b.y - y };
  }
}

/** Where a label sliding to `to` is at `now`, from its point. */
function slide(m: Memory, to: { x: number; y: number }, now: number) {
  const t = Math.min(1, (now - m.movedAt) / SLIDE_MS);
  return { x: m.fromX + (to.x - m.fromX) * t, y: m.fromY + (to.y - m.fromY) * t };
}

/** The nearest offset that is `ok`, in growing squares around the point, over the whole floor. */
function around(o: PlaceOptions, ok: (dx: number, dy: number) => boolean): readonly [number, number] | null {
  const far = Math.ceil(Math.max(o.width, o.height) / STEP);
  for (let n = 1; n <= far; n++) {
    for (let i = -n; i <= n; i++) {
      for (const [dx, dy] of [[i, -n], [i, n], [-n, i], [n, i]] as const) if (ok(dx * STEP, dy * STEP)) return [dx * STEP, dy * STEP];
    }
  }
  return null;
}

/** The text and its box's width, shortened when it is wider than the floor (the pop-up replay's is small). */
function fit(text: string, o: PlaceOptions): { text: string; w: number } {
  const room = o.width - 2 * EDGE;
  let w = o.measure(text) + 2 * LABEL_PAD;
  while (w > room && text.length > 2) {
    text = `${text.slice(0, -2).trimEnd()}…`;
    w = o.measure(text) + 2 * LABEL_PAD;
  }
  return { text, w };
}
