// apps/web/src/components/timeline/rows/healer-lanes.ts
//
// The Healer cooldowns channel's lanes: every raid defensive cast by a player known to be a healer (the payload's
// `caster_role`), one lane per healer and spell. `splitHealers` moves those casts out of the Raid defensives lane, which
// keeps every other one: casts by tanks and damage dealers, and by players whose role isn't known. One test decides
// (`isHealerCast`), so each raid cast is in exactly one of the two channels. The chart splits its model only while the
// channel is on; without it Raid defensives draws everyone's.
//
// `raidLanes` is for a slice about the raid's cooldowns (Throughput): the same lanes, with what each cast met after its
// bar, for every caster. The focus player's come first, then the healers'; the rest, players whose role the log
// doesn't show among them, are folded until asked for, and never called anything but that. `castLanes` groups any casts.

import { plural } from "@/lib/format";

import {
  CAST_ICON_PX,
  LABEL_GAP_PX,
  PACK_GAP_PX,
  fitLabels,
  labelPx,
  msPerPx,
  packLane,
} from "../marker-packing";
import type {
  CastLane,
  CasterLane,
  CooldownMark,
  LaneNote,
  Marker,
  TimelineModel,
} from "../markers";

/** Whether a cast is a raid defensive by a player known to be a healer. */
export function isHealerCast(c: Pick<CooldownMark, "group" | "casterRole">): boolean {
  return (c.group === "raid" || c.group === "healer") && c.casterRole === "healer";
}

/**
 * A lane per player and spell, on copies: by player name, a player's lanes in the order they first cast them (`casts`
 * are in time order). The player named `first` leads.
 */
export function castLanes(casts: readonly CooldownMark[], { first = null }: { first?: string | null } = {}): CasterLane[] {
  const lanes = new Map<string, CasterLane>();
  for (const m of casts) {
    const key = `${m.caster}\n${m.spellId}`;
    const lane = lanes.get(key) ?? { key, caster: m.caster, spell: m.spell, marks: [] };
    lane.marks.push({ ...m, group: "healer" });
    lanes.set(key, lane);
  }
  const behind = (l: CasterLane) => (l.caster === first ? 0 : 1);
  return [...lanes.values()].sort((a, b) => behind(a) - behind(b) || a.caster.localeCompare(b.caster));
}

/** The model with healers' raid casts in lanes of their own, laid out for a track zoomed `zoom` times, on copies. */
export function splitHealers(model: TimelineModel, durationMs: number, zoom = 1): TimelineModel {
  const raid = model.lanes["raid-defensives"].marks;
  if (!raid.some(isHealerCast)) return model;
  const others = raid.filter((m) => !isHealerCast(m)).map((m) => ({ ...m }));
  const healers = castLanes(raid.filter(isHealerCast));
  healers.forEach((lane, row) => {
    for (const m of lane.marks) m.row = row;
    fitLabels(lane.marks, durationMs, zoom);
  });
  return withLanes(model, healers, packLane(others, durationMs, zoom));
}

function withLanes(model: TimelineModel, healers: CasterLane[], rest: CastLane): TimelineModel {
  const copies = new Map([...rest.marks, ...healers.flatMap((l) => l.marks)].map((m) => [m.id, m]));
  return {
    ...model,
    ordered: model.ordered.map((m): Marker => copies.get(m.id) ?? m),
    cooldowns: model.cooldowns.map((m) => copies.get(m.id) ?? m),
    lanes: { ...model.lanes, "raid-defensives": rest },
    healers,
  };
}

// ---------------------------------------------------------------------------
// Lanes that say what each cast met
// ---------------------------------------------------------------------------

export interface LaneOptions {
  /** What each cast met, by its ref. */
  notes: Readonly<Record<string, LaneNote>>;
  /** The focus player, whose lanes come first and are never folded. */
  focus: string | null;
  /** Draw this player's lanes and no one else's, for a page about them. */
  only?: string;
}

export interface RaidLanes {
  model: TimelineModel;
  /** The lanes that aren't a known healer's or the focus player's: under the others when `open`, else not drawn. */
  others: CasterLane[];
}

/** The model with every raid cast in a noted lane; with no known healer's among them nothing is folded. */
export function raidLanes(
  model: TimelineModel,
  durationMs: number,
  { notes, focus, only }: LaneOptions,
  open: boolean,
  zoom = 1,
): RaidLanes {
  const casts = model.lanes["raid-defensives"].marks.filter((m) => only === undefined || m.caster === only);
  const folds = casts.some(isHealerCast);
  const leads = (l: CasterLane) => l.caster === focus || l.marks.some(isHealerCast);
  const all = castLanes(casts, { first: focus }).map((l) => ({ ...l, noted: true, focus: l.caster === focus }));
  const others = all.filter((l) => !leads(l));
  const drawn = [...all.filter(leads), ...(open || !folds ? others : [])];
  drawn.forEach((lane, row) => {
    for (const m of lane.marks) {
      m.row = row;
      const note = notes[m.ref];
      if (!note) continue;
      m.note = { ...note, side: "after" };
      if (note.text) m.label = `${m.label}, ${note.text}`;
    }
    fitNotes(lane.marks, durationMs, zoom);
  });
  return { model: withLanes(model, drawn, { marks: [], rows: 1, hidden: 0 }), others: folds ? others : [] };
}

/** Whose the folded lanes are: "3 more lanes, by players whose role isn't known". */
export function othersText(others: readonly CasterLane[]): string {
  const known = others.filter((l) => l.marks.some((m) => m.casterRole !== null)).length;
  const unknown = others.length - known;
  const lanes = plural(others.length, "more lane");
  if (!known) return `${lanes}, by ${new Set(others.map((l) => l.caster)).size === 1 ? "a player" : "players"} whose role isn't known`;
  const dealt = "by tanks and damage dealers";
  return unknown ? `${lanes}: ${known} ${dealt}, ${unknown} by players whose role isn't known` : `${lanes}, ${dealt}`;
}

/**
 * Where each cast of a lane has room for its note at the narrowest track: after its bar, before the next cast; else
 * before its icon, after the last cast's drawing; else nowhere, and only the tooltip says it.
 */
export function fitNotes(marks: readonly CooldownMark[], durationMs: number, zoom = 1): void {
  const perPx = msPerPx(durationMs, zoom);
  let drawnTo = 0;
  marks.forEach((m, i) => {
    const barEnd = Math.max(m.endMs, m.tMs + CAST_ICON_PX * perPx);
    const width = m.note?.text ? (labelPx(m.note.text) + LABEL_GAP_PX) * perPx : 0;
    const next = marks[i + 1]?.tMs ?? durationMs;
    const after = barEnd + width <= next;
    const before = !after && m.tMs - width >= drawnTo;
    m.showText = width > 0 && (after || before);
    if (m.note) m.note.side = before ? "before" : "after";
    drawnTo = barEnd + (after ? width : 0) + PACK_GAP_PX * perPx;
  });
}
