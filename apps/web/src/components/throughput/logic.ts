// apps/web/src/components/throughput/logic.ts
//
// How the damage taken answer is laid out: which windows are shown first, what each lane says and the moments marked on
// the chart. The API counts and words everything; nothing here judges a cooldown. Pure, tested in logic.test.ts.

import { otherPulls } from "@/components/summary/logic";
import type { LaneNote } from "@/components/timeline/markers";
import type { SlicePeak } from "@/components/timeline/slice-peaks";
import type { TankExtras } from "@/components/timeline/tank-lanes";

import type { BigHit, BurnAnswer, BurnCooldown, DamageTakenData, DamageWindow, HealthLows, RaidCast, TanksData } from "./queries";

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

// ---------------------------------------------------------------------------
// The windows
// ---------------------------------------------------------------------------

export interface WindowGroups {
  /** Those that killed someone, then those without enough raid cooldowns up; each in time order. */
  first: DamageWindow[];
  covered: DamageWindow[];
  afterWipe: DamageWindow[];
}

export function windowGroups(windows: readonly DamageWindow[]): WindowGroups {
  const before = windows.filter((w) => !w.after_wipe);
  const killed = before.filter((w) => w.killed.length > 0);
  const rest = before.filter((w) => w.killed.length === 0);
  return {
    first: [...killed, ...rest.filter((w) => w.state !== "covered")],
    covered: rest.filter((w) => w.state === "covered"),
    afterWipe: windows.filter((w) => w.after_wipe),
  };
}

/** "Each Imbibe", or "Each damage window" where the boss has several kinds. */
export function windowsTitle(windows: readonly DamageWindow[]): string {
  const names = new Set(windows.map((w) => w.name));
  return names.size === 1 ? `Each ${windows[0]!.name}` : "Each damage window";
}

/** The windows before the wipe without enough raid cooldowns up: the number on the tab. */
export function uncoveredCount(
  timeline: { windows: ReadonlyArray<{ t_ms: number; covered: boolean }>; cutoff_ms: number | null } | undefined,
): number {
  const cutoff = timeline?.cutoff_ms ?? Infinity;
  return timeline?.windows.filter((w) => !w.covered && w.t_ms <= cutoff).length ?? 0;
}

// ---------------------------------------------------------------------------
// Big hits
// ---------------------------------------------------------------------------

/** How many big hits are listed before the rest are folded. */
export const BIG_HITS_SHOWN = 7;

/** The biggest hits in time order, and the smaller ones. */
export function bigHitGroups(hits: readonly BigHit[]): { shown: BigHit[]; folded: BigHit[] } {
  const biggest = new Set([...hits].sort((a, b) => b.damage - a.damage).slice(0, BIG_HITS_SHOWN));
  return { shown: hits.filter((h) => biggest.has(h)), folded: hits.filter((h) => !biggest.has(h)) };
}

/** The big hits as marks on the chart, biggest first. */
export function peaksOf(hits: readonly BigHit[]): SlicePeak[] {
  return [...hits].sort((a, b) => b.damage - a.damage).map((h) => ({ tMs: h.t_ms, label: h.label }));
}

// ---------------------------------------------------------------------------
// The lanes
// ---------------------------------------------------------------------------

/** Said wherever a bar is drawn: a buff can stay after its cast ends, as Divine Hymn's healing bonus does. */
export const BAR_IS_THE_BUFF = "The bar follows the buff in the log, which can outlast the cast.";

function noteOf(cast: RaidCast, windowRef: string | null): LaneNote {
  const own = windowRef === null ? undefined : cast.met.find((m) => m.ref === windowRef);
  const met = cast.met.length ? cast.met.map((m) => capital(m.text)) : cast.note ? [capital(cast.note)] : [];
  const joined = cast.shared_with.length
    ? [
        `${cast.shared_with.join(" and ")} cast it too. The log joins their buffs, so a window in the shared part counts for both.`,
      ]
    : [];
  return {
    text: own?.text ?? cast.note,
    up: (own?.kind ?? cast.kind) === "up",
    more: [...met, ...joined, ...(cast.end_ms === null ? [] : [BAR_IS_THE_BUFF])],
  };
}

/** What each cast met, by its ref; on one window's page, what it was to that window where it was anything. */
export function laneNotes(data: DamageTakenData | undefined, windowRef: string | null = null): Record<string, LaneNote> {
  return Object.fromEntries((data?.casts ?? []).map((c) => [c.ref, noteOf(c, windowRef)]));
}

// ---------------------------------------------------------------------------
// One window's page
// ---------------------------------------------------------------------------

/** "3.5 s". */
export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

const LOWEST = 5;

/** The players with the lowest health read in the window, those who died in it first; not one dead before it. */
export function lowest(lows: HealthLows | null | undefined): HealthLows["players"] {
  return (lows?.players ?? [])
    .filter((p) => p.pct !== null && p.t_ms !== null && p.t_ms >= lows!.t_from_ms)
    .slice(0, LOWEST);
}

type Pulls = Parameters<typeof otherPulls>[0];

/** The pull to set a window beside: the kill, or the night's best wipe where there is no other kill. */
export function sameWindowPull(pulls: Pulls, fight: number): Pulls[number] | null {
  const kill = pulls.filter((p) => p.outcome === "kill" && p.fight !== fight).at(-1);
  const best = otherPulls(pulls, fight).best;
  return kill ?? (best && best.fight !== fight ? best : null);
}

// ---------------------------------------------------------------------------
// Burn windows
// ---------------------------------------------------------------------------

/** Whether a window's length is a result: it runs as long as its adds live, and opened before the wipe was decided. */
export const measuredSet = (w: BurnAnswer) => w.ends_with_adds && !w.after_wipe;

/**
 * The window of another pull to set ``w`` beside: the same window's same number. None where either pull has a set
 * split in two at or before it, since each number after a split is one ahead of the adds it would name.
 */
export function sameSet(own: readonly BurnAnswer[], other: readonly BurnAnswer[], w: BurnAnswer): BurnAnswer | undefined {
  const upTo = (x: BurnAnswer) => x.burn_id === w.burn_id && x.occurrence <= w.occurrence;
  if ([...own, ...other].some((x) => upTo(x) && x.unfinished === "split")) return undefined;
  return other.find((x) => x.burn_id === w.burn_id && x.occurrence === w.occurrence);
}

/** A window's length in whole seconds: "48 s". */
export const lasted = (ms: number) => `${Math.round(ms / 1000)} s`;

/** Why a set of adds has no length, in the table's words. */
export const noLength = (unfinished: NonNullable<BurnAnswer["unfinished"]>) =>
  ({ kill: "Up at the kill", pull_end: "Up at the end", split: "Split in two" })[unfinished];

/** Casts grouped by player, those with the most first, then by name; each player's in time order. */
export function byPlayer(casts: readonly BurnCooldown[]): Array<{ player: string; casts: BurnCooldown[] }> {
  const by = new Map<string, BurnCooldown[]>();
  for (const c of casts) by.set(c.player, [...(by.get(c.player) ?? []), c]);
  return [...by]
    .map(([player, own]) => ({ player, casts: [...own].sort((a, b) => (a.t_ms ?? 0) - (b.t_ms ?? 0)) }))
    .sort((a, b) => b.casts.length - a.casts.length || a.player.localeCompare(b.player));
}

// ---------------------------------------------------------------------------
// Tanks
// ---------------------------------------------------------------------------

/** What the Tanks view draws under the bands: every swap hit, and whose defensives, those with most swings first. */
export function tankExtras(data: TanksData): TankExtras {
  const swings = new Map<string, number>();
  for (const boss of data.bosses) {
    for (const h of boss.holders) swings.set(h.player, (swings.get(h.player) ?? 0) + h.swings);
  }
  return {
    hits: data.hits.map((h) => ({
      ref: h.ref,
      tMs: h.t_ms,
      mechanicId: h.mechanic_id,
      name: h.name,
      player: h.player,
      stacks: h.stacks,
      past: h.past,
      up: h.up.map((d) => d.name),
    })),
    holders: [...swings]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, data.limits.holders)
      .map(([player]) => player),
  };
}
