// apps/web/src/components/replay/layers/units.ts
//
// The boss, the adds and the players at the playhead, drawn in the order that keeps a boss recognisable under a melee
// stack and hides no player (WEB-74), with their names.

import { formatClock } from "@/lib/format";

import type { Palette, Placed, SceneOptions } from "../draw";
import { lensAlpha } from "../lenses";
import { NPC_FRESH_MS, roleShape, type AddShape, type RoleShape } from "../tracks";

import { classColour, crossOut, label } from "./paint";

export const DOT_R = 6.5;
export const RING_R = 10.5;
export const FOLLOW_R = 15;
export const LINKED_R = 18;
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

/** At or above this zoom, every player without a name label gets their name's first two letters under the marker. */
export const INITIALS_ZOOM = 2;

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

/** An NPC's marker radius, for drawing, labels and hit-testing. */
export function npcRadius(n: Pick<Placed, "unit">, o: Pick<SceneOptions, "npcPortraits" | "view" | "zoom">): number {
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

export function drawUnits(ctx: CanvasRenderingContext2D, o: SceneOptions) {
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
      label(ctx, numbered, sx, sy - r - 9, n.unit.boss ? p.ink : accent, p, n.unit.boss ? "600" : "", o.names);
    } else if (name) {
      label(ctx, name, sx, sy - r - 9, n.unit.boss ? p.ink : accent, p, n.unit.boss ? "600" : "", o.names);
    }
    if (hovered && at.dead && at.deathMs != null) {
      label(ctx, `died ${formatClock(at.deathMs)}`, sx, sy + r + 10, p.mut, p, "", o.names);
    } else if (hovered && stale) {
      label(ctx, `last seen ${(at.ageMs / 1000).toFixed(1)} s ago`, sx, sy + r + 10, p.mut, p, "", o.names);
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
      label(ctx, text.text, sx, sy + (isLinked && isFollowed ? LINKED_R : FOLLOW_R) + 9, colour, p, "", o.names);
    }
    ctx.globalAlpha = 1;
  }
}
