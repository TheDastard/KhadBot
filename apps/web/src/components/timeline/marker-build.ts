// apps/web/src/components/timeline/marker-build.ts
//
// The timeline's markers, built from the timeline payload: one flat list of every marker in time order, the mechanic
// rows and the cast lanes by channel (markers.ts has the types). Pure functions; nothing here draws.
//
// Each cast in the payload is one use: the API drops the second row WarcraftLogs logs for some casts on another player
// (Power Infusion, on the target and then on the caster), so nothing here merges casts.

import { heldText, STAKES_TEXT } from "@/components/shared/availability";
import { formatClock, formatClockTenths, formatSeconds, humanize, plural, sum } from "@/lib/format";
import { parseRef } from "@/lib/refs";

import {
  assignDeathRows,
  bandText,
  DEATH_GAP_FRACTION,
  fitLabels,
  MAX_DEATH_ROWS,
  offensiveDensity,
  packDispels,
  packLane,
  packSpans,
  readyWords,
  rowCount,
  wipeOf,
} from "./marker-packing";
import {
  CAST_CHANNELS,
  CHANNEL_OF_GROUP,
  orderMarkers,
  type BurnMark,
  type CastChannel,
  type CastGroup,
  type CastLane,
  type CooldownMark,
  type DeathMark,
  type DispelIn,
  type DispelMark,
  type Marker,
  type MechanicRow,
  type TimelineModel,
  type WindowMark,
} from "./markers";
import type { PullTimelineData } from "./queries";
import { buildSeries } from "./series";
import { buildTankRows } from "./tank-lanes";

/** Who a failure outside clusters is charged to: "by <player>", "on <target>" when it charges no one, or "". */
export function looseText(f: { player?: string | null; target?: string | null }): string {
  return f.player ? `by ${f.player}` : f.target ? `on ${f.target}` : "";
}

export { humanize };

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

// ---------------------------------------------------------------------------
// Dispels
// ---------------------------------------------------------------------------

/** "Venom on Aaa for 2.0 s, removed by Bbb (Cleanse) · 1:00": the tooltip's line, and the marker's name. */
export function dispelText(d: Pick<DispelMark, "aura" | "player" | "dispeller" | "spell" | "appliedMs" | "tMs">): string {
  const held = d.appliedMs === null ? "" : ` for ${formatSeconds(d.tMs - d.appliedMs)}`;
  const by = d.dispeller ? `removed by ${d.dispeller} (${d.spell})` : `removed (${d.spell})`;
  return `${d.aura} on ${d.player}${held}, ${by} · ${formatClock(d.tMs)}`;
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
    const failures = m.failures === 0 ? "no failures" : plural(m.failures, "failure");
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
  const hitsOf = (row: MechanicRow) => sum(row.marks.map((x) => x.hits));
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
      label: `Death ${n}, ${d.name}, ${formatClockTenths(d.t_ms)}${after}${ready ? `, ${plural(ready, "personal")} ready` : ""}`,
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
