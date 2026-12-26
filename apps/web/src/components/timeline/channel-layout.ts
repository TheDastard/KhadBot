// apps/web/src/components/timeline/channel-layout.ts
//
// Where the chart's rows go: the reader's channels (channels.ts, `visibleChannels`) top to bottom under the phases,
// each as tall as what it draws on this pull at the current zoom, then the personal rows and the time axis. A channel
// the pull has no data for (no burn windows, no dispels...) is not drawn and the Channels menu says "Not in this pull"
// (`channelNotes`); its place in the settings is kept. Pure functions; the chart and its tests read them.
//
// Heights by channel kind (`ChannelKind`): mechanics, its layout's (mechanics-channel.ts: the strip, and open, a row
// per failing and dispel mechanic, the clean line and the damage sources); deaths, one tall row or a short row per
// stacked row; windows and burns, a row per packed row of spans; healers, a row per healer and spell; casts, a row per
// packed row (at most `MAX_CAST_ROWS`); strip, the density strip or one row per caster; series, one row with a `SERIES_PLOT` px plot
// (shown only when some second has damage taken or healing); dispels, a row per packed row like a cast lane. `pending`
// (damage done) is locked: a later channel gives its kind a height here and a component in channel-rows.tsx.

import { CHANNEL_BY_ID, type ChannelId, type ChannelKind } from "./channels";
import type { ChannelNotes } from "./channels-menu";
import { isHealerCast } from "./healer-lanes";
import { countText, type CastChannel, type TimelineModel } from "./markers";
import { H_MECH_STRIP, type MechanicsLayout } from "./mechanics-channel";
import { seriesHasData } from "./series";
import { tankHeight } from "./tank-lanes";

// ---------------------------------------------------------------------------
// Heights, px
// ---------------------------------------------------------------------------

export const H_PHASE = 30;
export const H_DEATH = 40;
/** A stacked death lane's row, and the padding above and below its rows. */
export const H_DEATH_ROW = 14;
export const DEATH_PAD = 4;
/** A window or burn window row (an 18 px block), and the padding above and below its rows. */
export const H_SPAN_ROW = 22;
export const SPAN_PAD = 3;
/** A packed cast lane's row, and the padding above and below its rows. */
export const H_CAST_ROW = 22;
export const CAST_PAD = 3;
/** The offensive density strip, and its bars' tallest height. */
export const H_STRIP = 40;
export const STRIP_BAR = 32;
/** A per-caster offensive row and a player's personal row. */
export const H_PLAYER_ROW = 24;
/** The damage taken vs healing row, and its plot's height inside it. */
export const H_SERIES = 72;
export const SERIES_PLOT = 64;
export const H_TICKS = 18;

const packedHeight = (rows: number, row: number, pad: number) => Math.max(1, rows) * row + 2 * pad;

export function deathHeight(rows: number): number {
  return rows > 1 ? Math.max(H_DEATH, rows * H_DEATH_ROW + 2 * DEATH_PAD) : H_DEATH;
}

/** What a view draws besides the channels: offensives per caster, and how many personal rows. */
export interface LayoutView {
  offensiveByCaster: boolean;
  /** The Mechanics channel's layout (`layoutMechanics`); without it the channel is its folded strip. */
  mechanics?: MechanicsLayout;
}

// ---------------------------------------------------------------------------
// Presence and height per channel
// ---------------------------------------------------------------------------

/** The cast lane a `casts` channel draws. */
export function castChannel(id: ChannelId): CastChannel | null {
  return id === "raid-defensives" || id === "externals" || id === "raid-buffs" || id === "utility" ? id : null;
}

/** Whether the pull has anything for a channel to draw or count. */
export function channelPresent(id: ChannelId, model: TimelineModel): boolean {
  const kind = CHANNEL_BY_ID[id].kind;
  switch (kind) {
    case "mechanics":
      return model.rows.length > 0;
    case "deaths":
      return model.deaths.length > 0;
    case "series":
      return seriesHasData(model.series);
    case "dispels":
      return model.dispels.length > 0;
    case "windows":
      return model.windows.length > 0;
    case "burns":
      return model.burns.length > 0;
    case "tanks":
      return model.tanks.length > 0;
    case "healers":
      return model.healers.length > 0 || model.cooldowns.some(isHealerCast);
    case "casts": {
      const lane = castChannel(id);
      return !!lane && model.lanes[lane].marks.length > 0;
    }
    case "strip":
      return model.offensive.length > 0;
    case "pending":
      return false;
  }
}

/** A channel's height on this pull, px; 0 when it draws nothing (absent, locked, or not built yet). */
export function channelHeight(id: ChannelId, model: TimelineModel, view: LayoutView): number {
  if (!channelPresent(id, model)) return 0;
  const kind: ChannelKind = CHANNEL_BY_ID[id].kind;
  switch (kind) {
    case "mechanics":
      return view.mechanics?.height ?? H_MECH_STRIP;
    case "deaths":
      return deathHeight(model.deathRows);
    case "windows":
      return packedHeight(model.windowRows, H_SPAN_ROW, SPAN_PAD);
    case "burns":
      return packedHeight(model.burnRows, H_SPAN_ROW, SPAN_PAD);
    case "tanks":
      return tankHeight(model);
    case "healers":
      return packedHeight(model.healers.length, H_CAST_ROW, CAST_PAD);
    case "casts":
      return packedHeight(model.lanes[castChannel(id)!].rows, H_CAST_ROW, CAST_PAD);
    case "strip":
      return view.offensiveByCaster ? model.offensiveCasters.length * H_PLAYER_ROW : H_STRIP;
    case "series":
      return H_SERIES;
    case "dispels":
      return packedHeight(model.dispelRows, H_CAST_ROW, CAST_PAD);
    // Damage done is locked.
    case "pending":
      return 0;
  }
}

// ---------------------------------------------------------------------------
// The layout
// ---------------------------------------------------------------------------

export interface ChannelRow {
  id: ChannelId;
  kind: ChannelKind;
  /** From the chart's top, px. */
  top: number;
  height: number;
}

export interface ChartLayout {
  /** The drawn channels, top to bottom. */
  rows: ChannelRow[];
  /** The top of the personal rows (below every channel). */
  personal: number;
  personalRows: number;
  /** The time axis's top. */
  ticks: number;
  total: number;
}

/** The drawn rows for the given channels (in order), with `personalRows` personal rows under them. */
export function layoutChannels(
  channels: readonly ChannelId[],
  model: TimelineModel,
  view: LayoutView,
  personalRows = 0,
): ChartLayout {
  const rows: ChannelRow[] = [];
  let top = H_PHASE;
  for (const id of channels) {
    const height = channelHeight(id, model, view);
    if (!height) continue;
    rows.push({ id, kind: CHANNEL_BY_ID[id].kind, top, height });
    top += height;
  }
  const ticks = top + personalRows * H_PLAYER_ROW;
  return { rows, personal: top, personalRows, ticks, total: ticks + H_TICKS };
}

// ---------------------------------------------------------------------------
// The menu's notes
// ---------------------------------------------------------------------------

export const NOT_IN_PULL = "Not in this pull";

/** The Healer cooldowns channel's note when no raid cast is known to be a healer's; Raid defensives has them all. */
export const NO_KNOWN_HEALERS = "No cast known to be a healer's";

/**
 * The Channels menu's one-line note per channel for this pull: counts, or "Not in this pull". `healersOn`: the Healer
 * cooldowns channel is on, so Raid defensives draws only the casts it leaves.
 */
export function channelNotes(model: TimelineModel, healersOn = false): ChannelNotes {
  const notes: ChannelNotes = {};
  const casts = (n: number) => countText(n, "cast");
  const healers = model.cooldowns.filter(isHealerCast);
  for (const channel of Object.values(CHANNEL_BY_ID)) {
    const id = channel.id as ChannelId;
    if (channel.locked) continue;
    if (!channelPresent(id, model)) {
      notes[id] = id === "healer-cooldowns" && channelPresent("raid-defensives", model) ? NO_KNOWN_HEALERS : NOT_IN_PULL;
      continue;
    }
    switch (channel.kind) {
      case "mechanics": {
        const failures = model.rows.reduce((sum, r) => sum + r.failures, 0);
        notes[id] = `${countText(failures, "failure")} · ${countText(model.rows.length, "mechanic")}`;
        break;
      }
      case "deaths":
        notes[id] = countText(model.deaths.length, "death");
        break;
      case "dispels":
        notes[id] = countText(model.dispels.length, "dispel");
        break;
      case "windows": {
        const missed = model.windows.filter((w) => !w.covered).length;
        notes[id] = `${countText(model.windows.length, "window")} · ${missed} missed`;
        break;
      }
      case "burns": {
        const held = model.burns.filter((b) => b.held.length > 0).length;
        notes[id] = `${countText(model.burns.length, "window")} · ${held} with holds`;
        break;
      }
      case "tanks": {
        const holders = new Set(model.tanks.flatMap((r) => r.holds.map((h) => h.player))).size;
        const taunts = model.tanks.reduce((sum, r) => sum + r.taunts.length, 0);
        notes[id] = `${countText(holders, "holder")} · ${countText(taunts, "taunt")}`;
        break;
      }
      case "healers":
        notes[id] = `${casts(healers.length)} by ${countText(new Set(healers.map((c) => c.caster)).size, "healer")}`;
        break;
      case "casts": {
        const n = model.lanes[castChannel(id)!].marks.length;
        if (id !== "raid-defensives" || !healersOn) notes[id] = casts(n);
        else if (n > healers.length) notes[id] = `${casts(n - healers.length)}, not known to be healers'`;
        else notes[id] = "Every cast is a healer's";
        break;
      }
      case "strip":
        notes[id] = `${casts(model.offensive.length)} by ${countText(model.offensiveCasters.length, "player")}`;
        break;
      case "series":
      case "pending":
        break;
    }
  }
  return notes;
}
