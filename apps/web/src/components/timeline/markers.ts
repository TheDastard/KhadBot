// apps/web/src/components/timeline/markers.ts
//
// What the timeline's markers are: a type per lane, the model that holds them, which channel a marker belongs to and
// the order the rows keep. marker-build.ts builds the model from the timeline payload, marker-packing.ts packs it into
// rows, and marker-links.ts says what a view draws and what a selection links. Pure; nothing here draws.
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
// Windows, deaths and burn windows carry the availability lists from the payload (ready and not used, held, spent
// before): the counts drawn count only the findings, never the `prompt` items, which are questions. A burn window's
// label says its held count, as questions ("2 to check") through an optimal window.

import { DEFAULT_ORDER, type ChannelId } from "./channels";
import type { PullTimelineData } from "./queries";
import type { SeriesModel } from "./series";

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
export interface SpanLabel {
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

// ---------------------------------------------------------------------------
// Channels and order
// ---------------------------------------------------------------------------

/** A marker's channel; personals belong to no channel. */
export type MarkerChannel = ChannelId | "personals";

export const CHANNEL_OF_GROUP: Record<CastGroup, MarkerChannel> = {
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
export function rankOf(channels: readonly ChannelId[]): Rank {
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
