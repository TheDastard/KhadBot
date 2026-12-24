// apps/web/src/components/mechanics/logic.ts
//
// The mechanics list's pure logic, apart from React so Vitest can test it. It counts what the API sorted and never
// judges: which failures stand out, and why, is each reading's `reason`, and no limit is compared here.

import { ordinal } from "@/components/pull/logic";
import type { BossMechanicsData } from "@/components/summary/queries";
import { formatClockTenths, formatNumber } from "@/lib/format";

import type { MechanicTime, PullMechanic, Reading } from "./queries";

// ---------------------------------------------------------------------------
// One time a mechanic came up
// ---------------------------------------------------------------------------

/** What a cell shows. `none`: it didn't come up. `blank`: nothing logged, where the log can't show a clean one. */
export type Mark = "failed" | "clean" | "unresolved" | "none" | "blank";

const sum = (xs: readonly number[]) => xs.reduce((a, b) => a + b, 0);

/** Failures of one time it came up: those before the pull was decided, or all of them once it was. */
export function failuresAt(o: MechanicTime): number {
  return sum(o.players.map((p) => (o.after_wipe ? p.failures + p.failures_after_wipe : p.failures)));
}

/** A night's failures of one time it came up, without those from after the pull was decided. */
export function failuresBefore(o: BossMechanicsData["mechanics"][number]["occurrences"][number]): number {
  return o.after_wipe ? 0 : o.failures - sum(o.players.map((p) => p.failures_after_wipe));
}

/** "1 failure", "1,132 hits" */
export const plural = (n: number, noun: string) => `${formatNumber(n)} ${n === 1 ? noun : `${noun}s`}`;

/** The casts of a set that finished only after the pull was decided, which its box leaves out: ", 1 more after ...". */
export function lateCasts(o: Pick<MechanicTime, "measured">, counted: number): string {
  const late = (o.measured ?? 0) - counted;
  return late > 0 ? `, ${late} more after the pull was decided` : "";
}

/** "2 of 24 casts finished": as many as the box shows. */
export function castsFinished(o: MechanicTime): string {
  const counted = failuresAt(o);
  return `${counted} of ${plural(o.started ?? 0, "cast")} finished${lateCasts(o, counted)}`;
}

/** "2nd time, 3:16.5: failed, 8 players" */
export function timeLabel(o: MechanicTime, m: Pick<PullMechanic, "charges">): string {
  const after = o.after_wipe ? ", after the pull was decided" : "";
  return `${ordinal(o.n)} time, ${formatClockTenths(o.t_ms)}: ${outcomeWords(o, m.charges)}${after}`;
}

function outcomeWords(o: MechanicTime, charges: boolean): string {
  if (o.outcome === "clean") return "clean";
  if (o.outcome === "unresolved") return "not settled when the pull ended";
  if (o.started !== null) return `failed, ${castsFinished(o)}`;
  return charges ? `failed, ${plural(failuresAt(o), "failure")}` : "failed";
}

// ---------------------------------------------------------------------------
// What the list leaves out
// ---------------------------------------------------------------------------

export interface FailedTime {
  tMs: number;
  ref: string;
  n: number;
  failures: number;
}

export interface FailedBy {
  /** Null when the failures are charged to no one. */
  actorId: number | null;
  failures: number;
  times: FailedTime[];
}

export interface LeftOut {
  mechanic: PullMechanic;
  failures: number;
  by: FailedBy[];
}

function gather(mechanics: readonly PullMechanic[], of: (p: Reading) => number): LeftOut[] {
  return mechanics
    .map((mechanic) => {
      const by = new Map<number | null, FailedBy>();
      for (const o of mechanic.occurrences) {
        for (const p of o.players) {
          const failures = of(p);
          if (!failures) continue;
          const mine = by.get(p.actor_id) ?? { actorId: p.actor_id, failures: 0, times: [] };
          mine.failures += failures;
          mine.times.push({ tMs: o.t_ms, ref: o.ref, n: o.n, failures });
          by.set(p.actor_id, mine);
        }
      }
      const rows = [...by.values()].sort((a, b) => b.failures - a.failures);
      return { mechanic, failures: sum(rows.map((r) => r.failures)), by: rows };
    })
    .filter((m) => m.failures > 0)
    .sort((a, b) => b.failures - a.failures);
}

/** Every failure under the limits, by mechanic and player, those of mechanics that have a row included. */
export const underLimits = (mechanics: readonly PullMechanic[]) => gather(mechanics, (p) => (p.reason ? 0 : p.failures));

/** Every failure from after the pull was decided. */
export const afterWipe = (mechanics: readonly PullMechanic[]) => gather(mechanics, (p) => p.failures_after_wipe);

export interface RestGroup {
  /** `late` is the API's `absent` for a mechanic that did come up, once the pull was decided. */
  id: Exclude<PullMechanic["group"], "listed"> | "late";
  title: string;
  /** What the title doesn't say. */
  note?: string;
  mechanics: PullMechanic[];
}

/** Whether a mechanic that never came up before the pull was decided did after it. */
export const cameLate = (m: PullMechanic) => m.group === "absent" && m.occurrences.length > 0;

const restOf = (m: PullMechanic) => (cameLate(m) ? "late" : m.group);

/** The mechanics with no row, by why they have none. Only a mechanic the log can clear is called clean. */
export function restGroups(mechanics: readonly PullMechanic[]): RestGroup[] {
  const groups: Omit<RestGroup, "mechanics">[] = [
    { id: "under", title: "Failed, all under the limits" },
    { id: "clean", title: "Clean" },
    { id: "none_logged", title: "No failure logged", note: "The log shows these only when they are failed." },
    { id: "unsettled", title: "Not settled when the pull ended" },
    { id: "late", title: "Came up only after the wipe was decided" },
    { id: "absent", title: "Didn't come up" },
    { id: "no_rule", title: "Happened, no failure rule" },
  ];
  return groups
    .map((g) => ({ ...g, mechanics: mechanics.filter((m) => restOf(m) === g.id) }))
    .filter((g) => g.mechanics.length > 0);
}

// ---------------------------------------------------------------------------
// The pulls before
// ---------------------------------------------------------------------------

export interface PullMark {
  fight: number;
  label: string;
  /** Null when the pull isn't worked out under the current rules: never drawn as clean. */
  mark: Mark | null;
  failures: number;
}

/** How one pull went for a mechanic, before it was decided. */
export function markOf(night: BossMechanicsData, mechanicId: string, fight: number): Pick<PullMark, "mark" | "failures"> {
  const mechanic = night.mechanics.find((m) => m.mechanic_id === mechanicId);
  if (!mechanic || night.pulls.find((p) => p.fight === fight)?.state !== "ready") return { mark: null, failures: 0 };
  const before = mechanic.occurrences.filter((o) => o.fight === fight && !o.after_wipe);
  const failed = before.filter((o) => o.outcome === "failed");
  if (failed.length > 0) return { mark: "failed", failures: sum(failed.map(failuresBefore)) };
  if (mechanic.basis === "failures_only") return { mark: "blank", failures: 0 };
  if (before.some((o) => o.outcome === "clean")) return { mark: "clean", failures: 0 };
  return { mark: before.length > 0 ? "unresolved" : "none", failures: 0 };
}

/** This pull and up to four before it. */
export function lastPulls(night: BossMechanicsData, mechanicId: string, fight: number, most = 5): PullMark[] {
  const at = night.pulls.findIndex((p) => p.fight === fight);
  return night.pulls
    .slice(Math.max(0, at + 1 - most), at + 1)
    .map((p) => ({ fight: p.fight, label: p.label, ...markOf(night, mechanicId, p.fight) }));
}

const PULL_WORDS: Record<Mark, string> = {
  failed: "failed",
  clean: "clean",
  unresolved: "not settled when the pull ended",
  none: "didn't come up",
  blank: "no failure logged",
};

/** "P12: failed, 3 failures" */
export function pullMarkLabel({ label, mark, failures }: PullMark): string {
  if (mark === null) return `${label}: not ready`;
  return `${label}: ${PULL_WORDS[mark]}${mark === "failed" ? `, ${plural(failures, "failure")}` : ""}`;
}
