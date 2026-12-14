// apps/web/src/components/timeline/markers.ts
//
// The timeline's markers, built from the timeline payload: one flat list of every marker in time order, the mechanic
// rows, the cooldown lanes by purpose, which markers each view draws (the order the arrow keys and the "Markers as a
// list" disclosure follow, across lanes), and which markers a selection links to. Pure functions; nothing here draws.
//
// Lanes, top to bottom: phases (bands, not markers) and the raid buffs row (Bloodlust and its kin: offensive casts
// with `target: raid`, drawn as a band across every lane), one row per mechanic, deaths (stacked into rows where they
// crowd), damage windows, raid defensives (defensive, `target: raid`), externals (defensive, `target: external`),
// battle rez (utility, role `resurrect`), burn windows (one marker per occurrence of an encounter file's burn window),
// offensive (every other offensive cast: a density strip, or one row per caster), personals (defensive,
// `target: personal`; one row per player, shown on demand). Other utility casts are not drawn; the marker list names
// them.
//
// Windows, deaths and burn windows carry the availability lists from the payload (ready and not used, held, spent
// before): `readyCount` and `heldCount` count only the findings, never the `prompt` items, which are questions. A burn
// window's label says its stakes and its held count, as questions ("2 to check") through an optimal window.
//
// Rows, labels, stacked deaths and the density strip are laid out for the narrowest track; `zoomModel` lays them out
// again for a track zoomed in (the chart's mouse-wheel zoom), on copies of the markers it changes.
//
// Each cast in the payload is one use: the API drops the second row WarcraftLogs logs for some casts on another player
// (Power Infusion, on the target and then on the caster), so nothing here merges casts.

import { heldText, STAKES_TEXT } from "@/components/shared/availability";
import { formatClockTenths } from "@/lib/format";
import { parseRef } from "@/lib/refs";

import type { PullTimelineData } from "./queries";

export type Lane = "mechanic" | "death" | "window" | "cooldown" | "burn";

/** Time ties break by lane in this order, then by id, so the order never depends on the payload's. */
export const LANE_RANK: Record<Lane, number> = { mechanic: 0, death: 1, window: 2, cooldown: 3, burn: 4 };

/** Which cooldown lane a cast is drawn in; `utility` casts are not drawn. */
export type CastGroup = "band" | "raid" | "external" | "rez" | "offensive" | "personal" | "utility";

interface MarkerBase {
  /** Unique within the timeline (a mechanic's ref is shared by its clusters). */
  id: string;
  lane: Lane;
  tMs: number;
  /** The end of a span (a mechanic cluster, a cast's effect); equal to `tMs` for a point. */
  endMs: number;
  /** The evidence ref Enter selects. */
  ref: string;
  /** The marker's accessible name. */
  label: string;
  /** The line "Markers as a list" shows after the time. */
  listText: string;
}

export interface MechanicMark extends MarkerBase {
  lane: "mechanic";
  mechanicId: string;
  name: string;
  failures: number;
  hits: number;
  /** This cluster's place among its mechanic's clusters on the pull (1-based), and how many there are. */
  clusterN: number;
  clusterOf: number;
}
export interface DeathMark extends MarkerBase {
  lane: "death";
  n: number;
  /** The death lane's row (0 at the top): deaths closer together than a marker's width stack into rows. */
  row: number;
  player: string;
  afterCutoff: boolean;
  /** The player's personal defensives ready at the death and not used in its window. */
  personalsReady: PersonalReady[];
}
export interface CooldownMark extends MarkerBase {
  lane: "cooldown";
  group: CastGroup;
  spellId: number;
  spell: string;
  caster: string;
  category: "defensive" | "offensive" | "utility";
  /** Whether the payload knew when the effect ended; without it `endMs` is `tMs` and the marker has no tail. */
  hasEnd: boolean;
  /** The player an external or a battle rez landed on. */
  recipient: string | null;
  /** The row within its lane: packed for raid defensives, externals and rezzes; the caster's for offensive casts. */
  row: number;
  /**
   * Whether its text (`castText`) is drawn after the icon: only when it ends before the next cast in its row and before
   * the pull's end at the narrowest track (`fitLabels`). Otherwise the icon stands alone and the tooltip names it.
   */
  showText: boolean;
  useN: number;
  useOf: number;
}
export interface WindowMark extends MarkerBase {
  lane: "window";
  name: string;
  short: string;
  occurrence: number;
  covered: boolean;
  /** Spell IDs of the raid defensives active at the window's first hit. */
  defensiveActive: number[];
  /** Raid defensives that started during the occurrence, `lateMs` after its first hit. */
  late: Array<{ spellId: number; lateMs: number }>;
  /** Raid and external defensives ready at the first hit and not used on it. */
  readyUnused: PlayerReady[];
  /** Cooldowns down at the first hit because of a cast shortly before (exact) or maybe (prompt). */
  spentBefore: Spent[];
}
export interface BurnMark extends MarkerBase {
  lane: "burn";
  name: string;
  short: string;
  occurrence: number;
  /** What missing the window costs: through a critical one a held offensive is a finding, an optimal one a question. */
  stakes: BurnIn["stakes"];
  /** Offensive casts whose effect covered part of the occurrence. */
  used: Used[];
  /** Offensives ready for the whole occurrence and not cast in it. */
  held: PlayerReady[];
  spentBefore: Spent[];
}

export type Marker = MechanicMark | DeathMark | CooldownMark | WindowMark | BurnMark;

type WindowIn = PullTimelineData["windows"][number];
type BurnIn = PullTimelineData["burns"][number];
export type PlayerReady = WindowIn["ready_unused"][number];
export type Spent = WindowIn["spent_before"][number];
export type Used = BurnIn["offensives_used"][number];
export type PersonalReady = PullTimelineData["deaths"][number]["personals_ready"][number];

export interface MechanicRow {
  mechanicId: string;
  name: string;
  failures: number;
  marks: MechanicMark[];
}

export interface OffensiveDensity {
  /** Each slice's length, ms. */
  binMs: number;
  /** How many offensive casts are active in each slice. */
  counts: number[];
  peak: number;
  /** The start of the first slice with the peak count. */
  peakMs: number;
}

export interface TimelineModel {
  /** Every marker in time order, drawn or not. */
  ordered: Marker[];
  rows: MechanicRow[];
  deaths: DeathMark[];
  /** How many rows the death lane needs (at least 1, at most `MAX_DEATH_ROWS`). */
  deathRows: number;
  windows: WindowMark[];
  /** Burn-window occurrences in time order. */
  burns: BurnMark[];
  /** Every cast after merging echoes, in time order. */
  cooldowns: CooldownMark[];
  bands: CooldownMark[];
  raid: CooldownMark[];
  raidRows: number;
  externals: CooldownMark[];
  externalRows: number;
  rez: CooldownMark[];
  rezRows: number;
  offensive: CooldownMark[];
  /** The casters with offensive casts, by name; an offensive cast's `row` is its caster's index here. */
  offensiveCasters: string[];
  density: OffensiveDensity;
  /** Each player's personal casts, by player name (sorted). */
  personals: Map<string, CooldownMark[]>;
}

/** "1 personal", "2 personals". */
function countText(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

/** An encounter-file ID as words when the file gave no name ("caustic_waves" -> "Caustic waves"). */
export function humanize(id: string): string {
  const words = id.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : id;
}

const SMALL_WORDS = new Set(["of", "the", "and", "to", "a", "in"]);

/** "Rage of the Shackled" becomes "RotS": capitals for the words that matter, lower case for the small ones. */
export function abbreviate(name: string): string {
  const words = name.split(/\s+/).filter(Boolean);
  if (words.length < 2) return name;
  return words
    .map((w) => (SMALL_WORDS.has(w.toLowerCase()) ? w.charAt(0).toLowerCase() : w.charAt(0).toUpperCase()))
    .join("");
}

export function compareMarkers(a: Marker, b: Marker): number {
  return a.tMs - b.tMs || LANE_RANK[a.lane] - LANE_RANK[b.lane] || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** Markers in the order the arrow keys follow: time, then lane, then id. */
export function orderMarkers<T extends Marker>(markers: readonly T[]): T[] {
  return [...markers].sort(compareMarkers);
}

// ---------------------------------------------------------------------------
// Packing
// ---------------------------------------------------------------------------

/**
 * Which row each item (given in order of start) sits in: the first row whose last item ended by this one's start.
 * Past `maxRows`, an item goes in the row whose last item ended first, the row it overlaps least.
 */
export function packRows(items: ReadonlyArray<{ start: number; end: number }>, maxRows: number): number[] {
  const last: number[] = [];
  return items.map(({ start, end }) => {
    let row = last.findIndex((prev) => prev <= start);
    if (row < 0) row = last.length < maxRows ? last.length : last.indexOf(Math.min(...last));
    last[row] = end;
    return row;
  });
}

/**
 * Which row each death (given in time order) sits in: the first row whose last death is at least `gapMs` earlier,
 * so no two deaths in a row are closer than a marker's width. Past `maxRows`, a death goes in the row whose last
 * death is oldest, the row it overlaps least.
 */
export function assignDeathRows(times: readonly number[], gapMs: number, maxRows: number): number[] {
  return packRows(
    times.map((t) => ({ start: t, end: t + gapMs })),
    maxRows,
  );
}

/**
 * The track is at least 600 px (the chart's 760 px minimum less the lane labels). Widths in px become fractions of
 * the pull at that width, so what doesn't touch there touches nowhere. Zoomed `zoom` times, the track is at least
 * `zoom` × 600 px, so a pixel is that much less time (`msPerPx`).
 */
export const TRACK_MIN_PX = 600;

/** Milliseconds per pixel at the narrowest track, zoomed `zoom` times. */
export function msPerPx(durationMs: number, zoom = 1): number {
  return durationMs / (TRACK_MIN_PX * Math.max(1, zoom));
}
/** A death marker is 8 px wide. */
export const DEATH_GAP_FRACTION = 8 / TRACK_MIN_PX;
/** The most rows the death lane grows to; a crowd past this shares rows, still reached by the arrow keys. */
export const MAX_DEATH_ROWS = 5;
/** The most rows a packed cast lane (raid defensives, externals, battle rez) grows to. */
export const MAX_CAST_ROWS = 6;
/** A cast's icon, px. */
export const CAST_ICON_PX = 20;
/** A label's width per character and the gaps around it, px (11 px text). */
const LABEL_CHAR_PX = 6.2;
const LABEL_PAD_PX = 10;

/**
 * The text drawn after a cast's icon: the spell for a personal (its row already names the player), the caster for a
 * raid defensive, and the caster and recipient for an external or a rez.
 */
export function castText(c: Pick<CooldownMark, "group" | "caster" | "recipient" | "spell">): string {
  if (c.group === "personal") return c.spell;
  return (c.group === "external" || c.group === "rez") && c.recipient ? `${c.caster} → ${c.recipient}` : c.caster;
}

/** Where a packed cast's icon, tail and label end, ms: the label follows the tail, or the icon when it is longer. */
export function castExtentEnd(c: CooldownMark, durationMs: number, zoom = 1): number {
  const perPx = msPerPx(durationMs, zoom);
  const tail = Math.max(c.endMs, c.tMs + CAST_ICON_PX * perPx);
  return tail + (LABEL_PAD_PX + castText(c).length * LABEL_CHAR_PX) * perPx;
}

// ---------------------------------------------------------------------------
// Casts
// ---------------------------------------------------------------------------

type CastIn = PullTimelineData["cooldowns"][number];

/** The lane a cast is drawn in, from its file's category and target, and its role for utilities. */
export function castGroup(c: Pick<CastIn, "category" | "target" | "role">): CastGroup {
  if (c.category === "offensive") return c.target === "raid" ? "band" : "offensive";
  if (c.category === "defensive") {
    if (c.target === "raid") return "raid";
    if (c.target === "external") return "external";
    if (c.target === "personal") return "personal";
    return "utility";
  }
  return c.role === "resurrect" ? "rez" : "utility";
}

/** How many offensive casts are active in each of `bins` slices; a cast with no known end counts in its first slice. */
export function offensiveDensity(casts: readonly CooldownMark[], durationMs: number, bins = 120): OffensiveDensity {
  const binMs = Math.max(1, durationMs / bins);
  const counts = new Array<number>(bins).fill(0);
  for (const c of casts) {
    const first = Math.min(bins - 1, Math.max(0, Math.floor(c.tMs / binMs)));
    const last = c.hasEnd ? Math.min(bins - 1, Math.max(first, Math.ceil(c.endMs / binMs) - 1)) : first;
    for (let i = first; i <= last; i++) counts[i]! += 1;
  }
  const peak = Math.max(0, ...counts);
  return { binMs, counts, peak, peakMs: peak ? counts.indexOf(peak) * binMs : 0 };
}

function castMark(c: CastIn, group: CastGroup, useN: number, useOf: number): CooldownMark {
  const hasEnd = c.end_ms !== null && c.end_ms > c.t_ms;
  const endMs = hasEnd ? c.end_ms! : c.t_ms;
  const on = !!c.recipient && c.recipient !== c.caster;
  const who = on ? `${c.caster} on ${c.recipient}` : c.caster;
  const until = hasEnd ? ` to ${formatClockTenths(endMs)}` : "";
  return {
    id: c.ref,
    lane: "cooldown",
    group,
    tMs: c.t_ms,
    endMs,
    hasEnd,
    ref: c.ref,
    spellId: c.spell_id,
    spell: c.spell,
    caster: c.caster,
    category: c.category,
    recipient: c.recipient,
    row: 0,
    showText: true,
    useN,
    useOf,
    label: `${c.spell}, ${who}, ${formatClockTenths(c.t_ms)}${until}`,
    listText: `${c.spell}, ${on ? `${c.caster} → ${c.recipient}` : c.caster}`,
  };
}

/**
 * Sets `showText` on each cast of one lane (given in time order, rows already set): its text is drawn only when the
 * icon, tail and text end before the next cast in the same row starts and before the pull ends, measured at the
 * narrowest track, so no two labels touch and none runs past the chart's right edge at any width.
 */
export function fitLabels(marks: readonly CooldownMark[], durationMs: number, zoom = 1): void {
  const nextInRow = new Map<number, number>();
  for (let i = marks.length - 1; i >= 0; i--) {
    const m = marks[i]!;
    m.showText = castExtentEnd(m, durationMs, zoom) <= (nextInRow.get(m.row) ?? durationMs);
    nextInRow.set(m.row, m.tMs);
  }
}

function packLane(marks: CooldownMark[], durationMs: number, zoom = 1): number {
  const rows = packRows(
    marks.map((m) => ({ start: m.tMs, end: castExtentEnd(m, durationMs, zoom) })),
    MAX_CAST_ROWS,
  );
  marks.forEach((m, i) => (m.row = rows[i]!));
  fitLabels(marks, durationMs, zoom);
  return Math.max(1, ...rows.map((r) => r + 1));
}

/** The density strip's slices: 120 across the pull, more when zoomed so a slice stays about 5 px wide. */
export function densityBins(zoom = 1): number {
  return Math.min(MAX_DENSITY_BINS, Math.round(120 * Math.max(1, zoom)));
}
const MAX_DENSITY_BINS = 4_800;

// ---------------------------------------------------------------------------
// The model
// ---------------------------------------------------------------------------

export function buildTimeline(timeline: PullTimelineData): TimelineModel {
  const rowsById = new Map<string, MechanicRow>();
  for (const m of timeline.mechanics) {
    const name = m.name ?? humanize(m.mechanic_id);
    const row = rowsById.get(m.mechanic_id) ?? { mechanicId: m.mechanic_id, name, failures: 0, marks: [] };
    row.failures += m.failures;
    const failures = m.failures === 0 ? "no failures" : `${m.failures} failure${m.failures === 1 ? "" : "s"}`;
    row.marks.push({
      id: `${m.ref}#${m.cluster}`,
      lane: "mechanic",
      tMs: m.t_ms,
      endMs: Math.max(m.end_ms, m.t_ms),
      ref: m.ref,
      mechanicId: m.mechanic_id,
      name,
      failures: m.failures,
      hits: m.hits,
      clusterN: 0,
      clusterOf: 0,
      label: `${name}, ${formatClockTenths(m.t_ms)}, ${failures}`,
      listText: `${name} cluster, ${failures}`,
    });
    rowsById.set(m.mechanic_id, row);
  }
  const hitsOf = (row: MechanicRow) => row.marks.reduce((sum, x) => sum + x.hits, 0);
  const rows = [...rowsById.values()].sort(
    (a, b) => b.failures - a.failures || hitsOf(b) - hitsOf(a) || a.name.localeCompare(b.name),
  );
  for (const row of rows) {
    row.marks = orderMarkers(row.marks);
    row.marks.forEach((mark, i) => {
      mark.clusterN = i + 1;
      mark.clusterOf = row.marks.length;
    });
  }

  const deathsInTime = [...timeline.deaths].sort((a, b) => a.t_ms - b.t_ms || a.ref.localeCompare(b.ref));
  const deathRowOf = assignDeathRows(
    deathsInTime.map((d) => d.t_ms),
    timeline.duration_ms * DEATH_GAP_FRACTION,
    MAX_DEATH_ROWS,
  );
  const deaths: DeathMark[] = deathsInTime.map((d, i) => {
    const parsed = parseRef(d.ref);
    const n = parsed?.kind === "death" ? parsed.n : i + 1;
    const after = d.after_cutoff ? ", after cutoff" : "";
    const ready = d.personals_ready.length;
    return {
      id: d.ref,
      lane: "death",
      tMs: d.t_ms,
      endMs: d.t_ms,
      ref: d.ref,
      n,
      row: deathRowOf[i]!,
      player: d.name,
      afterCutoff: d.after_cutoff,
      personalsReady: d.personals_ready,
      label: `Death ${n}, ${d.name}, ${formatClockTenths(d.t_ms)}${after}${ready ? `, ${countText(ready, "personal")} ready` : ""}`,
      listText: `Death ${n}, ${d.name}${d.after_cutoff ? " (after cutoff)" : ""}`,
    };
  });
  const deathRows = Math.max(1, ...deathRowOf.map((r) => r + 1));

  const inTime = [...timeline.cooldowns].sort((a, b) => a.t_ms - b.t_ms || a.ref.localeCompare(b.ref));
  const uses = new Map<number, number>();
  for (const c of inTime) uses.set(c.spell_id, (uses.get(c.spell_id) ?? 0) + 1);
  const seen = new Map<number, number>();
  const cooldowns = inTime.map((c) => {
    const useN = (seen.get(c.spell_id) ?? 0) + 1;
    seen.set(c.spell_id, useN);
    return castMark(c, castGroup(c), useN, uses.get(c.spell_id) ?? useN);
  });
  const of = (group: CastGroup) => cooldowns.filter((c) => c.group === group);

  const raid = of("raid");
  const externals = of("external");
  const rez = of("rez");
  const offensive = of("offensive");
  const offensiveCasters = [...new Set(offensive.map((c) => c.caster))].sort((a, b) => a.localeCompare(b));
  offensive.forEach((c) => (c.row = offensiveCasters.indexOf(c.caster)));
  const personals = new Map<string, CooldownMark[]>();
  for (const c of of("personal").sort((a, b) => a.caster.localeCompare(b.caster))) {
    personals.set(c.caster, [...(personals.get(c.caster) ?? []), c]);
  }
  for (const list of personals.values()) {
    list.sort((a, b) => a.tMs - b.tMs);
    fitLabels(list, timeline.duration_ms); // one row per player: every cast is in row 0
  }

  const windows: WindowMark[] = timeline.windows.map((w) => {
    const name = w.name ?? humanize(w.window_id);
    const state = w.covered ? "covered" : "missed";
    const ready = w.ready_unused.length;
    return {
      id: w.ref,
      lane: "window",
      tMs: w.t_ms,
      endMs: w.t_ms,
      ref: w.ref,
      name,
      short: abbreviate(name),
      occurrence: w.occurrence,
      covered: w.covered,
      defensiveActive: w.defensive_cooldowns_active,
      late: w.defensive_cooldowns_late.map((l) => ({ spellId: l.spell_id, lateMs: l.late_ms })),
      readyUnused: w.ready_unused,
      spentBefore: w.spent_before,
      label: `${name} ${w.occurrence}, ${formatClockTenths(w.t_ms)}, ${state}${ready ? `, ${ready} ready` : ""}`,
      listText: `${name} ${w.occurrence}, ${state}${ready ? `, ${ready} ready` : ""}`,
    };
  });

  const burns: BurnMark[] = [...timeline.burns]
    .sort((a, b) => a.start_ms - b.start_ms || a.ref.localeCompare(b.ref))
    .map((b) => {
      const name = b.name ?? humanize(b.burn_id);
      const held = `${STAKES_TEXT[b.stakes].toLowerCase()}, ${heldText(b.stakes, b.held.length)}`;
      return {
        id: b.ref,
        lane: "burn",
        tMs: b.start_ms,
        endMs: Math.max(b.end_ms, b.start_ms),
        ref: b.ref,
        name,
        short: abbreviate(name),
        occurrence: b.occurrence,
        stakes: b.stakes,
        used: b.offensives_used,
        held: b.held,
        spentBefore: b.spent_before,
        label: `${name} ${b.occurrence}, ${formatClockTenths(b.start_ms)} to ${formatClockTenths(b.end_ms)}, ${held}`,
        listText: `${name} ${b.occurrence}, ${held}`,
      };
    });

  const ordered = orderMarkers<Marker>([
    ...rows.flatMap((r) => r.marks),
    ...deaths,
    ...cooldowns,
    ...windows,
    ...burns,
  ]);
  return {
    ordered,
    rows,
    deaths,
    deathRows,
    windows,
    burns,
    cooldowns,
    bands: of("band"),
    raid,
    raidRows: packLane(raid, timeline.duration_ms),
    externals,
    externalRows: packLane(externals, timeline.duration_ms),
    rez,
    rezRows: packLane(rez, timeline.duration_ms),
    offensive,
    offensiveCasters,
    density: offensiveDensity(offensive, timeline.duration_ms),
    personals,
  };
}

/**
 * The model laid out for a track zoomed `zoom` times: what depends on how much time a pixel is (the death lane's
 * stacking, the packed cast lanes' rows, which casts have room for their text, the density strip's slices) is worked
 * out again, on copies of the markers it changes, so the model given is never changed. At 1 it returns that model.
 */
export function zoomModel(model: TimelineModel, durationMs: number, zoom: number): TimelineModel {
  if (zoom <= 1) return model;
  const copies = new Map<string, Marker>();
  const copy = <T extends DeathMark | CooldownMark>(m: T): T => {
    const c = { ...m };
    copies.set(m.id, c);
    return c;
  };
  const deaths = model.deaths.map(copy);
  const deathRowOf = assignDeathRows(
    deaths.map((d) => d.tMs),
    durationMs * DEATH_GAP_FRACTION / Math.max(1, zoom),
    MAX_DEATH_ROWS,
  );
  deaths.forEach((d, i) => (d.row = deathRowOf[i]!));
  const raid = model.raid.map(copy);
  const externals = model.externals.map(copy);
  const rez = model.rez.map(copy);
  const personals = new Map<string, CooldownMark[]>();
  for (const [player, list] of model.personals) {
    const marks = list.map(copy);
    fitLabels(marks, durationMs, zoom);
    personals.set(player, marks);
  }
  const swap = <T extends Marker>(m: T): T => (copies.get(m.id) as T | undefined) ?? m;
  return {
    ...model,
    ordered: model.ordered.map(swap),
    deaths,
    deathRows: Math.max(1, ...deathRowOf.map((r) => r + 1)),
    cooldowns: model.cooldowns.map(swap),
    raid,
    raidRows: packLane(raid, durationMs, zoom),
    externals,
    externalRows: packLane(externals, durationMs, zoom),
    rez,
    rezRows: packLane(rez, durationMs, zoom),
    density: offensiveDensity(model.offensive, durationMs, densityBins(zoom)),
    personals,
  };
}

// ---------------------------------------------------------------------------
// What a view draws
// ---------------------------------------------------------------------------

export interface TimelineView {
  /** Offensive casts one row per caster (true) or as the density strip (false). */
  offensiveByCaster: boolean;
  /** The players whose personal rows are shown. */
  personalPlayers: readonly string[];
}

const DRAWN_ALWAYS = new Set<CastGroup>(["band", "raid", "external", "rez"]);

/** The markers a view draws, in the order the arrow keys follow. */
export function visibleMarkers(model: TimelineModel, view: TimelineView): Marker[] {
  const shown = new Set(view.personalPlayers);
  return model.ordered.filter(
    (m) =>
      m.lane !== "cooldown" ||
      DRAWN_ALWAYS.has(m.group) ||
      (m.group === "offensive" && view.offensiveByCaster) ||
      (m.group === "personal" && shown.has(m.caster)),
  );
}

/** The casts a view does not draw, in time order, for the marker list. */
export function hiddenMarkers(model: TimelineModel, visible: readonly Marker[]): CooldownMark[] {
  const drawn = new Set(visible.map((m) => m.id));
  return model.cooldowns.filter((c) => !drawn.has(c.id));
}

/**
 * Whose personal rows show: every player with a personal cast when `all` is set; otherwise the selected death's
 * player, or the caster of a selected personal cast (so selecting a cast in the row keeps the row).
 */
export function personalPlayersFor(model: TimelineModel, selectedRef: string | null, all: boolean): string[] {
  if (all) return [...model.personals.keys()];
  if (!selectedRef) return [];
  const death = model.deaths.find((d) => d.ref === selectedRef);
  if (death) return [death.player];
  const cast = model.cooldowns.find((c) => c.ref === selectedRef);
  return cast?.group === "personal" ? [cast.caster] : [];
}

// ---------------------------------------------------------------------------
// Selection links
// ---------------------------------------------------------------------------

/** How long after a damage window's first hit a death counts as the window's, ms. */
export const WINDOW_DEATH_MS = 10_000;

/** Whether a cast's effect was active at `t` (a cast with no known end: only at its own time). */
export function activeAt(c: CooldownMark, t: number): boolean {
  return c.tMs <= t && t <= c.endMs;
}

/** The damage window a death falls in: the latest one at or before it, within `WINDOW_DEATH_MS`. */
export function windowOfDeath(windows: readonly WindowMark[], d: DeathMark): WindowMark | null {
  let found: WindowMark | null = null;
  for (const w of windows) if (w.tMs <= d.tMs && d.tMs <= w.tMs + WINDOW_DEATH_MS && (!found || w.tMs > found.tMs)) found = w;
  return found;
}

/**
 * The casts a damage window links: those active at its first hit, plus, for each raid defensive the payload lists
 * as active there, its latest cast at or before the hit (which also covers a cast with no known end).
 */
export function castsForWindow(model: TimelineModel, w: WindowMark): CooldownMark[] {
  const out = new Set(model.cooldowns.filter((c) => activeAt(c, w.tMs)));
  for (const spellId of w.defensiveActive) {
    const latest = model.raid.filter((c) => c.spellId === spellId && c.tMs <= w.tMs).at(-1);
    if (latest) out.add(latest);
  }
  return [...out];
}

/**
 * The ids of the markers a selection links to, the selected markers included; null when the selection links
 * nothing (none, a mechanic, or a ref the timeline doesn't have), so nothing dims.
 *
 * - A window links the casts active at its first hit (`castsForWindow`), the casts that left a cooldown down at it
 *   (`spentBefore`), the deaths up to `WINDOW_DEATH_MS` after it and the mechanic clusters in that span.
 * - A burn window links the offensive casts used in it and those that left an offensive down at its start.
 * - A death links the casts on that player (an external's or a rez's recipient), the player's personals, the window
 *   it falls in and the mechanic clusters in the `WINDOW_DEATH_MS` before it.
 * - A cast links the windows whose first hit falls inside its effect, the windows and burn windows it was spent
 *   before or used in, and the mechanic clusters in it.
 */
export function linkedIds(model: TimelineModel, ref: string | null): Set<string> | null {
  if (!ref) return null;
  const ids = new Set<string>();
  const clustersIn = (start: number, end: number) => {
    for (const row of model.rows) for (const m of row.marks) if (m.tMs <= end && m.endMs >= start) ids.add(m.id);
  };

  const w = model.windows.find((x) => x.ref === ref);
  if (w) {
    ids.add(w.id);
    for (const c of castsForWindow(model, w)) ids.add(c.id);
    for (const s of w.spentBefore) ids.add(s.cast_ref);
    for (const d of model.deaths) if (d.tMs >= w.tMs && d.tMs <= w.tMs + WINDOW_DEATH_MS) ids.add(d.id);
    clustersIn(w.tMs, w.tMs + WINDOW_DEATH_MS);
    return ids;
  }
  const b = model.burns.find((x) => x.ref === ref);
  if (b) {
    ids.add(b.id);
    for (const u of b.used) ids.add(u.cast_ref);
    for (const s of b.spentBefore) ids.add(s.cast_ref);
    return ids;
  }
  const d = model.deaths.find((x) => x.ref === ref);
  if (d) {
    ids.add(d.id);
    for (const c of model.cooldowns) {
      if (c.recipient === d.player || (c.group === "personal" && c.caster === d.player)) ids.add(c.id);
    }
    const win = windowOfDeath(model.windows, d);
    if (win) ids.add(win.id);
    clustersIn(d.tMs - WINDOW_DEATH_MS, d.tMs);
    return ids;
  }
  const c = model.cooldowns.find((x) => x.ref === ref);
  if (c) {
    ids.add(c.id);
    for (const x of model.windows) {
      if (activeAt(c, x.tMs) || x.spentBefore.some((s) => s.cast_ref === c.ref)) ids.add(x.id);
    }
    for (const x of model.burns) {
      if (x.used.some((u) => u.cast_ref === c.ref) || x.spentBefore.some((s) => s.cast_ref === c.ref)) ids.add(x.id);
    }
    clustersIn(c.tMs, c.endMs);
    return ids;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Keyboard
// ---------------------------------------------------------------------------

/** The index of the first marker whose ref is `ref`, or -1. */
export function indexOfRef(ordered: readonly Marker[], ref: string | null): number {
  return ref ? ordered.findIndex((m) => m.ref === ref) : -1;
}

export type StepKey = "ArrowRight" | "ArrowDown" | "ArrowLeft" | "ArrowUp" | "Home" | "End";

/** Where a stepping key moves from `index` among `count` markers: no wrap, and -1 (nothing focused yet) starts at an end. */
export function stepIndex(count: number, index: number, key: StepKey): number {
  if (count <= 0) return -1;
  switch (key) {
    case "Home":
      return 0;
    case "End":
      return count - 1;
    case "ArrowRight":
    case "ArrowDown":
      return index < 0 ? 0 : Math.min(count - 1, index + 1);
    case "ArrowLeft":
    case "ArrowUp":
      return index < 0 ? count - 1 : Math.max(0, index - 1);
  }
}

export function isStepKey(key: string): key is StepKey {
  return ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"].includes(key);
}
