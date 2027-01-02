// apps/web/src/components/summary/logic.ts
//
// The Summary's pure logic, apart from React so Vitest can test it: the steps in two parts, which pulls this one is
// compared with, how often a change's mechanic went wrong over the night, and what the collapse chart covers. It
// words nothing about the pull and judges nothing: the story is the API's.

import { isReset } from "@/components/pull/cause";
import type { ReportDetailData } from "@/components/pull/queries";
import { sum } from "@/lib/format";
import { parseRef } from "@/lib/refs";

import type { BossMechanicsData, HealthData, Sentence, StoryData, StoryPart, StoryStep } from "./queries";

type PullSummary = ReportDetailData["groups"][number]["pulls"][number];

// ---------------------------------------------------------------------------
// Steps
// ---------------------------------------------------------------------------

export interface NumberedStep extends StoryStep {
  /** 1-based, the same on the list and the chart. */
  n: number;
}

export interface StepPart {
  title: string | null;
  steps: NumberedStep[];
}

/**
 * The steps in the order they happened, parted after the cause: what led up to it and the cause itself, then the rest.
 * One part without a title when no step is the cause (no clear cause, a kill's closest calls).
 */
export function stepParts(steps: readonly StoryStep[]): StepPart[] {
  const numbered = steps.map((s, i) => ({ ...s, n: i + 1 }));
  const cause = numbered.findIndex((s) => s.group === "cause");
  if (cause === -1) return numbered.length ? [{ title: null, steps: numbered }] : [];
  const parts = [
    { title: "What started it", steps: numbered.slice(0, cause + 1) },
    { title: "What followed", steps: numbered.slice(cause + 1) },
  ];
  return parts.filter((p) => p.steps.length > 0);
}

/** Every ref of some sentences once, in order. */
export function refsOf(sentences: readonly Sentence[]): string[] {
  return [...new Set(sentences.flatMap((s) => s.refs))];
}

/** The record a step stands for: its first, or the last for one about deaths, which is timed by the last of them. */
export function stepRecord(step: StoryStep): string | null {
  const refs = refsOf(step.sentences);
  return (step.group === "end" || step.subject.kind === "deaths" ? refs.at(-1) : refs[0]) ?? null;
}

/** The refs of the opening lines that no step below shows. */
export function refsOnlyAbove(story: StoryData): string[] {
  const below = new Set(refsOf(story.steps.flatMap((s) => s.sentences)));
  return refsOf([story.verdict, ...story.detail]).filter((r) => !below.has(r));
}

/** The record a time in a sentence belongs to: the death at that time, or the only record the sentence rests on. */
export function recordAt(
  part: StoryPart,
  refs: readonly string[],
  deaths: readonly { ref: string; t_ms: number }[],
): string | null {
  const death = deaths.find((d) => d.t_ms === part.t_ms && refs.includes(d.ref));
  if (death) return death.ref;
  return refs.length === 1 && parseRef(refs[0]!)?.kind !== "pull" ? refs[0]! : null;
}

// ---------------------------------------------------------------------------
// Other pulls
// ---------------------------------------------------------------------------

export interface OtherPulls {
  /** The pull before this one that wasn't a reset. */
  last: PullSummary | null;
  /** The night's wipe with the least left, which may be this pull. */
  best: PullSummary | null;
}

/** `pulls` are the boss's at this difficulty, in time order. */
export function otherPulls(pulls: readonly PullSummary[], fight: number): OtherPulls {
  const real = pulls.filter((p) => p.fight === fight || !(p.cause && isReset(p.cause)));
  const at = real.findIndex((p) => p.fight === fight);
  const wipes = real.filter((p) => p.outcome === "wipe" && p.boss_pct !== null);
  const best = wipes.reduce<PullSummary | null>((a, p) => (a && a.boss_pct! <= p.boss_pct! ? a : p), null);
  return { last: at > 0 ? real[at - 1]! : null, best };
}

// ---------------------------------------------------------------------------
// Over the night
// ---------------------------------------------------------------------------

export interface NightCount {
  id: string;
  /** Wipes it went wrong on before they were decided, the API's own split. */
  wipes: number;
  of: number;
  /** Wipes whose night data isn't current, so not counted. */
  uncounted: number;
}

function nightWipes(night: BossMechanicsData) {
  const wipes = night.pulls.filter((p) => p.outcome === "wipe");
  const of = wipes.filter((p) => p.state === "ready").length;
  return { of, uncounted: wipes.length - of };
}

/** How many of the night's wipes a mechanic went wrong on; null when nothing is counted. */
export function nightCount(night: BossMechanicsData | undefined, mechanicId: string | null): NightCount | null {
  const mechanic = night?.mechanics.find((m) => m.mechanic_id === mechanicId);
  if (!night || !mechanic || mechanic.wipes_failed === 0) return null;
  return { id: mechanic.mechanic_id, wipes: mechanic.wipes_failed, ...nightWipes(night) };
}

/** Whether the night data has this pull: it leaves out one not worked out under the current rules. */
export function hasPull(night: BossMechanicsData, fight: number): boolean {
  return night.pulls.some((p) => p.fight === fight && p.state === "ready");
}

/** What went wrong on the night's wipes and never on this kill, most wipes first. */
export function cleanOnKill(night: BossMechanicsData, fight: number): NightCount[] {
  if (!hasPull(night, fight)) return [];
  return night.mechanics
    .filter((m) => m.wipes_failed > 0 && !m.occurrences.some((o) => o.fight === fight && o.outcome === "failed"))
    .sort((a, b) => b.wipes_failed - a.wipes_failed)
    .map((m) => ({ id: m.mechanic_id, wipes: m.wipes_failed, ...nightWipes(night) }));
}

/** The failures charged to a player on one pull before it was decided; null when the night data can't say. */
export function playerFailures(night: BossMechanicsData | undefined, fight: number, actorId: number): number | null {
  if (!night || night.mechanics.length === 0 || !hasPull(night, fight)) return null;
  const readings = night.mechanics.flatMap((m) => m.occurrences.filter((o) => o.fight === fight)).flatMap((o) => o.players);
  return sum(readings.filter((r) => r.actor_id === actorId).map((r) => r.failures));
}

// ---------------------------------------------------------------------------
// The chart
// ---------------------------------------------------------------------------

export interface Span {
  startMs: number;
  endMs: number;
}

/** Shown before the first step, and after a kill's last close call. */
const AROUND_MS = 10_000;

/** A wipe from 10 s before its first step to its end; a kill the 10 s around its closest calls; else the whole pull. */
export function chartSpan(steps: readonly { t_ms: number }[], durationMs: number, kill: boolean): Span {
  if (steps.length === 0) return { startMs: 0, endMs: durationMs };
  const times = steps.map((s) => s.t_ms);
  const startMs = Math.max(0, Math.floor((Math.min(...times) - AROUND_MS) / 1000) * 1000);
  return { startMs, endMs: kill ? Math.min(durationMs, Math.max(...times) + AROUND_MS) : durationMs };
}

export interface HealthPoint {
  second: number;
  pct: number;
}

/** The averages the steps quote, where they are the chart's own figure (some are the living players' average alone). */
export function quotedHealth(steps: readonly StoryStep[], health: HealthData): HealthPoint[] {
  const points = new Map<number, number>();
  for (const part of steps.flatMap((s) => s.sentences.flatMap((q) => q.parts))) {
    if (part.kind !== "health" || part.t_ms === null || part.value === null) continue;
    const second = Math.floor(part.t_ms! / 1000);
    if (health.avg_pct[second] === part.value) points.set(second, part.value!);
  }
  return [...points].map(([second, pct]) => ({ second, pct })).sort((a, b) => a.second - b.second);
}

/** Step marks too close to label apart, together: "2 to 4". */
export function markGroups(
  steps: readonly { n: number; t_ms: number }[],
  x: (ms: number) => number,
  gapPx = 18,
): { label: string; x: number; marks: number[] }[] {
  const groups: { ns: number[]; marks: number[] }[] = [];
  for (const s of [...steps].sort((a, b) => a.t_ms - b.t_ms)) {
    const at = x(s.t_ms);
    const open = groups.at(-1);
    if (open && at - open.marks.at(-1)! < gapPx) {
      open.ns.push(s.n);
      open.marks.push(at);
    } else groups.push({ ns: [s.n], marks: [at] });
  }
  return groups.map(({ ns, marks }) => ({
    label: ns.length === 1 ? `${ns[0]}` : ns.length === 2 ? `${ns[0]}, ${ns[1]}` : `${ns[0]} to ${ns.at(-1)}`,
    x: (marks[0]! + marks.at(-1)!) / 2,
    marks,
  }));
}
