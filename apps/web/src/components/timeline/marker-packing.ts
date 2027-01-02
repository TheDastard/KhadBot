// apps/web/src/components/timeline/marker-packing.ts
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

import { plural } from "@/lib/format";

import {
  CAST_CHANNELS,
  type BurnMark,
  type CastChannel,
  type CastLane,
  type CooldownMark,
  type DeathMark,
  type DispelMark,
  type LabelSide,
  type Marker,
  type OffensiveDensity,
  type SpanLabel,
  type TimelineModel,
  type WindowMark,
  type WipeFold,
} from "./markers";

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
export const readyWords = (ready: number) => (ready ? `, ${ready} ready` : "");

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
export function packSpans(marks: Array<WindowMark | BurnMark>, durationMs: number, zoom = 1): number {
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
  return c.reached ? `${c.spell} · ${plural(c.reached, "player")}` : c.spell;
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
