// apps/web/src/components/replay/debuffs.ts
//
// The encounter debuffs on a player at the playhead, for the raid frames (raid-frames.tsx) and the floor's layers
// (layers/marked.ts). The positions route sends only debuffs a mechanic of the pull's encounter file lists (`PullPositions.debuffs`); this module never shows any
// other aura, and drops an interval the encounter's names lookup doesn't know as one of its mechanics' abilities, so
// a stale response can't put a player's own aura on a frame.
//
//   - a debuff is up from its `start_ms` up to, not including, its `end_ms` (the pull's end when never removed);
//   - its stacks are the last stack change at or before the playhead (the apply's count before any);
//   - a dead player carries none: death clears them in the game, and the frame says "Dead" instead;
//   - a frame shows the newest three, then "+n" for the rest (`frameDebuffs`).
//
// A countdown never runs to `end_ms`, which the replay shows before it happens. `timeLeft` counts from the debuff's
// normal length (the scene's `mechanics.debuffs`) and `endingOf` says afterwards how the two compared.
//
// Pure functions over arrays, tested on their own (debuffs.test.ts).

import { indexAtOrBefore, type PullPositionsData } from "./tracks";

export type PlayerDebuffs = PullPositionsData["debuffs"][number];
export type DebuffInterval = PlayerDebuffs["intervals"][number];

/** How many debuffs a frame shows before "+n". */
export const FRAME_DEBUFFS = 3;
/** A debuff that ends this close to its normal length ran it out, and a countdown rests at zero this long. */
export const LENGTH_SLACK_MS = 500;
/** A stack gained this soon after the application is part of it. */
const SAME_APPLY_MS = 50;

export interface ActiveDebuff {
  abilityId: number;
  mechanicId: string;
  startMs: number;
  endMs: number;
  stacks: number;
  /** When the log showed it reapplied, if it has by now (`refreshedAt`). */
  refreshedMs: number | null;
  /**
   * ms until it ends (until the pull's end when it was never removed). This is the logged end, which hasn't happened
   * yet: replace it with `timeLeft` before showing it, null where no number may be shown.
   */
  leftMs: number | null;
}

/**
 * Which intervals count as encounter debuffs: a mechanic ID, and, when the encounter's names lookup is known, an
 * ability that lookup puts in a mechanic. Without the lookup (`mechanicOfAbility` null) the route's own filter stands.
 */
export function isEncounterDebuff(
  interval: Pick<DebuffInterval, "ability_id" | "mechanic_id">,
  mechanicOfAbility: ((abilityId: number) => string | null) | null,
): boolean {
  if (!interval.mechanic_id) return false;
  return mechanicOfAbility === null || mechanicOfAbility(interval.ability_id) !== null;
}

/** The stack count at `ms`: the last change at or before it, else the first listed, else 1. */
export function stacksAt(stacks: DebuffInterval["stacks"], ms: number): number {
  if (!stacks.length) return 1;
  const times = stacks.map((s) => s.t_ms);
  const i = indexAtOrBefore(times, ms);
  return Math.max(1, stacks[Math.max(0, i)]!.n);
}

// ---------------------------------------------------------------------------
// The normal length
// ---------------------------------------------------------------------------

/**
 * When the log first shows the debuff reapplied: a stack gained after it was put on. Null when none was; a refresh
 * that adds no stack isn't logged.
 */
export function refreshedAt(interval: Pick<DebuffInterval, "start_ms" | "stacks">): number | null {
  let had = interval.stacks[0]?.n ?? 1;
  for (const s of interval.stacks) {
    if (s.n > had && s.t_ms > interval.start_ms + SAME_APPLY_MS) return s.t_ms;
    had = s.n;
  }
  return null;
}

/**
 * The time left a debuff may show at `ms`, from its normal length and never from when the log says it ended. Null when
 * no number may be shown: its length isn't known, it has been reapplied, or it has outlived its length.
 */
export function timeLeft(
  debuff: Pick<ActiveDebuff, "startMs" | "refreshedMs">,
  ms: number,
  lastsMs: number | null,
): number | null {
  if (lastsMs === null || (debuff.refreshedMs !== null && ms >= debuff.refreshedMs)) return null;
  const left = debuff.startMs + lastsMs - ms;
  return left < -LENGTH_SLACK_MS ? null : Math.max(0, left);
}

/**
 * How an ended debuff compares with its normal length: `early`, or `ran_out` (also counted from a refresh). Null
 * when the length isn't known, or a reapplied one ended between the two, which nothing explains. Ask only once it has
 * ended, and only when neither a dispel nor a death removed it.
 */
export function endingOf(interval: DebuffInterval, lastsMs: number | null): "early" | "ran_out" | null {
  if (lastsMs === null) return null;
  if (interval.end_ms - interval.start_ms < lastsMs - LENGTH_SLACK_MS) return "early";
  const from = refreshedAt(interval) ?? interval.start_ms;
  return interval.end_ms - from >= lastsMs - LENGTH_SLACK_MS ? "ran_out" : null;
}

// ---------------------------------------------------------------------------
// The raid frames
// ---------------------------------------------------------------------------

/**
 * The debuffs up on a player at `ms`, newest first (the latest start; ties by ability ID). None for a dead player.
 */
export function debuffsAt(
  intervals: readonly DebuffInterval[],
  ms: number,
  options: { dead?: boolean; mechanicOfAbility?: ((abilityId: number) => string | null) | null } = {},
): ActiveDebuff[] {
  if (options.dead) return [];
  const known = options.mechanicOfAbility ?? null;
  const out: ActiveDebuff[] = [];
  for (const i of intervals) {
    if (ms < i.start_ms || ms >= i.end_ms) continue;
    if (!isEncounterDebuff(i, known)) continue;
    const refreshed = refreshedAt(i);
    out.push({
      abilityId: i.ability_id,
      mechanicId: i.mechanic_id,
      startMs: i.start_ms,
      endMs: i.end_ms,
      stacks: stacksAt(i.stacks, ms),
      refreshedMs: refreshed !== null && refreshed <= ms ? refreshed : null,
      leftMs: i.end_ms - ms,
    });
  }
  return out.sort((a, b) => b.startMs - a.startMs || a.abilityId - b.abilityId);
}

/** A frame's share: the newest `max` debuffs and how many more there are. */
export function frameDebuffs(active: readonly ActiveDebuff[], max = FRAME_DEBUFFS): { shown: ActiveDebuff[]; more: number } {
  return { shown: active.slice(0, max), more: Math.max(0, active.length - max) };
}

/** Each player's intervals by actor ID. */
export function debuffsByActor(data: Pick<PullPositionsData, "debuffs">): Map<number, readonly DebuffInterval[]> {
  return new Map(data.debuffs.map((d) => [d.actor_id, d.intervals]));
}

/**
 * The encounter debuffs this pull has at all, for the frames' key: one entry per mechanic (with the ability it first
 * appeared as, for the icon), in the order they first appear, filtered like `debuffsAt`.
 */
export function debuffKey(
  data: Pick<PullPositionsData, "debuffs">,
  mechanicOfAbility: ((abilityId: number) => string | null) | null = null,
): Array<{ abilityId: number; mechanicId: string; firstMs: number }> {
  const seen = new Map<string, { abilityId: number; mechanicId: string; firstMs: number }>();
  for (const p of data.debuffs) {
    for (const i of p.intervals) {
      if (!isEncounterDebuff(i, mechanicOfAbility)) continue;
      const had = seen.get(i.mechanic_id);
      if (!had || i.start_ms < had.firstMs) {
        seen.set(i.mechanic_id, { abilityId: i.ability_id, mechanicId: i.mechanic_id, firstMs: i.start_ms });
      }
    }
  }
  return [...seen.values()].sort((a, b) => a.firstMs - b.firstMs || a.abilityId - b.abilityId);
}

/** A debuff's two-letter stand-in when it has no icon: the first letters of its first two words, or of its one word. */
export function debuffAbbr(name: string): string {
  const words = name.split(/[\s_-]+/).filter(Boolean);
  if (!words.length) return "?";
  if (words.length > 1) return (words[0]![0]! + words[1]![0]!).toUpperCase();
  const word = words[0]!.slice(0, 2);
  return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
}

/** "12.4 s left", one decimal under a minute, else m:ss; null without a number. */
export function formatLeft(ms: number | null): string | null {
  if (ms === null) return null;
  const s = Math.max(0, ms) / 1000;
  if (s < 60) return `${s.toFixed(1)} s left`;
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s - m * 60)).padStart(2, "0")} left`;
}
