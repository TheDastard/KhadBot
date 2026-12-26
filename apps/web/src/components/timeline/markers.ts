// apps/web/src/components/timeline/markers.ts
//
// The timeline's markers, built from the timeline payload: one flat list of every marker in time order, the mechanic
// rows, the cast lanes by channel, which markers a view draws (the order the arrow keys and the "Markers as a list"
// disclosure follow, across rows), and which markers a selection links to. Pure functions; nothing here draws.
//
// Every marker belongs to one channel (channels.ts; `channelOf`): mechanics (a marker per cluster and per failure
// outside clusters, `loose`; the channel draws the failing ones, mechanics-channel.ts lays it out), deaths (stacked
// into rows where they crowd), damage windows and burn windows (spans, packed into rows), raid defensives (defensive,
// `target: raid`; while the Healer cooldowns channel is on, those by known healers move to its lanes, healer-lanes.ts),
// externals (defensive, `target: external`, and battle rezzes), raid buffs & Power Infusion
// (offensive casts with `target: raid`, also shaded across every row, and those with `target: external`), offensives
// (every other offensive cast: a density strip, or one row per caster), utility (every other utility or defensive
// cast) and dispels (each dispel, packed like a cast lane). Personals (defensive, `target: personal`) are no channel:
// one row per player, shown on demand. The damage taken vs healing channel draws no markers: its numbers are the
// model's `series` (series.ts).
//
// Packing: every packed row (the cast lanes, the window rows) packs on what it draws, the block or its label,
// whichever reaches further, plus a small gap (`PACK_GAP_PX`), measured at the narrowest track (`TRACK_MIN_PX`) for
// the current zoom. A cast lane grows to `MAX_CAST_ROWS`; a cast that would need another row is not drawn (row -1):
// the lane counts it in `hidden` ("+N more · zoom in") and the marker list names it. Dispels pack the same way, each
// on its tail back to when the debuff landed and its icon at the dispel. Windows and burn windows are
// spans from their first hit to their last (`tMs` to `endMs`; a one-hit window is a hairline); a label sits inside its
// block when it fits, after it otherwise (before it where it would run past the pull's end), and names the window on
// its first occurrence, numbering the rest. `zoomModel` packs everything again for a track zoomed in (the chart's
// wheel zoom), on copies of the markers it changes.
//
// Windows, deaths and burn windows carry the availability lists from the payload (ready and not used, held, spent
// before): the counts drawn count only the findings, never the `prompt` items, which are questions. A burn window's
// label says its held count, as questions ("2 to check") through an optimal window.
//
// Each cast in the payload is one use: the API drops the second row WarcraftLogs logs for some casts on another player
// (Power Infusion, on the target and then on the caster), so nothing here merges casts.

import { heldText, STAKES_TEXT } from "@/components/shared/availability";
import { formatClock, formatClockTenths } from "@/lib/format";
import { parseRef } from "@/lib/refs";

import { DEFAULT_ORDER, type ChannelId } from "./channels";
import type { PullTimelineData } from "./queries";
import { buildSeries, type SeriesModel } from "./series";
import { buildTankRows, type DefensiveRow, type HitRow, type TankRow } from "./tank-lanes";

export type Lane = "mechanic" | "death" | "window" | "cooldown" | "burn" | "dispel" | "hold" | "hit";

/**
 * Which kind of cast a cast is, from its file's category and target: `band` (raid-wide offensive, Bloodlust and its
 * kin), `buff` (offensive cast on another player, Power Infusion), and the rest by name. `healer` is a `raid` cast in
 * the Healer cooldowns lanes (healer-lanes.ts).
 */
export type CastGroup = "band" | "buff" | "raid" | "healer" | "external" | "rez" | "offensive" | "personal" | "utility";

/** Where a span's label sits: inside its block, after it, or before it where after would run past the pull's end. */
export type LabelSide = "inside" | "after" | "before";

/** What a cast met, said after its bar in a lane that is given it (healer-lanes.ts, `raidLanes`). */
export interface LaneNote {
  /** In a few words ("up for #3", "between windows"), or null when there is nothing to say. */
  text: string | null;
  /** Whether it was up as a damage window hit: the one thing a lane colours. */
  up: boolean;
  /** What the tooltip adds, a line each. */
  more: readonly string[];
}

interface MarkerBase {
  /** Unique within the timeline (a mechanic's ref is shared by its clusters). */
  id: string;
  lane: Lane;
  tMs: number;
  /** The end of a span (a mechanic cluster, a window's last hit, a cast's effect); equal to `tMs` for a point. */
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
  /**
   * This cluster's place among its mechanic's clusters on the pull (1-based), and how many there are; 0 for a failure
   * outside every cluster (`loose`), which selects the mechanic at its `failureN` instead.
   */
  clusterN: number;
  clusterOf: number;
  /** A failure outside clusters' number among its mechanic's (1-based, its `failure_rows` row); 0 for a cluster. */
  failureN: number;
  /** The players charged with the cluster's failures, sorted, each once (the payload's `failed_players`). */
  failedPlayers: string[];
  /**
   * A failure that is no hit (an aura, stack or cast failure) and belongs to no cluster: who it is charged to (null
   * when the rule charges no one) and the debuff's carrier. Null for a cluster.
   */
  loose: { player: string | null; target: string | null } | null;
  /**
   * On a cluster of a `per_cluster` mechanic, where the player charged (`failedPlayers`) was at its first hit; null
   * elsewhere, and on a failure outside clusters.
   */
  blameState: PullTimelineData["mechanics"][number]["blame_state"];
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
/** The deaths after the wipe cutoff, which the death lane can fold into one marker. */
export interface WipeFold {
  startMs: number;
  endMs: number;
  count: number;
  /** Whether this model draws them folded: their deaths are not drawn (row -1) and the lane packs the rest. */
  folded: boolean;
}
export interface CooldownMark extends MarkerBase {
  lane: "cooldown";
  group: CastGroup;
  spellId: number;
  spell: string;
  caster: string;
  /** The caster's role; null when nothing in the pull shows it. */
  casterRole: "tank" | "healer" | "damage" | null;
  category: "defensive" | "offensive" | "utility";
  /** Whether the payload knew when the effect ended; without it `endMs` is `tMs` and the marker has no tail. */
  hasEnd: boolean;
  /** The player an external, a buff or a battle rez landed on. */
  recipient: string | null;
  /** A partial lust's players: a raid-wide buff that reached under half the raid (the payload's `reached`). */
  reached: number | null;
  /**
   * The row within its lane: packed for the cast lanes (-1: past `MAX_CAST_ROWS`, not drawn); the caster's for
   * offensive casts; 0 in a player's personal row.
   */
  row: number;
  /**
   * Whether its text (`castText`) is drawn after the icon: only when it ends before the next cast in its row and before
   * the pull's end at the narrowest track (`fitLabels`). Otherwise the icon stands alone and the tooltip names it.
   */
  showText: boolean;
  /** What it met, in a lane that says so; the lane's label then names the spell and this is its text. */
  note?: LaneNote & { side: "after" | "before" };
  useN: number;
  useOf: number;
  /** A copy drawn in the Tanks channel, under the player it protected (tank-lanes.ts). */
  inTanks?: boolean;
}

/** What a window or burn window row draws for one occurrence besides its block. */
interface SpanLabel {
  /** The row within its channel, packed on the block or the label. */
  row: number;
  /** The label: the status and, on the window's first occurrence, its name, then the occurrence number. */
  text: string;
  /** A muted tail after the text ("· 2 ready", "· 1 held"), or "". */
  suffix: string;
  labelSide: LabelSide;
}

export interface WindowMark extends MarkerBase, SpanLabel {
  lane: "window";
  windowId: string;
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
export interface BurnMark extends MarkerBase, SpanLabel {
  lane: "burn";
  burnId: string;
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

/**
 * A dispel: its spell's icon at the dispel, a tail back to when the debuff was applied (none when the log has no
 * application). `ref` is the event ref of the dispel's own log row, so selecting one opens that event.
 */
export interface DispelMark extends MarkerBase {
  lane: "dispel";
  /** When the debuff was applied to the player, or null when the log has no application; `endMs` is the dispel. */
  appliedMs: number | null;
  auraId: number;
  aura: string;
  player: string;
  dispeller: string | null;
  spellId: number;
  spell: string;
  /** The row within the Dispels channel (-1: past `MAX_CAST_ROWS`, not drawn). */
  row: number;
}

/** A stretch in which a player held a boss: a span of the Tanks channel's band. */
export interface HoldMark extends MarkerBase {
  lane: "hold";
  npc: string;
  player: string;
  swings: number;
  /** Whether a swing or a taunt began it. */
  start: "melee" | "taunt";
  /** The holder's place by swings, for its colour. */
  tone: number;
}

/** A tank swap mechanic landing on a player, in a slice that shows them (tank-lanes.ts). */
export interface HitMark extends MarkerBase {
  lane: "hit";
  name: string;
  player: string;
  stacks: number;
  past: boolean;
  /** The defensives running as it landed, by name. */
  up: readonly string[];
  tone: number;
}

export type Marker =
  | MechanicMark
  | DeathMark
  | CooldownMark
  | WindowMark
  | BurnMark
  | DispelMark
  | HoldMark
  | HitMark;

type WindowIn = PullTimelineData["windows"][number];
type BurnIn = PullTimelineData["burns"][number];
export type PlayerReady = WindowIn["ready_unused"][number];
export type Spent = WindowIn["spent_before"][number];
export type Used = BurnIn["offensives_used"][number];
export type PersonalReady = PullTimelineData["deaths"][number]["personals_ready"][number];
export type DispelIn = PullTimelineData["dispels"][number];

export interface MechanicRow {
  mechanicId: string;
  name: string;
  /** Its clusters' failures plus its failures outside clusters. */
  failures: number;
  /** Its clusters, in time order. */
  marks: MechanicMark[];
  /** Its failures outside clusters (`loose`), in time order. */
  loose: MechanicMark[];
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

/** The channels drawn as a packed cast lane. */
export type CastChannel = "raid-defensives" | "externals" | "raid-buffs" | "utility";
export const CAST_CHANNELS: readonly CastChannel[] = ["raid-defensives", "externals", "raid-buffs", "utility"];

/** A packed cast lane: its casts in time order (row -1 for one not drawn), how many rows it needs and how many it hides. */
export interface CastLane {
  marks: CooldownMark[];
  rows: number;
  hidden: number;
}

/** One player's casts of one cooldown, in time order; each cast's `row` is its lane's index. */
export interface CasterLane {
  key: string;
  caster: string;
  spell: string;
  marks: CooldownMark[];
  /** The label names the spell too, each cast says what it met, and the lane's end how often it was cast. */
  noted?: boolean;
  /** It is the focus player's. */
  focus?: boolean;
}

export interface TimelineModel {
  /** Every marker in time order, drawn or not. */
  ordered: Marker[];
  rows: MechanicRow[];
  deaths: DeathMark[];
  /** How many rows the death lane needs (at least 1, at most `MAX_DEATH_ROWS`). */
  deathRows: number;
  /**
   * The wipe: the deaths after the wipe cutoff, when there are at least `MIN_WIPE_FOLD` of them; null on a kill or
   * a wipe with fewer. Folded (`foldWipe`), they are drawn as one marker and their deaths get row -1.
   */
  wipe: WipeFold | null;
  /** Damage-window occurrences in time order, and the rows their blocks and labels pack into. */
  windows: WindowMark[];
  windowRows: number;
  /** Burn-window occurrences in time order, and their rows. */
  burns: BurnMark[];
  burnRows: number;
  /** Every cast, in time order. */
  cooldowns: CooldownMark[];
  /** Each boss's band of holders; and, in a slice that asks (tank-lanes.ts), the swap hits and holders' defensives. */
  tanks: TankRow[];
  tankHits: HitRow[];
  tankDefensives: DefensiveRow[];
  /** Raid-wide offensive casts (Bloodlust and its kin), shaded across every row; the same marks as in the raid buffs lane. */
  bands: CooldownMark[];
  /** The packed cast lanes, by channel. */
  lanes: Record<CastChannel, CastLane>;
  /** The Healer cooldowns lanes; empty until `splitHealers`, or `raidLanes` for a slice, fills them. */
  healers: CasterLane[];
  offensive: CooldownMark[];
  /** The casters with offensive casts, by name; an offensive cast's `row` is its caster's index here. */
  offensiveCasters: string[];
  density: OffensiveDensity;
  /** Each player's personal casts, by player name (sorted). */
  personals: Map<string, CooldownMark[]>;
  /** The pull's dispels in time order, packed into rows like a cast lane; how many rows, and how many hidden. */
  dispels: DispelMark[];
  dispelRows: number;
  dispelHidden: number;
  /** Raid damage taken and healing per second, and their 5 s means (the damage taken vs healing channel). */
  series: SeriesModel;
}

/** Who a failure outside clusters is charged to: "by <player>", "on <target>" when it charges no one, or "". */
export function looseText(f: { player?: string | null; target?: string | null }): string {
  return f.player ? `by ${f.player}` : f.target ? `on ${f.target}` : "";
}

/** "1 personal", "2 personals". */
export function countText(n: number, noun: string): string {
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

// ---------------------------------------------------------------------------
// Channels and order
// ---------------------------------------------------------------------------

/** A marker's channel; personals belong to no channel. */
export type MarkerChannel = ChannelId | "personals";

const CHANNEL_OF_GROUP: Record<CastGroup, MarkerChannel> = {
  band: "raid-buffs",
  buff: "raid-buffs",
  raid: "raid-defensives",
  healer: "healer-cooldowns",
  external: "externals",
  rez: "externals",
  offensive: "offensives",
  personal: "personals",
  utility: "utility",
};

/** The channel a marker is drawn in. */
export function channelOf(m: Marker): MarkerChannel {
  switch (m.lane) {
    case "mechanic":
      return "mechanics";
    case "death":
      return "deaths";
    case "window":
      return "damage-windows";
    case "burn":
      return "burn-windows";
    case "dispel":
      return "dispels";
    case "hold":
    case "hit":
      return "tanks";
    case "cooldown":
      return m.inTanks ? "tanks" : CHANNEL_OF_GROUP[m.group];
  }
}

type Rank = ReadonlyMap<MarkerChannel, number>;

/** Each channel's place in a row order; channels left out and personals come after. */
function rankOf(channels: readonly ChannelId[]): Rank {
  return new Map(channels.map((id, i) => [id, i]));
}

const DEFAULT_RANK = rankOf(DEFAULT_ORDER);

function rankIn(rank: Rank, m: Marker): number {
  return rank.get(channelOf(m)) ?? rank.size;
}

/** Time, then the channel's place among the rows (the default order unless given), then id. */
export function compareMarkers(a: Marker, b: Marker, rank: Rank = DEFAULT_RANK): number {
  return a.tMs - b.tMs || rankIn(rank, a) - rankIn(rank, b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** Markers in the order the arrow keys follow: time, then row order (the default channel order), then id. */
export function orderMarkers<T extends Marker>(markers: readonly T[]): T[] {
  return [...markers].sort((a, b) => compareMarkers(a, b));
}

// ---------------------------------------------------------------------------
// Packing
// ---------------------------------------------------------------------------

/**
 * Which row each item (given in order of start) sits in: the first row whose last item ended by this one's start.
 * Past `maxRows`, `share` puts an item in the row whose last item ended first, the row it overlaps least; `hide`
 * gives it -1, not drawn.
 */
export function packRows(
  items: ReadonlyArray<{ start: number; end: number }>,
  maxRows: number,
  overflow: "share" | "hide" = "share",
): number[] {
  const last: number[] = [];
  return items.map(({ start, end }) => {
    let row = last.findIndex((prev) => prev <= start);
    if (row < 0) {
      if (last.length < maxRows) row = last.length;
      else if (overflow === "hide") return -1;
      else row = last.indexOf(Math.min(...last));
    }
    last[row] = end;
    return row;
  });
}

/** `packRows` for items in any order: packed in order of start, rows returned in the order given. */
export function packByStart(
  items: ReadonlyArray<{ start: number; end: number }>,
  maxRows: number,
  overflow: "share" | "hide" = "share",
): number[] {
  const order = items.map((_, i) => i).sort((a, b) => items[a]!.start - items[b]!.start || a - b);
  const rows = packRows(
    order.map((i) => items[i]!),
    maxRows,
    overflow,
  );
  const out = new Array<number>(items.length);
  order.forEach((i, k) => (out[i] = rows[k]!));
  return out;
}

/** How many rows a packing uses: at least 1; hidden items (-1) take none. */
export function rowCount(rows: readonly number[]): number {
  return Math.max(1, ...rows.map((r) => r + 1));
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
 * The track is at least 600 px (the chart's 760 px minimum less the row labels). Widths in px become fractions of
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
/** The fewest deaths after the wipe cutoff that fold into one wipe marker; a lone one stays a death. */
export const MIN_WIPE_FOLD = 2;

/** The wipe the deaths (in time order) end in, unfolded: those after the cutoff, if there are enough to fold. */
export function wipeOf(deaths: readonly DeathMark[]): WipeFold | null {
  const after = deaths.filter((d) => d.afterCutoff);
  if (after.length < MIN_WIPE_FOLD) return null;
  return { startMs: after[0]!.tMs, endMs: after[after.length - 1]!.tMs, count: after.length, folded: false };
}

/**
 * The model with its wipe folded: the deaths after the cutoff get row -1 (not drawn; the marker list still names
 * them) and the death lane packs the others alone, for a track zoomed `zoom` times. Unchanged without a wipe.
 */
export function foldWipe(model: TimelineModel, durationMs: number, zoom = 1): TimelineModel {
  if (!model.wipe || model.wipe.folded) return model;
  const kept = model.deaths.filter((d) => !d.afterCutoff);
  const rowOf = assignDeathRows(
    kept.map((d) => d.tMs),
    (durationMs * DEATH_GAP_FRACTION) / Math.max(1, zoom),
    MAX_DEATH_ROWS,
  );
  const rows = new Map(kept.map((d, i) => [d.id, rowOf[i]!]));
  const copies = new Map<string, DeathMark>(model.deaths.map((d) => [d.id, { ...d, row: rows.get(d.id) ?? -1 }]));
  return {
    ...model,
    ordered: model.ordered.map((m) => copies.get(m.id) ?? m),
    deaths: model.deaths.map((d) => copies.get(d.id)!),
    deathRows: rowCount(rowOf),
    wipe: { ...model.wipe, folded: true },
  };
}
/** The most rows a cast lane grows to; casts past it are not drawn ("+N more · zoom in"). */
export const MAX_CAST_ROWS = 4;
/** A cast's icon, px. */
export const CAST_ICON_PX = 20;
/** The narrowest a window's block is drawn (a one-hit window), px. */
export const HAIRLINE_PX = 2;
/** The space kept after anything drawn in a packed row before the next item may start, px. */
export const PACK_GAP_PX = 4;
/** The gap between a block and a label set after or before it, px. */
export const LABEL_GAP_PX = 4;
/** A label's width per character and its padding, px (11 px text). */
const LABEL_CHAR_PX = 6.2;
const LABEL_PAD_PX = 10;

/** A label's drawn width, px, estimated from its length. */
export function labelPx(text: string): number {
  return LABEL_PAD_PX + text.length * LABEL_CHAR_PX;
}

/**
 * What a span (a window's block from its first hit to its last, and its label) covers, ms, at the narrowest track
 * zoomed `zoom` times: the block (at least `HAIRLINE_PX`) with the label inside when it fits, after it when it
 * doesn't, and before it when after would run past the pull's end.
 */
export function spanExtent(
  startMs: number,
  endMs: number,
  text: string,
  durationMs: number,
  zoom = 1,
): { side: LabelSide; start: number; end: number } {
  const perPx = msPerPx(durationMs, zoom);
  const blockEnd = Math.max(endMs, startMs + HAIRLINE_PX * perPx);
  const label = labelPx(text) * perPx;
  if (label <= blockEnd - startMs) return { side: "inside", start: startMs, end: blockEnd };
  const gap = LABEL_GAP_PX * perPx;
  if (blockEnd + gap + label <= durationMs || startMs - gap - label < 0)
    return { side: "after", start: startMs, end: blockEnd + gap + label };
  return { side: "before", start: startMs - gap - label, end: blockEnd };
}

/** A span's whole label, as drawn and measured. */
export function spanText(m: Pick<SpanLabel, "text" | "suffix">): string {
  return m.suffix ? `${m.text} ${m.suffix}` : m.text;
}

/** How a window's name ends when defensives were ready and not used on it. */
const readyWords = (ready: number) => (ready ? `, ${ready} ready` : "");

/**
 * The model with its windows saying nothing of what was ready, on copies: for a page with its own count of raid
 * cooldowns, which this one, of externals too, would contradict.
 */
export function withoutReady(model: TimelineModel, durationMs: number, zoom = 1): TimelineModel {
  const windows = model.windows.map((m): WindowMark => {
    const said = readyWords(m.readyUnused.length).length;
    const cut = (text: string) => text.slice(0, text.length - said);
    return { ...m, readyUnused: [], suffix: "", label: cut(m.label), listText: cut(m.listText) };
  });
  const copies = new Map<string, Marker>(windows.map((m) => [m.id, m]));
  return { ...model, windows, windowRows: packSpans(windows, durationMs, zoom), ordered: model.ordered.map((m) => copies.get(m.id) ?? m) };
}

/** Packs window or burn-window spans into rows on block-or-label; sets each one's row and label side. */
function packSpans(marks: Array<WindowMark | BurnMark>, durationMs: number, zoom = 1): number {
  const gap = PACK_GAP_PX * msPerPx(durationMs, zoom);
  const extents = marks.map((m) => spanExtent(m.tMs, m.endMs, spanText(m), durationMs, zoom));
  const rows = packByStart(
    extents.map((e) => ({ start: e.start, end: e.end + gap })),
    Infinity,
  );
  marks.forEach((m, i) => {
    m.row = rows[i]!;
    m.labelSide = extents[i]!.side;
  });
  return rowCount(rows);
}

/**
 * The text drawn after a cast's icon: the spell for a personal or in a healer's lane (the row names the player), the
 * caster for a raid defensive, and the caster and recipient for a cast on another player.
 */
export function castText(c: Pick<CooldownMark, "group" | "caster" | "recipient" | "spell">): string {
  if (c.group === "personal" || c.group === "healer") return c.spell;
  const onOther = c.group === "external" || c.group === "rez" || c.group === "buff" || c.group === "utility";
  return onOther && c.recipient && c.recipient !== c.caster ? `${c.caster} → ${c.recipient}` : c.caster;
}

/** A raid-wide buff's name on its band, with how many players it reached when that was only a few. */
export function bandText(c: Pick<CooldownMark, "spell" | "reached">): string {
  return c.reached ? `${c.spell} · ${countText(c.reached, "player")}` : c.spell;
}

/**
 * Where a packed cast's drawing ends, ms: the icon, tail and label after them; for a raid-wide buff, its band or its
 * name drawn on it, whichever is longer.
 */
export function castExtentEnd(c: CooldownMark, durationMs: number, zoom = 1): number {
  const perPx = msPerPx(durationMs, zoom);
  if (c.group === "band") return c.tMs + Math.max(c.endMs - c.tMs, labelPx(bandText(c)) * perPx);
  const tail = Math.max(c.endMs, c.tMs + CAST_ICON_PX * perPx);
  return tail + labelPx(castText(c)) * perPx;
}

// ---------------------------------------------------------------------------
// Casts
// ---------------------------------------------------------------------------

type CastIn = PullTimelineData["cooldowns"][number];

/** A cast's group, from its file's category and target, and its role for utilities. */
export function castGroup(c: Pick<CastIn, "category" | "target" | "role">): CastGroup {
  if (c.category === "offensive") return c.target === "raid" ? "band" : c.target === "external" ? "buff" : "offensive";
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
  const reached = c.reached ?? null;
  const spell = bandText({ spell: c.spell, reached });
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
    casterRole: c.caster_role ?? null,
    category: c.category,
    recipient: c.recipient,
    reached,
    row: 0,
    showText: true,
    useN,
    useOf,
    label: `${spell}, ${who}, ${formatClockTenths(c.t_ms)}${until}`,
    listText: `${spell}, ${on ? `${c.caster} → ${c.recipient}` : c.caster}`,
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

/** Packs one cast lane (casts in time order) on icon, tail and label, up to `MAX_CAST_ROWS`; the rest are hidden. */
export function packLane(marks: CooldownMark[], durationMs: number, zoom = 1): CastLane {
  const gap = PACK_GAP_PX * msPerPx(durationMs, zoom);
  const rows = packRows(
    marks.map((m) => ({ start: m.tMs, end: castExtentEnd(m, durationMs, zoom) + gap })),
    MAX_CAST_ROWS,
    "hide",
  );
  marks.forEach((m, i) => (m.row = rows[i]!));
  fitLabels(
    marks.filter((m) => m.row >= 0),
    durationMs,
    zoom,
  );
  return { marks, rows: rowCount(rows), hidden: rows.filter((r) => r < 0).length };
}

function mapLanes(lanes: Record<CastChannel, CastLane>, f: (lane: CastLane) => CastLane): Record<CastChannel, CastLane> {
  return Object.fromEntries(CAST_CHANNELS.map((id) => [id, f(lanes[id])])) as Record<CastChannel, CastLane>;
}

/** The density strip's slices: 120 across the pull, more when zoomed so a slice stays about 5 px wide. */
export function densityBins(zoom = 1): number {
  return Math.min(MAX_DENSITY_BINS, Math.round(120 * Math.max(1, zoom)));
}
const MAX_DENSITY_BINS = 4_800;

// ---------------------------------------------------------------------------
// Dispels
// ---------------------------------------------------------------------------

/** How long a debuff was on before its dispel, s; null without an application. */
export function dispelWaitS(d: Pick<DispelMark, "appliedMs" | "tMs">): number | null {
  return d.appliedMs === null ? null : (d.tMs - d.appliedMs) / 1000;
}

/** "Venom on Aaa for 2.0 s, removed by Bbb (Cleanse) · 1:00": the tooltip's line, and the marker's name. */
export function dispelText(d: Pick<DispelMark, "aura" | "player" | "dispeller" | "spell" | "appliedMs" | "tMs">): string {
  const wait = dispelWaitS(d);
  const by = d.dispeller ? `removed by ${d.dispeller} (${d.spell})` : `removed (${d.spell})`;
  return `${d.aura} on ${d.player}${wait === null ? "" : ` for ${wait.toFixed(1)} s`}, ${by} · ${formatClock(d.tMs)}`;
}

function dispelMark(d: DispelIn, i: number): DispelMark {
  // A debuff applied after its dispel can't be: the tail is dropped rather than drawn backwards.
  const appliedMs = d.applied_ms !== null && d.applied_ms <= d.t_ms ? d.applied_ms : null;
  const aura = d.aura ?? `Spell ${d.aura_id}`;
  const spell = d.spell ?? `Spell ${d.spell_id}`;
  const base = { aura, player: d.player, dispeller: d.dispeller, spell, appliedMs, tMs: d.t_ms };
  return {
    ...base,
    id: `dispel:${d.t_ms}:${d.aura_id}:${d.player}:${i}`,
    lane: "dispel",
    endMs: d.t_ms,
    ref: d.event_ref,
    auraId: d.aura_id,
    spellId: d.spell_id,
    row: 0,
    label: `Dispel, ${dispelText(base)}`,
    listText: `${spell}: ${aura} removed from ${d.player}${d.dispeller ? ` by ${d.dispeller}` : ""}`,
  };
}

/** Where a dispel's drawing starts and ends, ms: from its tail's start (the application) to the end of its icon. */
export function dispelExtent(d: DispelMark, durationMs: number, zoom = 1): { start: number; end: number } {
  return { start: d.appliedMs ?? d.tMs, end: d.tMs + CAST_ICON_PX * msPerPx(durationMs, zoom) };
}

/** Packs the dispels (in time order) on tail and icon, up to `MAX_CAST_ROWS`; the rest get row -1, not drawn. */
export function packDispels(marks: DispelMark[], durationMs: number, zoom = 1): { rows: number; hidden: number } {
  const gap = PACK_GAP_PX * msPerPx(durationMs, zoom);
  const rows = packByStart(
    marks.map((m) => {
      const e = dispelExtent(m, durationMs, zoom);
      return { start: e.start, end: e.end + gap };
    }),
    MAX_CAST_ROWS,
    "hide",
  );
  marks.forEach((m, i) => (m.row = rows[i]!));
  return { rows: rowCount(rows), hidden: rows.filter((r) => r < 0).length };
}

// ---------------------------------------------------------------------------
// The model
// ---------------------------------------------------------------------------

const models = new WeakMap<PullTimelineData, TimelineModel>();

/** A timeline response's model, built once per response and shared by everything that reads it. */
export function timelineModel(timeline: PullTimelineData): TimelineModel {
  const built = models.get(timeline) ?? buildTimeline(timeline);
  models.set(timeline, built);
  return built;
}

export function buildTimeline(timeline: PullTimelineData): TimelineModel {
  const durationMs = timeline.duration_ms;
  const rowsById = new Map<string, MechanicRow>();
  for (const m of timeline.mechanics) {
    const name = m.name ?? humanize(m.mechanic_id);
    const row = rowsById.get(m.mechanic_id) ?? { mechanicId: m.mechanic_id, name, failures: 0, marks: [], loose: [] };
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
      failureN: 0,
      failedPlayers: m.failed_players,
      loose: null,
      blameState: m.blame_state,
      label: `${name}, ${formatClockTenths(m.t_ms)}, ${failures}`,
      listText: `${name} cluster, ${failures}`,
    });
    rowsById.set(m.mechanic_id, row);
  }
  timeline.failures.forEach((f, i) => {
    const row = rowsById.get(f.mechanic_id) ?? {
      mechanicId: f.mechanic_id,
      name: humanize(f.mechanic_id),
      failures: 0,
      marks: [],
      loose: [],
    };
    row.failures += 1;
    const who = looseText(f);
    row.loose.push({
      id: `${f.ref}!${f.t_ms}!${i}`,
      lane: "mechanic",
      tMs: f.t_ms,
      endMs: f.t_ms,
      ref: f.ref,
      mechanicId: f.mechanic_id,
      name: row.name,
      failures: 1,
      hits: 0,
      clusterN: 0,
      clusterOf: 0,
      failureN: f.failure,
      failedPlayers: f.player ? [f.player] : [],
      loose: { player: f.player ?? null, target: f.target ?? null },
      blameState: null,
      // "1" as the badge draws it: a button's name holds its visible text.
      label: `${row.name}, ${formatClockTenths(f.t_ms)}, 1 failure${who ? ` ${who}` : ""}`,
      listText: `${row.name} failure${who ? ` ${who}` : ""}`,
    });
    rowsById.set(f.mechanic_id, row);
  });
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
    row.loose = orderMarkers(row.loose);
    for (const mark of row.loose) mark.clusterOf = row.marks.length;
  }

  const deathsInTime = [...timeline.deaths].sort((a, b) => a.t_ms - b.t_ms || a.ref.localeCompare(b.ref));
  const deathRowOf = assignDeathRows(
    deathsInTime.map((d) => d.t_ms),
    durationMs * DEATH_GAP_FRACTION,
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
  const deathRows = rowCount(deathRowOf);
  const wipe = wipeOf(deaths);

  const inTime = [...timeline.cooldowns].sort((a, b) => a.t_ms - b.t_ms || a.ref.localeCompare(b.ref));
  const uses = new Map<number, number>();
  for (const c of inTime) uses.set(c.spell_id, (uses.get(c.spell_id) ?? 0) + 1);
  const seen = new Map<number, number>();
  const cooldowns = inTime.map((c) => {
    const useN = (seen.get(c.spell_id) ?? 0) + 1;
    seen.set(c.spell_id, useN);
    return castMark(c, castGroup(c), useN, uses.get(c.spell_id) ?? useN);
  });
  const lanes = Object.fromEntries(
    CAST_CHANNELS.map((id) => [
      id,
      packLane(
        cooldowns.filter((c) => CHANNEL_OF_GROUP[c.group] === id),
        durationMs,
      ),
    ]),
  ) as Record<CastChannel, CastLane>;

  const offensive = cooldowns.filter((c) => c.group === "offensive");
  const offensiveCasters = [...new Set(offensive.map((c) => c.caster))].sort((a, b) => a.localeCompare(b));
  offensive.forEach((c) => (c.row = offensiveCasters.indexOf(c.caster)));
  const personals = new Map<string, CooldownMark[]>();
  for (const c of cooldowns.filter((x) => x.group === "personal").sort((a, b) => a.caster.localeCompare(b.caster))) {
    personals.set(c.caster, [...(personals.get(c.caster) ?? []), c]);
  }
  for (const list of personals.values()) {
    list.sort((a, b) => a.tMs - b.tMs);
    fitLabels(list, durationMs); // one row per player: every cast is in row 0
  }

  const firstWindow = new Set<string>();
  const windows: WindowMark[] = [...timeline.windows]
    .sort((a, b) => a.t_ms - b.t_ms || a.ref.localeCompare(b.ref))
    .map((w) => {
      const name = w.name ?? humanize(w.window_id);
      const first = !firstWindow.has(w.window_id);
      firstWindow.add(w.window_id);
      const state = w.covered ? "covered" : "missed";
      const ready = w.ready_unused.length;
      const endMs = Math.max(w.end_ms, w.t_ms);
      const until = endMs > w.t_ms ? ` to ${formatClockTenths(endMs)}` : "";
      return {
        id: w.ref,
        lane: "window",
        tMs: w.t_ms,
        endMs,
        ref: w.ref,
        windowId: w.window_id,
        name,
        short: abbreviate(name),
        occurrence: w.occurrence,
        covered: w.covered,
        defensiveActive: w.defensive_cooldowns_active,
        late: w.defensive_cooldowns_late.map((l) => ({ spellId: l.spell_id, lateMs: l.late_ms })),
        readyUnused: w.ready_unused,
        spentBefore: w.spent_before,
        row: 0,
        text: `${w.covered ? "✓" : "✗"} ${first ? `${name} ` : ""}${w.occurrence}`,
        suffix: ready ? `· ${ready} ready` : "",
        labelSide: "inside",
        label: `${name} ${w.occurrence}, ${formatClockTenths(w.t_ms)}${until}, ${state}${readyWords(ready)}`,
        listText: `${name} ${w.occurrence}, ${state}${readyWords(ready)}`,
      };
    });
  const windowRows = packSpans(windows, durationMs);

  const firstBurn = new Set<string>();
  const burns: BurnMark[] = [...timeline.burns]
    .sort((a, b) => a.start_ms - b.start_ms || a.ref.localeCompare(b.ref))
    .map((b) => {
      const name = b.name ?? humanize(b.burn_id);
      const first = !firstBurn.has(b.burn_id);
      firstBurn.add(b.burn_id);
      const held = `${STAKES_TEXT[b.stakes].toLowerCase()}, ${heldText(b.stakes, b.held.length)}`;
      return {
        id: b.ref,
        lane: "burn",
        tMs: b.start_ms,
        endMs: Math.max(b.end_ms, b.start_ms),
        ref: b.ref,
        burnId: b.burn_id,
        name,
        short: abbreviate(name),
        occurrence: b.occurrence,
        stakes: b.stakes,
        used: b.offensives_used,
        held: b.held,
        spentBefore: b.spent_before,
        row: 0,
        text: `${first ? `${name} ` : ""}${b.occurrence}`,
        suffix: `· ${heldText(b.stakes, b.held.length)}`,
        labelSide: "inside",
        label: `${name} ${b.occurrence}, ${formatClockTenths(b.start_ms)} to ${formatClockTenths(b.end_ms)}, ${held}`,
        listText: `${name} ${b.occurrence}, ${held}`,
      };
    });
  const burnRows = packSpans(burns, durationMs);

  const dispels = [...timeline.dispels]
    .sort((a, b) => a.t_ms - b.t_ms || a.player.localeCompare(b.player) || a.aura_id - b.aura_id)
    .map(dispelMark);
  const dispelPack = packDispels(dispels, durationMs);

  const tanks = buildTankRows(timeline);
  const ordered = orderMarkers<Marker>([
    ...tanks.flatMap((r) => r.holds),
    ...rows.flatMap((r) => [...r.marks, ...r.loose]),
    ...deaths,
    ...cooldowns,
    ...windows,
    ...burns,
    ...dispels,
  ]);
  return {
    ordered,
    rows,
    deaths,
    deathRows,
    wipe,
    windows,
    windowRows,
    burns,
    burnRows,
    cooldowns,
    tanks,
    tankHits: [],
    tankDefensives: [],
    bands: cooldowns.filter((c) => c.group === "band"),
    lanes,
    healers: [],
    offensive,
    offensiveCasters,
    density: offensiveDensity(offensive, durationMs),
    personals,
    dispels,
    dispelRows: dispelPack.rows,
    dispelHidden: dispelPack.hidden,
    series: buildSeries(timeline.damage_taken_per_s, timeline.healing_per_s),
  };
}

/**
 * The model laid out for a track zoomed `zoom` times: what depends on how much time a pixel is (the death lane's
 * stacking, the cast lanes' and window rows' packing, which casts have room for their text, which side a window's
 * label sits on, the density strip's slices) is worked out again, on copies of the markers it changes, so the model
 * given is never changed. At 1 it returns that model.
 */
export function zoomModel(model: TimelineModel, durationMs: number, zoom: number): TimelineModel {
  if (zoom <= 1) return model;
  const copies = new Map<string, Marker>();
  const copy = <T extends Marker>(m: T): T => {
    const c = { ...m };
    copies.set(m.id, c);
    return c;
  };
  const deaths = model.deaths.map(copy);
  const deathRowOf = assignDeathRows(
    deaths.map((d) => d.tMs),
    (durationMs * DEATH_GAP_FRACTION) / Math.max(1, zoom),
    MAX_DEATH_ROWS,
  );
  deaths.forEach((d, i) => (d.row = deathRowOf[i]!));
  const lanes = mapLanes(model.lanes, (lane) => packLane(lane.marks.map(copy), durationMs, zoom));
  const windows = model.windows.map(copy);
  const windowRows = packSpans(windows, durationMs, zoom);
  const burns = model.burns.map(copy);
  const burnRows = packSpans(burns, durationMs, zoom);
  const dispels = model.dispels.map(copy);
  const dispelPack = packDispels(dispels, durationMs, zoom);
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
    deathRows: rowCount(deathRowOf),
    windows,
    windowRows,
    burns,
    burnRows,
    dispels,
    dispelRows: dispelPack.rows,
    dispelHidden: dispelPack.hidden,
    cooldowns: model.cooldowns.map(swap),
    bands: model.bands.map(swap),
    lanes,
    density: offensiveDensity(model.offensive, durationMs, densityBins(zoom)),
    personals,
  };
}

// ---------------------------------------------------------------------------
// What a view draws
// ---------------------------------------------------------------------------

export interface TimelineView {
  /** The channels drawn, top to bottom (`visibleChannels` in channels.ts). */
  channels: readonly ChannelId[];
  /** Offensive casts one row per caster (true) or as the density strip (false). */
  offensiveByCaster: boolean;
  /** The players whose personal rows are shown. */
  personalPlayers: readonly string[];
}

/** Whether a view draws a marker: its channel is on, and a cast is in a drawn row. */
function drawnIn(m: Marker, on: ReadonlySet<MarkerChannel>, view: TimelineView, shown: ReadonlySet<string>): boolean {
  const channel = channelOf(m);
  if (channel === "personals") return m.lane === "cooldown" && shown.has(m.caster);
  if (!on.has(channel)) return false;
  if (m.lane === "dispel" || m.lane === "death") return m.row >= 0;
  // The Mechanics channel draws a marker for each failing cluster and each failure outside clusters; its other
  // clusters are muted activity, not markers.
  if (m.lane === "mechanic") return m.failures > 0;
  if (m.lane !== "cooldown") return true;
  if (m.group === "offensive") return view.offensiveByCaster;
  return m.row >= 0;
}

/** The markers a view draws, in the order the arrow keys follow: time, then the rows' order top to bottom, then id. */
export function visibleMarkers(model: TimelineModel, view: TimelineView): Marker[] {
  const on = new Set<MarkerChannel>(view.channels);
  const shown = new Set(view.personalPlayers);
  const rank = rankOf(view.channels);
  return model.ordered.filter((m) => drawnIn(m, on, view, shown)).sort((a, b) => compareMarkers(a, b, rank));
}

/** The casts and dispels a view does not draw, in time order, for the marker list. */
export function hiddenMarkers(model: TimelineModel, visible: readonly Marker[]): Array<CooldownMark | DispelMark> {
  const drawn = new Set(visible.map((m) => m.id));
  return orderMarkers<CooldownMark | DispelMark>([
    ...model.cooldowns.filter((c) => !drawn.has(c.id)),
    ...model.dispels.filter((d) => !drawn.has(d.id)),
  ]);
}

/** The deaths a folded wipe doesn't draw, in time order, for the marker list. */
export function foldedDeaths(model: TimelineModel): DeathMark[] {
  return model.deaths.filter((d) => d.row < 0);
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
    const latest = model.cooldowns
      .filter((c) => (c.group === "raid" || c.group === "healer") && c.spellId === spellId && c.tMs <= w.tMs)
      .at(-1);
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
 *   it falls in, and the mechanic clusters and the dispels from that player in the `WINDOW_DEATH_MS` before it.
 * - A cast links the windows whose first hit falls inside its effect, the windows and burn windows it was spent
 *   before or used in, and the mechanic clusters in it.
 */
export function linkedIds(model: TimelineModel, ref: string | null): Set<string> | null {
  if (!ref) return null;
  const ids = new Set<string>();
  const clustersIn = (start: number, end: number) => {
    for (const row of model.rows) {
      for (const m of [...row.marks, ...row.loose]) if (m.tMs <= end && m.endMs >= start) ids.add(m.id);
    }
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
    for (const x of model.dispels) {
      if (x.player === d.player && x.tMs <= d.tMs && x.tMs >= d.tMs - WINDOW_DEATH_MS) ids.add(x.id);
    }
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
/** Where a mechanic marker opens its mechanic: at its cluster, or at its failure outside clusters. */
export type MechanicPlace = { c: number } | { f: number };

export function mechanicPlace(m: MechanicMark): MechanicPlace | undefined {
  if (m.clusterN > 0) return { c: m.clusterN };
  if (m.failureN > 0) return { f: m.failureN };
  return undefined;
}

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
