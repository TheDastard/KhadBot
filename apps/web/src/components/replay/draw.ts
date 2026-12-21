// apps/web/src/components/replay/draw.ts
//
// Drawing one frame of the replay on a 2D canvas, with no rendering library. `buildFrame` places every unit on the
// drawn floor at the playhead (tracks.ts); `drawFrame` paints the floor (from a cache: `FloorCache` redraws the grid or
// art only when the view, size, floor or theme changes, never per frame), then the cast rings, the followed player's
// trail, the hit and death marks, the NPCs and the players (role shapes, labels, the linked ring); `hitTest` finds what is under the pointer from the frame
// just drawn. Colours are the dashboard's tokens read from CSS (`readPalette`), so both themes work and no colour is
// written here.

import { formatNumber } from "@/lib/format";

import { artRect, gridStepYd, scaleBarYd, type Bounds, type FloorSource, type View } from "./floor";
import { lensAlpha } from "./lenses";
import { castRadius, type ActiveMark } from "./marks";
import type { Layers } from "./settings";
import { healthAt, npcAt, npcOpacity, playerAt, roleShape, trailAt, type RoleShape, type Unit, type UnitAt } from "./tracks";

export interface Palette {
  bg: string;
  s1: string;
  s2: string;
  s3: string;
  ink: string;
  mut: string;
  line: string;
  acc: string;
  bad: string;
  warn: string;
  info: string;
  /** By lowercase class name (`deathknight`). */
  cls: Record<string, string>;
}

const CLASSES = [
  "deathknight", "demonhunter", "druid", "evoker", "hunter", "mage", "monk", "paladin", "priest", "rogue", "shaman",
  "warlock", "warrior",
]; // fmt: skip

/** The tokens the canvas draws with, from the element's computed style (so the theme on <html> applies). */
export function readPalette(el: Element): Palette {
  const css = getComputedStyle(el);
  const v = (name: string) => css.getPropertyValue(`--${name}`).trim();
  return {
    bg: v("bg"),
    s1: v("s1"),
    s2: v("s2"),
    s3: v("s3"),
    ink: v("ink"),
    mut: v("mut"),
    line: v("line"),
    acc: v("acc"),
    bad: v("bad"),
    warn: v("warn"),
    info: v("info"),
    cls: Object.fromEntries(CLASSES.map((c) => [c, v(`cls-${c}`)])),
  };
}

// ---------------------------------------------------------------------------
// The frame
// ---------------------------------------------------------------------------

export interface Placed {
  unit: Unit;
  at: UnitAt;
  sx: number;
  sy: number;
  /** Players: health percent at the playhead, null without a series. */
  health: number | null;
}

export interface Frame {
  ms: number;
  players: Placed[];
  npcs: Placed[];
}

/** Every unit with a sample at or before `ms` on `floor`, placed in `view`. */
export function buildFrame(units: readonly Unit[], ms: number, floor: number, view: View, withNpcs: boolean): Frame {
  const players: Placed[] = [];
  const npcs: Placed[] = [];
  for (const unit of units) {
    if (unit.kind === "npc" && !withNpcs) continue;
    const at = unit.kind === "player" ? playerAt(unit, ms) : npcAt(unit.track, ms);
    if (!at || at.uimapId !== floor) continue;
    const [sx, sy] = view.toScreen(at.x, at.y);
    const placed = { unit, at, sx, sy, health: unit.kind === "player" ? healthAt(unit, ms) : null };
    (unit.kind === "player" ? players : npcs).push(placed);
  }
  return { ms, players, npcs };
}

// ---------------------------------------------------------------------------
// The floor, cached
// ---------------------------------------------------------------------------

/** The floor drawn once per view, size, floor and theme to an offscreen canvas, then copied each frame. */
export class FloorCache {
  private canvas: HTMLCanvasElement | null = null;
  private key = "";

  draw(
    ctx: CanvasRenderingContext2D,
    key: string,
    view: View,
    dpr: number,
    bounds: Bounds,
    source: FloorSource,
    image: HTMLImageElement | null,
    palette: Palette,
  ) {
    if (!this.canvas || key !== this.key) {
      this.canvas ??= document.createElement("canvas");
      this.canvas.width = Math.max(1, Math.round(view.width * dpr));
      this.canvas.height = Math.max(1, Math.round(view.height * dpr));
      const off = this.canvas.getContext("2d");
      if (off) {
        off.setTransform(dpr, 0, 0, dpr, 0, 0);
        paintFloor(off, view, bounds, source, image, palette);
      }
      this.key = key;
    }
    ctx.drawImage(this.canvas, 0, 0, view.width, view.height);
  }
}

function paintFloor(
  ctx: CanvasRenderingContext2D,
  view: View,
  bounds: Bounds,
  source: FloorSource,
  image: HTMLImageElement | null,
  p: Palette,
) {
  ctx.fillStyle = p.bg;
  ctx.fillRect(0, 0, view.width, view.height);
  if (image && (source.kind === "minimap" || source.kind === "world-map")) {
    // Toned down over the background, so the dots and marks stay the brightest things on the floor.
    const r = artRect(source.art.bounds, view);
    ctx.globalAlpha = 0.7;
    ctx.drawImage(image, r.x, r.y, r.w, r.h);
    ctx.globalAlpha = 1;
  } else {
    // The pull's own box, then a grid of round yards across the canvas.
    const [x0, y0] = view.toScreen(bounds.maxX, bounds.maxY);
    const [x1, y1] = view.toScreen(bounds.minX, bounds.minY);
    ctx.fillStyle = p.s1;
    ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    const step = gridStepYd(view.pxPerYd);
    const [wx0, wy0] = view.toWorld(0, 0);
    const [wx1, wy1] = view.toWorld(view.width, view.height);
    ctx.strokeStyle = p.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let y = Math.ceil(wy1 / step) * step; y <= wy0; y += step) {
      const sx = Math.round(view.toScreen(0, y)[0]) + 0.5;
      ctx.moveTo(sx, 0);
      ctx.lineTo(sx, view.height);
    }
    for (let x = Math.ceil(wx1 / step) * step; x <= wx0; x += step) {
      const sy = Math.round(view.toScreen(x, 0)[1]) + 0.5;
      ctx.moveTo(0, sy);
      ctx.lineTo(view.width, sy);
    }
    ctx.stroke();
  }
  // The yard scale, bottom right.
  const yd = scaleBarYd(view.pxPerYd);
  const len = yd * view.pxPerYd;
  const right = view.width - 16;
  const base = view.height - 16;
  ctx.strokeStyle = p.mut;
  ctx.fillStyle = p.mut;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(right - len, base);
  ctx.lineTo(right, base);
  ctx.moveTo(right - len, base - 4);
  ctx.lineTo(right - len, base + 4);
  ctx.moveTo(right, base - 4);
  ctx.lineTo(right, base + 4);
  ctx.stroke();
  ctx.font = "10px 'IBM Plex Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  ctx.fillText(`${formatNumber(yd)} yd`, right - len / 2, base - 6);
}

// ---------------------------------------------------------------------------
// Everything on the floor
// ---------------------------------------------------------------------------

export const DOT_R = 6.5;
export const RING_R = 10.5;
const FOLLOW_R = 15;
const LINKED_R = 18;
const HIT_R = 13;
const NPC_R = 11;
const CAST_R = 22;
/** At or above this zoom, every player without a name label gets their name's first two letters under the marker. */
export const INITIALS_ZOOM = 2;

export interface SceneOptions {
  view: View;
  floor: number;
  frame: Frame;
  marks: readonly ActiveMark[];
  layers: Layers;
  followKey: string | null;
  reducedMotion: boolean;
  palette: Palette;
  /** The NPC under the pointer, whose sample age is written beside it. */
  hoverKey: string | null;
  /** The players the lens keeps bright (lenses.ts); the rest are dimmed. Null or absent: nobody dimmed. */
  keeps?: ReadonlySet<string> | null;
  /** The floor's zoom (1 to 4); initials show at `INITIALS_ZOOM` and above. Absent: 1. */
  zoom?: number;
  /** The player pointed at on the floor or on their raid frame, ringed and named. */
  linkedKey?: string | null;
}

function classColour(p: Palette, className: string | null): string {
  return (className && p.cls[className.toLowerCase()]) || p.ink;
}

function label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, colour: string, p: Palette) {
  ctx.font = "11px 'IBM Plex Sans', sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 3;
  ctx.strokeStyle = p.bg;
  ctx.strokeText(text, x, y);
  ctx.fillStyle = colour;
  ctx.fillText(text, x, y);
}

/** A name's first two letters (by code point, so an accented letter stays whole). */
export function initials(name: string): string {
  return Array.from(name.trim()).slice(0, 2).join("");
}

/** What is written under a player: their full name, their initials when zoomed in, or nothing. */
export interface PlayerLabel {
  text: string;
  tone: "ink" | "mut" | "class";
}

/**
 * The label under a player's marker. The full name for the names layer, the followed player, the dead, a player the
 * lens keeps and the player pointed at (linked hover); otherwise, at `INITIALS_ZOOM` or closer, the first two letters
 * in class colour; otherwise none.
 */
export function playerLabel(
  pl: Pick<Placed, "unit" | "at">,
  o: Pick<SceneOptions, "layers" | "followKey" | "keeps" | "zoom" | "linkedKey">,
): PlayerLabel | null {
  const { unit, at } = pl;
  if (at.dead) return { text: `${unit.name} · dead`, tone: "mut" };
  const full = o.layers.names || unit.key === o.followKey || unit.key === o.linkedKey || (o.keeps?.has(unit.key) ?? false);
  if (full) return { text: unit.name, tone: "ink" };
  if ((o.zoom ?? 1) >= INITIALS_ZOOM) return { text: initials(unit.name), tone: "class" };
  return null;
}

/** Trace a role's marker around (`x`, `y`): the game's shield for a tank, its cross for a healer, a dot otherwise. */
function rolePath(ctx: CanvasRenderingContext2D, shape: RoleShape, x: number, y: number) {
  ctx.beginPath();
  if (shape === "shield") {
    // A heater shield, 14 px wide and 16 tall: flat top, straight sides, curving to a point.
    ctx.moveTo(x - 7, y - 8);
    ctx.lineTo(x + 7, y - 8);
    ctx.lineTo(x + 7, y - 1);
    ctx.quadraticCurveTo(x + 7, y + 5, x, y + 8);
    ctx.quadraticCurveTo(x - 7, y + 5, x - 7, y - 1);
    ctx.closePath();
  } else if (shape === "cross") {
    // A plus, 16 px across, arms 5.5 px thick.
    const a = 8;
    const w = 2.75;
    ctx.moveTo(x - w, y - a);
    ctx.lineTo(x + w, y - a);
    ctx.lineTo(x + w, y - w);
    ctx.lineTo(x + a, y - w);
    ctx.lineTo(x + a, y + w);
    ctx.lineTo(x + w, y + w);
    ctx.lineTo(x + w, y + a);
    ctx.lineTo(x - w, y + a);
    ctx.lineTo(x - w, y + w);
    ctx.lineTo(x - a, y + w);
    ctx.lineTo(x - a, y - w);
    ctx.lineTo(x - w, y - w);
    ctx.closePath();
  } else {
    ctx.arc(x, y, DOT_R, 0, Math.PI * 2);
  }
}

function crossOut(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, colour: string) {
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2.5;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(x - r, y - r);
  ctx.lineTo(x + r, y + r);
  ctx.moveTo(x + r, y - r);
  ctx.lineTo(x - r, y + r);
  ctx.stroke();
}

export function drawScene(ctx: CanvasRenderingContext2D, o: SceneOptions) {
  const { view, frame, marks, layers, palette: p, reducedMotion } = o;
  const onFloor = (m: ActiveMark) => m.mark.place && m.mark.place.uimap_id === o.floor;

  // Enemy casts: a dashed ring at the caster, labelled.
  if (layers.casts) {
    for (const a of marks) {
      if (a.mark.kind !== "cast" || !onFloor(a)) continue;
      const [x, y] = view.toScreen(a.mark.place!.x, a.mark.place!.y);
      ctx.globalAlpha = a.opacity;
      ctx.strokeStyle = p.warn;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.arc(x, y, castRadius(a.ageMs, CAST_R, reducedMotion), 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      label(ctx, `${a.mark.label} cast`, x, y - castRadius(a.ageMs, CAST_R, reducedMotion) - 9, p.warn, p);
    }
    ctx.globalAlpha = 1;
  }

  // The followed player's last 5 s.
  const followed = o.followKey ? frame.players.find((pl) => pl.unit.key === o.followKey) : undefined;
  if (followed && layers.trails && !reducedMotion && !followed.at.dead) {
    ctx.strokeStyle = classColour(p, followed.unit.className);
    ctx.globalAlpha = 0.45;
    ctx.lineWidth = 2;
    ctx.lineCap = "round";
    for (const run of trailAt(followed.unit.track, frame.ms, o.floor, followed.at)) {
      ctx.beginPath();
      run.forEach(([x, y], i) => {
        const [sx, sy] = view.toScreen(x, y);
        if (i === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      });
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // Hit marks (red when a failure and the judged layer is on) and deaths, at their own places.
  for (const a of marks) {
    const { mark } = a;
    if (!onFloor(a)) continue;
    const [x, y] = view.toScreen(mark.place!.x, mark.place!.y);
    ctx.globalAlpha = a.opacity;
    if ((mark.kind === "hit" || mark.kind === "failure") && layers.hits) {
      const failed = mark.kind === "failure" && layers.judged;
      ctx.strokeStyle = failed ? p.bad : p.mut;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, HIT_R, 0, Math.PI * 2);
      ctx.stroke();
      if (failed && mark.distanceYd !== null && mark.distanceYd !== undefined) {
        label(ctx, `${mark.distanceYd.toFixed(1)} yd`, x, y - HIT_R - 8, p.bad, p);
      }
    } else if (mark.kind === "death") {
      ctx.strokeStyle = p.ink;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(x, y, HIT_R + 2, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;

  drawNpcs(ctx, o);
  drawPlayers(ctx, o);
}

/**
 * Boss and adds, at their latest sample, fading as it ages. Each name is written once, on its freshest unit (adds come
 * in packs of one name), and on the unit under the pointer.
 */
function drawNpcs(ctx: CanvasRenderingContext2D, o: SceneOptions) {
  const { frame, palette: p, reducedMotion } = o;
  const named = new Map<string, Placed>();
  for (const n of frame.npcs) {
    const seen = named.get(n.unit.name);
    if (!seen || n.at.ageMs < seen.at.ageMs) named.set(n.unit.name, n);
  }
  for (const n of frame.npcs) {
    ctx.globalAlpha = npcOpacity(n.at.ageMs, reducedMotion);
    ctx.fillStyle = p.s3;
    ctx.strokeStyle = p.bad;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(n.sx, n.sy, NPC_R, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    if (named.get(n.unit.name) === n || o.hoverKey === n.unit.key) label(ctx, n.unit.name, n.sx, n.sy - NPC_R - 9, p.ink, p);
    if (o.hoverKey === n.unit.key && n.at.ageMs > 0) {
      label(ctx, `last seen ${(n.at.ageMs / 1000).toFixed(1)} s ago`, n.sx, n.sy + NPC_R + 10, p.mut, p);
    }
  }
  ctx.globalAlpha = 1;
}

/**
 * Players (WEB-61): the role's shape (a tank's shield, a healer's cross, everyone else's dot) in class colour inside a
 * health ring; the dead a grey cross; held markers dimmed; the followed player ringed in the accent and the linked
 * one (pointed at here or on their raid frame, WEB-72) in info.
 */
function drawPlayers(ctx: CanvasRenderingContext2D, o: SceneOptions) {
  const { frame, palette: p } = o;
  for (const pl of frame.players) {
    const { sx, sy, at } = pl;
    const isFollowed = pl.unit.key === o.followKey;
    const isLinked = pl.unit.key === o.linkedKey;
    const dim = isLinked ? 1 : lensAlpha(o.keeps ?? null, pl.unit.key);
    ctx.globalAlpha = dim;
    if (at.dead) {
      crossOut(ctx, sx, sy, 6, p.mut);
    } else {
      ctx.globalAlpha = (at.held && at.ageMs > 0 ? 0.45 : 1) * dim;
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = p.line;
      ctx.beginPath();
      ctx.arc(sx, sy, RING_R, 0, Math.PI * 2);
      ctx.stroke();
      if (pl.health !== null && pl.health > 0) {
        ctx.strokeStyle = pl.health < 35 ? p.bad : p.mut;
        ctx.beginPath();
        ctx.arc(sx, sy, RING_R, -Math.PI / 2, -Math.PI / 2 + (Math.min(100, pl.health) / 100) * Math.PI * 2);
        ctx.stroke();
      }
      rolePath(ctx, roleShape(pl.unit.role), sx, sy);
      ctx.fillStyle = classColour(p, pl.unit.className);
      ctx.strokeStyle = p.bg;
      ctx.lineWidth = 1.5;
      ctx.lineJoin = "round";
      ctx.fill();
      ctx.stroke();
      ctx.globalAlpha = dim;
    }
    if (isFollowed) {
      ctx.strokeStyle = p.acc;
      ctx.lineWidth = 2;
      if (at.dead) ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.arc(sx, sy, FOLLOW_R, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (isLinked) {
      ctx.strokeStyle = p.info;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(sx, sy, isFollowed ? LINKED_R : FOLLOW_R, 0, Math.PI * 2);
      ctx.stroke();
    }
    const text = playerLabel(pl, o);
    if (text) {
      const colour = text.tone === "mut" ? p.mut : text.tone === "class" ? classColour(p, pl.unit.className) : p.ink;
      label(ctx, text.text, sx, sy + (isLinked && isFollowed ? LINKED_R : FOLLOW_R) + 9, colour, p);
    }
    ctx.globalAlpha = 1;
  }
}

// ---------------------------------------------------------------------------
// What is under the pointer
// ---------------------------------------------------------------------------

export type Hit =
  | { kind: "mark"; mark: ActiveMark["mark"] }
  | { kind: "player"; placed: Placed }
  | { kind: "npc"; placed: Placed };

/**
 * What a click at (`sx`, `sy`) lands on: a drawn hit, death or enemy cast mark first (they sit under the players they name), then
 * the nearest player dot, then an NPC; null for the floor.
 */
export function hitTest(
  o: Pick<SceneOptions, "view" | "frame" | "marks" | "layers" | "floor"> & { reducedMotion?: boolean },
  sx: number,
  sy: number,
): Hit | null {
  const near = (x: number, y: number, r: number) => (x - sx) ** 2 + (y - sy) ** 2 <= r * r;
  let best: Hit | null = null;
  let bestD = Infinity;
  for (const pl of o.frame.players) {
    const d = (pl.sx - sx) ** 2 + (pl.sy - sy) ** 2;
    if (d <= RING_R * RING_R && d < bestD) {
      best = { kind: "player", placed: pl };
      bestD = d;
    }
  }
  // A mark wins only on its ring, so the dot inside it can still be followed.
  for (let i = o.marks.length - 1; i >= 0; i--) {
    const { mark } = o.marks[i]!;
    if (!mark.place || mark.place.uimap_id !== o.floor) continue;
    if (mark.kind === "cast" && !o.layers.casts) continue;
    if ((mark.kind === "hit" || mark.kind === "failure") && !o.layers.hits) continue;
    const [x, y] = o.view.toScreen(mark.place.x, mark.place.y);
    const r =
      mark.kind === "death"
        ? HIT_R + 2
        : mark.kind === "cast"
          ? castRadius(o.marks[i]!.ageMs, CAST_R, o.reducedMotion ?? false)
          : HIT_R;
    const d = Math.sqrt((x - sx) ** 2 + (y - sy) ** 2);
    if (Math.abs(d - r) <= 4 || (!best && d <= r)) return { kind: "mark", mark };
  }
  if (best) return best;
  for (const n of o.frame.npcs) if (near(n.sx, n.sy, NPC_R + 2)) return { kind: "npc", placed: n };
  return null;
}
