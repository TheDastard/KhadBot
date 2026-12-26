// apps/web/src/components/timeline/tank-lanes.ts
//
// The Tanks channel's rows: per boss, a band of who held it and the taunts that landed under it, from the timeline's
// `tank_holds` and `taunts`. A page about tanks adds to them (`withTankExtras`, for a slice): a row per mechanic that
// swaps them, its hits as dots, and a row per holder with the defensives cast on them. A player is one who held a
// boss in the log; no role is read. Pure; channel-tanks.tsx draws what this returns.

import { formatClockTenths } from "@/lib/format";

import type { CooldownMark, HitMark, HoldMark, TimelineModel } from "./markers";
import type { PullTimelineData } from "./queries";

/** A boss's band, the taunts under it, and a row of hits or defensives, px; and the padding above and below them. */
export const H_TANK_BAND = 24;
export const H_TAUNTS = 14;
export const H_TANK_ROW = 22;
export const TANK_PAD = 3;

export interface Taunt {
  tMs: number;
  player: string;
  /** The holder's place, for its colour. */
  tone: number;
}

export interface TankRow {
  npcId: number;
  npc: string;
  holds: HoldMark[];
  taunts: Taunt[];
}

export interface HitRow {
  mechanicId: string;
  name: string;
  marks: HitMark[];
}

export interface DefensiveRow {
  player: string;
  tone: number;
  marks: CooldownMark[];
}

/** What a page about tanks adds under the bands. Keep it stable between renders. */
export interface TankExtras {
  hits: ReadonlyArray<{
    ref: string;
    tMs: number;
    mechanicId: string;
    name: string;
    player: string;
    stacks: number;
    past: boolean;
    /** The defensives running as it landed, by name. */
    up: readonly string[];
  }>;
  /** Whose defensives get a row, top to bottom. */
  holders: readonly string[];
}

/** Each holder's place, most swings first over every boss: what colours their bands, taunts and hits. */
function tones(holds: PullTimelineData["tank_holds"]): Map<string, number> {
  const swings = new Map<string, number>();
  for (const h of holds) swings.set(h.player, (swings.get(h.player) ?? 0) + h.swings);
  const ranked = [...swings].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return new Map(ranked.map(([player], i) => [player, i]));
}

export function buildTankRows(timeline: PullTimelineData): TankRow[] {
  const tone = tones(timeline.tank_holds);
  const rows = new Map<number, TankRow & { swings: number }>();
  timeline.tank_holds.forEach((h, i) => {
    const row = rows.get(h.npc_id) ?? { npcId: h.npc_id, npc: h.npc, holds: [], taunts: [], swings: 0 };
    const swings = `${h.swings} swing${h.swings === 1 ? "" : "s"}`;
    const span = `${formatClockTenths(h.start_ms)} to ${formatClockTenths(h.end_ms)}`;
    row.swings += h.swings;
    row.holds.push({
      id: `${h.ref}~${i}`,
      lane: "hold",
      tMs: h.start_ms,
      endMs: h.end_ms,
      ref: h.ref,
      npc: h.npc,
      player: h.player,
      swings: h.swings,
      start: h.start,
      tone: tone.get(h.player) ?? 0,
      label: `${h.player} held ${h.npc}, ${span}, ${swings}`,
      listText: `${h.player} held ${h.npc}, ${swings}`,
    });
    rows.set(h.npc_id, row);
  });
  for (const t of timeline.taunts) {
    rows.get(t.npc_id)?.taunts.push({ tMs: t.t_ms, player: t.player, tone: tone.get(t.player) ?? 0 });
  }
  return [...rows.values()]
    .sort((a, b) => b.swings - a.swings || a.npc.localeCompare(b.npc))
    .map(({ swings: _counted, ...row }) => ({ ...row, holds: row.holds.sort((a, b) => a.tMs - b.tMs) }));
}

/** The model with the swap hits and the holders' defensives under its bands, every one of them reachable by key. */
export function withTankExtras(model: TimelineModel, extras: TankExtras): TimelineModel {
  const tone = new Map(model.tanks.flatMap((r) => r.holds.map((h) => [h.player, h.tone] as const)));
  const rows = new Map<string, HitRow>();
  extras.hits.forEach((h, i) => {
    const row = rows.get(h.mechanicId) ?? { mechanicId: h.mechanicId, name: h.name, marks: [] };
    const stacks = `${h.stacks} stack${h.stacks === 1 ? "" : "s"}`;
    const past = h.past ? ", past the limit" : "";
    row.marks.push({
      id: `${h.ref}^${i}`,
      lane: "hit",
      tMs: h.tMs,
      endMs: h.tMs,
      ref: h.ref,
      name: h.name,
      player: h.player,
      stacks: h.stacks,
      past: h.past,
      up: h.up,
      tone: tone.get(h.player) ?? 0,
      label: `${h.name} on ${h.player}, ${formatClockTenths(h.tMs)}, ${stacks}${past}`,
      listText: `${h.name} on ${h.player}, ${stacks}${past}`,
    });
    rows.set(h.mechanicId, row);
  });
  const defensives: DefensiveRow[] = extras.holders.map((player) => ({
    player,
    tone: tone.get(player) ?? 0,
    marks: model.cooldowns
      .filter((c) => (c.group === "personal" && c.caster === player) || (c.group === "external" && c.recipient === player))
      .map((c) => ({ ...c, id: `${c.id}@tank`, row: 0, showText: false, inTanks: true })),
  }));
  const hits = [...rows.values()];
  const added = [...hits.flatMap((r) => r.marks), ...defensives.flatMap((r) => r.marks)];
  return {
    ...model,
    tankHits: hits,
    tankDefensives: defensives,
    ordered: [...model.ordered, ...added].sort((a, b) => a.tMs - b.tMs || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)),
  };
}

/** The channel's height on this pull, px; 0 with no band. */
export function tankHeight(model: TimelineModel): number {
  if (!model.tanks.length) return 0;
  return (
    2 * TANK_PAD +
    model.tanks.length * (H_TANK_BAND + H_TAUNTS) +
    (model.tankHits.length + model.tankDefensives.length) * H_TANK_ROW
  );
}
