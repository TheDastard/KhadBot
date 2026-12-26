// apps/web/src/components/replay/draw.ts
//
// Drawing one frame of the replay on a 2D canvas, with no rendering library. `buildFrame` places every unit on the
// drawn floor at the playhead (tracks.ts); `drawFrame` paints the floor (from a cache: `FloorCache` redraws the grid or
// art only when the view, size, floor or theme changes, never per frame), then the cast rings, the followed player's
// trail, the hit and death marks, the NPCs (portraits, add shapes and numbers, fresh, stale or dead) and the players
// (role shapes, labels, the linked ring); `hitTest` finds what is under the pointer from the frame
// just drawn. Colours are the dashboard's tokens read from CSS (`readPalette`), so both themes work and no colour is
// written here.

import { formatClock, formatNumber } from "@/lib/format";

import { artRect, gridStepYd, scaleBarYd, type Bounds, type FloorSource, type View } from "./floor";
import { lensAlpha } from "./lenses";
import { castRadius, type ActiveMark } from "./marks";
import type { NpcPortrait } from "./portraits";
import type { Layers } from "./settings";
import {
  healthAt,
  NPC_FRESH_MS,
  npcAt,
  playerAt,
  roleShape,
  trailAt,
  type AddShape,
  type NpcAt,
  type NpcMark,
  type RoleShape,
  type Unit,
  type UnitAt,
} from "./tracks";

export interface Palette {
  bg: string;
  /** The disc behind an NPC's portrait, dark in both themes. */
  portrait: string;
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
    portrait: v("portrait"),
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
  /** An NPC's is an `NpcAt` (fresh, stale or dead, and its death). */
  at: UnitAt & Partial<Pick<NpcAt, "state" | "deathMs">>;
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
    const at = unit.kind === "player" ? playerAt(unit, ms) : npcAt(unit, ms);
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

/**
 * Each floor drawn once per view, size and theme to an offscreen canvas, which the stage copies each frame. Every
 * background keeps its own (a pull has one to three), so going back and forth between two phases repaints neither.
 */
export class FloorCache {
  private readonly kept = new Map<string, { canvas: HTMLCanvasElement; key: string }>();

  /** `floor`'s painting, made again only when `key` changed. */
  painted(
    floor: string,
    key: string,
    view: View,
    dpr: number,
    bounds: Bounds,
    source: FloorSource,
    image: HTMLCanvasElement | null,
    palette: Palette,
  ): HTMLCanvasElement {
    let kept = this.kept.get(floor);
    if (!kept || key !== kept.key) {
      kept = { canvas: kept?.canvas ?? document.createElement("canvas"), key };
      kept.canvas.width = Math.max(1, Math.round(view.width * dpr));
      kept.canvas.height = Math.max(1, Math.round(view.height * dpr));
      const off = kept.canvas.getContext("2d");
      if (off) {
        off.setTransform(dpr, 0, 0, dpr, 0, 0);
        paintFloor(off, view, bounds, source, image, palette);
      }
      this.kept.set(floor, kept);
    }
    return kept.canvas;
  }
}

function paintFloor(
  ctx: CanvasRenderingContext2D,
  view: View,
  bounds: Bounds,
  source: FloorSource,
  image: HTMLCanvasElement | null,
  p: Palette,
) {
  ctx.fillStyle = p.bg;
  ctx.fillRect(0, 0, view.width, view.height);
  if (image && "url" in source) {
    const r = artRect(source.bounds, view);
    ctx.imageSmoothingQuality = "high"; // an arena background is drawn at a fraction of its size
    ctx.drawImage(image, 0, 0, 1, 1, 0, 0, view.width, view.height); // its corner's colour carries on past its edges
    ctx.drawImage(image, r.x, r.y, r.w, r.h);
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
/** An add's marker, centre to corner. */
export const ADD_R = 10;
/** The boss's disc. */
export const BOSS_R = 18;
/**
 * The disc of an add and of a boss drawn with their own portrait: the creature's real radius on the floor, but at least
 * `min` px, large enough to recognise it, and at most `max` px, which grows with the zoom as the floor does.
 */
export const ADD_PORTRAIT_R = { min: 14, max: 20 };
export const BOSS_PORTRAIT_R = { min: 22, max: 40 };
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
  /** The NPC under the pointer, whose sample age or death is written beside it. */
  hoverKey: string | null;
  /** The players the lens keeps bright (lenses.ts); the rest are dimmed. Null or absent: nobody dimmed. */
  keeps?: ReadonlySet<string> | null;
  /** The floor's zoom (1 to 4); initials show at `INITIALS_ZOOM` and above. Absent: 1. */
  zoom?: number;
  /** The player pointed at on the floor or on their raid frame, ringed and named. */
  linkedKey?: string | null;
  /** Players ringed like the followed one and named, by unit key. */
  ringed?: ReadonlySet<string> | null;
  /** How each NPC is marked (tracks.ts `npcMarks`); an NPC missing from it is drawn as a plain add. */
  npcMarks?: ReadonlyMap<string, NpcMark>;
  /** The portrait of each NPC that has one, by unit key (portraits.ts), drawn in a disc instead of its shape. */
  npcPortraits?: ReadonlyMap<string, NpcPortrait>;
  /** The boss's journal portrait, drawn inside its disc when it has none in `npcPortraits`; null or absent: the plain disc. */
  bossImage?: HTMLImageElement | null;
}

function classColour(p: Palette, className: string | null): string {
  return (className && p.cls[className.toLowerCase()]) || p.ink;
}

function label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, colour: string, p: Palette, weight = "") {
  ctx.font = `${weight ? `${weight} ` : ""}11px 'IBM Plex Sans', sans-serif`;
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
  o: Pick<SceneOptions, "layers" | "followKey" | "keeps" | "zoom" | "linkedKey" | "ringed">,
): PlayerLabel | null {
  const { unit, at } = pl;
  if (at.dead) return { text: `${unit.name} · dead`, tone: "mut" };
  const full = o.layers.names || unit.key === o.followKey || unit.key === o.linkedKey || (o.keeps?.has(unit.key) ?? false) || (o.ringed?.has(unit.key) ?? false);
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

/** Trace an add's marker around (`x`, `y`), `r` from the centre to a corner. */
function addPath(ctx: CanvasRenderingContext2D, shape: AddShape, x: number, y: number, r: number) {
  ctx.beginPath();
  const corners =
    shape === "diamond" ? 4 : shape === "triangle" ? 3 : shape === "square" ? 4 : 6;
  // Diamond and triangle stand on a corner (point up); the square sits flat; the hexagon has a flat top.
  const start = shape === "square" ? -Math.PI / 4 : shape === "hexagon" ? 0 : -Math.PI / 2;
  const radius = shape === "triangle" ? r * 1.15 : r;
  const dy = shape === "triangle" ? r * 0.2 : 0; // centre the triangle's weight on the point
  for (let i = 0; i < corners; i++) {
    const a = start + (i * 2 * Math.PI) / corners;
    const px = x + radius * Math.cos(a);
    const py = y + dy + radius * Math.sin(a);
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.closePath();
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

/** An NPC's marker radius, for drawing, labels and hit-testing. */
export function npcRadius(n: Placed, o: Pick<SceneOptions, "npcPortraits" | "view" | "zoom">): number {
  const portrait = o.npcPortraits?.get(n.unit.key);
  if (!portrait) return n.unit.boss ? BOSS_R : ADD_R;
  const { min, max } = n.unit.boss ? BOSS_PORTRAIT_R : ADD_PORTRAIT_R;
  return Math.max(min, Math.min(max * (o.zoom ?? 1), (portrait.radiusYd ?? 0) * o.view.pxPerYd));
}

/**
 * The name written over each add name's pack, by unit key: on the add drawn first (its freshest living unit), with
 * the count of living units of that name on the floor ("Spectral Coil ×3"). The boss writes its own name.
 */
export function npcNameLabels(npcs: readonly Placed[]): Map<string, string> {
  const freshest = new Map<string, Placed>();
  const alive = new Map<string, number>();
  for (const n of npcs) {
    if (n.at.dead) continue;
    alive.set(n.unit.name, (alive.get(n.unit.name) ?? 0) + 1);
    const seen = freshest.get(n.unit.name);
    if (!seen || n.at.ageMs < seen.at.ageMs) freshest.set(n.unit.name, n);
  }
  const out = new Map<string, string>();
  for (const [name, n] of freshest) {
    const count = alive.get(name) ?? 1;
    out.set(n.unit.key, n.unit.boss || count < 2 ? name : `${name} ×${count}`);
  }
  return out;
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

  // Players and NPCs in layers, so a boss stays recognisable under a melee stack and no player is hidden (WEB-74).
  drawNpcs(ctx, o, "dead");
  drawPlayers(ctx, o, "rings");
  drawNpcs(ctx, o, "living");
  drawPlayers(ctx, o, "dots");
  drawPlayers(ctx, o, "top");
}

/**
 * Boss and adds at their latest sample (WEB-70, WEB-73): each in a disc with its portrait, the boss's
 * larger, ringed in its name's accent with an add's number at its edge; without one, the boss a plain disc and an add
 * its name's shape around its number. Fresh is solid, stale dashed, dead crossed out. The boss goes over the adds.
 */
function drawNpcs(ctx: CanvasRenderingContext2D, o: SceneOptions, which: "dead" | "living") {
  const { frame, palette: p } = o;
  const ordered = frame.npcs
    .filter((n) => n.at.dead === (which === "dead"))
    .sort((a, b) => Number(a.unit.boss ?? false) - Number(b.unit.boss ?? false));
  const names = npcNameLabels(frame.npcs);
  for (const n of ordered) {
    const { sx, sy, at } = n;
    const mark = o.npcMarks?.get(n.unit.key);
    const stale = !at.dead && at.ageMs > NPC_FRESH_MS;
    const own = o.npcPortraits?.get(n.unit.key)?.image;
    const r = npcRadius(n, o);
    const accent = at.dead ? p.mut : n.unit.boss ? p.bad : mark?.accent ? p[mark.accent] : p.bad;
    ctx.setLineDash(stale ? [3, 3] : []);
    if (own || n.unit.boss) {
      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.globalAlpha = at.dead ? 0.5 : stale ? 0.6 : 1;
      ctx.fillStyle = own ? p.portrait : p.s3;
      ctx.fill();
      const img = own ?? o.bossImage;
      if (img && img.naturalWidth > 0) {
        // A square portrait fills the disc; of the 2:1 journal portrait, its middle does.
        ctx.save();
        ctx.clip();
        ctx.imageSmoothingQuality = "high"; // drawn at a fraction of its size
        const h = r * 2;
        const w = (img.naturalWidth / img.naturalHeight) * h;
        ctx.drawImage(img, sx - w / 2, sy - r, w, h);
        ctx.restore();
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
      }
      ctx.globalAlpha = 1;
      ctx.strokeStyle = accent;
      ctx.lineWidth = n.unit.boss ? 2.5 : 2;
      ctx.stroke();
    } else {
      addPath(ctx, mark?.shape ?? "diamond", sx, sy, r);
      ctx.globalAlpha = at.dead ? 0.5 : stale ? 0.6 : 1;
      ctx.fillStyle = p.s3;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.strokeStyle = accent;
      ctx.lineWidth = stale ? 1.5 : 2;
      ctx.stroke();
    }
    ctx.setLineDash([]);
    if (mark?.number != null && !at.dead) {
      const off = own ? r * 0.75 : 0; // at the portrait's lower right edge, or in the shape's middle
      ctx.font = "600 9px 'IBM Plex Mono', monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.lineWidth = 3;
      ctx.strokeStyle = p.bg;
      ctx.strokeText(String(mark.number), sx + off, sy + off + 0.5);
      ctx.fillStyle = p.ink;
      ctx.fillText(String(mark.number), sx + off, sy + off + 0.5);
    }
    if (at.dead) crossOut(ctx, sx, sy, r * 0.55, p.mut);

    const hovered = o.hoverKey === n.unit.key;
    const name = names.get(n.unit.key);
    if (hovered) {
      const numbered = mark?.number != null ? `${n.unit.name} ${mark.number}` : n.unit.name;
      label(ctx, numbered, sx, sy - r - 9, n.unit.boss ? p.ink : accent, p, n.unit.boss ? "600" : "");
    } else if (name) {
      label(ctx, name, sx, sy - r - 9, n.unit.boss ? p.ink : accent, p, n.unit.boss ? "600" : "");
    }
    if (hovered && at.dead && at.deathMs != null) {
      label(ctx, `died ${formatClock(at.deathMs)}`, sx, sy + r + 10, p.mut, p);
    } else if (hovered && stale) {
      label(ctx, `last seen ${(at.ageMs / 1000).toFixed(1)} s ago`, sx, sy + r + 10, p.mut, p);
    }
  }
  ctx.globalAlpha = 1;
}

/** A player's health around their marker: red under 35%. */
function healthRing(ctx: CanvasRenderingContext2D, { sx, sy, health }: Placed, p: Palette) {
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = p.line;
  ctx.beginPath();
  ctx.arc(sx, sy, RING_R, 0, Math.PI * 2);
  ctx.stroke();
  if (health !== null && health > 0) {
    ctx.strokeStyle = health < 35 ? p.bad : p.mut;
    ctx.beginPath();
    ctx.arc(sx, sy, RING_R, -Math.PI / 2, -Math.PI / 2 + (Math.min(100, health) / 100) * Math.PI * 2);
    ctx.stroke();
  }
}

/**
 * Players (WEB-61): the role's shape (a tank's shield, a healer's cross, everyone else's dot) in class colour inside a
 * health ring; the dead a grey cross; held markers dimmed; the followed player (and `ringed` ones) ringed in the accent and the linked
 * one (pointed at here or on their raid frame, WEB-72) in info.
 *
 * Drawn in three passes: the health `rings`, which go under the living NPCs, the `dots` over them, and on `top`, whole,
 * the players being looked at: the followed one, the linked one and those the lens keeps.
 */
function drawPlayers(ctx: CanvasRenderingContext2D, o: SceneOptions, pass: "rings" | "dots" | "top") {
  const { frame, palette: p } = o;
  for (const pl of frame.players) {
    const { sx, sy, at } = pl;
    const isFollowed = pl.unit.key === o.followKey || (o.ringed?.has(pl.unit.key) ?? false);
    const isLinked = pl.unit.key === o.linkedKey;
    const looked = isFollowed || isLinked || (o.keeps?.has(pl.unit.key) ?? false);
    if (looked !== (pass === "top") || (pass === "rings" && at.dead)) continue;
    const dim = isLinked ? 1 : lensAlpha(o.keeps ?? null, pl.unit.key);
    ctx.globalAlpha = dim;
    if (at.dead) {
      crossOut(ctx, sx, sy, 6, p.mut);
    } else {
      ctx.globalAlpha = (at.held && at.ageMs > 0 ? 0.45 : 1) * dim;
      if (pass !== "dots") healthRing(ctx, pl, p);
      if (pass !== "rings") {
        rolePath(ctx, roleShape(pl.unit.role), sx, sy);
        ctx.fillStyle = classColour(p, pl.unit.className);
        ctx.strokeStyle = p.bg;
        ctx.lineWidth = 1.5;
        ctx.lineJoin = "round";
        ctx.fill();
        ctx.stroke();
      }
      ctx.globalAlpha = dim;
    }
    if (pass === "rings") {
      ctx.globalAlpha = 1;
      continue;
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
  o: Pick<SceneOptions, "view" | "frame" | "marks" | "layers" | "floor" | "npcPortraits" | "zoom"> & { reducedMotion?: boolean },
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
  for (const n of o.frame.npcs) if (near(n.sx, n.sy, npcRadius(n, o) + 2)) return { kind: "npc", placed: n };
  return null;
}
