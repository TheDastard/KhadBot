// apps/web/src/components/deaths/logic.ts
//
// The Deaths pages' pure logic, apart from React so Vitest can test it: the list's three groups, the deaths that fold
// into one row, what a folded row may say for all of them, the words for the API's answers and what the health graph
// marks. It judges nothing: every verdict, reason and number is the API's, and the numbers it folds and marks by are
// the served limits.

import type { EventRow } from "@/components/events/event-rows";

import type { DeathData } from "./queries";

// ---------------------------------------------------------------------------
// Words
// ---------------------------------------------------------------------------

export type Verdict = NonNullable<DeathData["verdict"]>;

/** In the rule's own order. "Raid problem" says where the lesson is, not who is at fault. */
export const VERDICT_ORDER: readonly Verdict[] = ["avoidable", "raid", "survivable", "check", "none"];

export const VERDICT_WORDS: Record<Verdict, string> = {
  avoidable: "Avoidable",
  raid: "Raid problem",
  survivable: "Survivable",
  check: "To check",
  none: "No clear answer",
};

/** What each word means, for its chip's tooltip and the death's page. */
export const VERDICT_MEANS: Record<Verdict, string> = {
  avoidable: "A failure charged to this player did enough of the damage.",
  raid: "A failure of the raid's, or a damage window short of raid cooldowns, did enough of the damage.",
  survivable: "A defensive was ready, with a chance to use it.",
  check: "A defensive may have been ready. The log can't be sure.",
  none: "The log can't settle it either way.",
};

/** The three checks, always these and in this order. */
export const CHECKS = [
  { id: "time", question: "Was there time?" },
  { id: "ready", question: "Was anything ready?" },
  { id: "hit", question: "Was the hit avoidable or foreseeable?" },
] as const;

export const TIME_WORDS: Record<DeathData["time"]["answer"], string> = { yes: "Yes", no: "No", unknown: "Can't say" };
export const READY_WORDS: Record<DeathData["ready"]["answer"], string> = {
  yes: "Yes",
  maybe: "Maybe",
  no: "No",
  unknown: "Can't say",
};
export const HIT_WORDS: Record<DeathData["hit"]["answer"], string> = {
  avoidable: "Avoidable",
  raid: "By the raid",
  foreseeable: "Foreseeable",
  no: "Neither",
  unknown: "Can't say",
};

// ---------------------------------------------------------------------------
// Groups and folds
// ---------------------------------------------------------------------------

export type ListGroup = "before" | "collapse" | "after";

export interface DeathGroupRows {
  id: ListGroup;
  title: string;
  deaths: DeathData[];
}

/**
 * The list's groups, the empty ones left out. The last is every death without a verdict: after the collapse. A judged
 * death the API puts after the collapse died before the pull was decided, so it stays with the collapse. Without a
 * collapse (a kill, a pull that ended with few dead) the groups are just the deaths, or before and after the pull was
 * decided. No title says "wipe": the header counts "before the wipe" by its own cutoff.
 */
export function deathGroups(deaths: readonly DeathData[]): DeathGroupRows[] {
  const of = (d: DeathData): ListGroup => (d.verdict === null ? "after" : d.group === "before" ? "before" : "collapse");
  const rows = (id: ListGroup) => deaths.filter((d) => of(d) === id);
  const [before, collapse, after] = [rows("before"), rows("collapse"), rows("after")];
  const first = collapse.length ? "Before the collapse" : after.length ? "Before the pull was decided" : "Deaths";
  const last = collapse.length ? "After the collapse" : "After the pull was decided";
  const groups: DeathGroupRows[] = [
    { id: "before", title: first, deaths: before },
    { id: "collapse", title: "The collapse", deaths: collapse },
    { id: "after", title: last, deaths: after },
  ];
  return groups.filter((g) => g.deaths.length > 0);
}

const killerKey = (d: DeathData) => (d.killer ? `${d.killer.kind}:${d.killer.id}` : null);

/**
 * Deaths to one killer within `foldMs` of the first of them, as one row each, in the order their first death came.
 * A death the log names no killer for stands alone.
 */
export function foldDeaths(deaths: readonly DeathData[], foldMs: number): DeathData[][] {
  const rows: DeathData[][] = [];
  const open = new Map<string, DeathData[]>();
  for (const d of [...deaths].sort((a, b) => a.t_ms - b.t_ms)) {
    const key = killerKey(d);
    const row = key === null ? undefined : open.get(key);
    if (row && d.t_ms - row[0]!.t_ms <= foldMs) {
      row.push(d);
      continue;
    }
    const fresh = [d];
    rows.push(fresh);
    if (key !== null) open.set(key, fresh);
  }
  return rows;
}

/** The others who died to the same killer within `foldMs` of this death. */
export function diedWith(deaths: readonly DeathData[], death: DeathData, foldMs: number): DeathData[] {
  const key = killerKey(death);
  if (key === null) return [];
  return deaths.filter((d) => d.ref !== death.ref && killerKey(d) === key && Math.abs(d.t_ms - death.t_ms) <= foldMs);
}

export interface VerdictCount {
  verdict: Verdict;
  n: number;
}

/** The verdicts of some deaths, counted, in the rule's order. */
export function verdictCounts(deaths: readonly DeathData[]): VerdictCount[] {
  return VERDICT_ORDER.map((verdict) => ({ verdict, n: deaths.filter((d) => d.verdict === verdict).length })).filter(
    (c) => c.n > 0,
  );
}

/** "3 avoidable, 1 no clear answer". */
export function countsLine(counts: readonly VerdictCount[]): string {
  return counts.map((c) => `${c.n} ${VERDICT_WORDS[c.verdict].toLowerCase()}`).join(", ");
}

const textOf = (d: DeathData) => d.reason.parts.map((p) => p.text).join("");

/** The reason every death of a row gives, word for word; null when any differs. */
export function sharedReason(deaths: readonly DeathData[]): DeathData["reason"] | null {
  const [first, ...rest] = deaths;
  if (!first || rest.some((d) => textOf(d) !== textOf(first))) return null;
  return first.reason;
}

// ---------------------------------------------------------------------------
// The health graph
// ---------------------------------------------------------------------------

/** How far before a death the graph and its events look. */
export const BEFORE_DEATH_MS = 10_000;

/** How many hits are marked beside the ones that landed last. */
const BIG_HITS = 3;

export interface GraphMark {
  kind: "hit" | "heal" | "press" | "death";
  t_ms: number;
  /** Health after it, percent; null when the log doesn't say. */
  pct: number | null;
  /** The event, or the cooldown use. */
  ref: string | null;
  /** The ability or cooldown, and its spell ID when it has one. */
  name: string;
  abilityId: number | null;
  /** Who it came from, on a heal or a cooldown used on them by someone else. */
  from: string | null;
  amount: number | null;
}

/** A cooldown use, as the timeline serves it. */
export interface Press {
  t_ms: number;
  spell_id: number;
  spell: string;
  caster: string;
  recipient?: string | null;
  ref: string;
}

const hitMark = (row: EventRow): GraphMark => ({
  kind: "hit",
  t_ms: row.t_ms,
  pct: row.hp_pct ?? null,
  ref: row.ref,
  name: row.ability ?? "Unknown",
  abilityId: row.ability_id ?? null,
  from: null,
  amount: row.amount ?? null,
});

/** The damage row of the killing blow: the last hit on them by what the death names, else their last hit. */
export function killingHit(rows: readonly EventRow[], death: Pick<DeathData, "t_ms">, name: string): EventRow | null {
  const hits = rows.filter((r) => r.type === "damage" && r.target === name && r.t_ms <= death.t_ms);
  const killer = rows.find((r) => r.type === "death" && r.target === name && r.t_ms === death.t_ms);
  const by = killer?.ability_id == null ? undefined : hits.findLast((r) => r.ability_id === killer.ability_id);
  return by ?? hits.at(-1) ?? null;
}

/**
 * What the graph marks, in time order: the hits that landed last (within `togetherMs` of the killing one), the
 * biggest hit of each of the three other abilities that hit hardest, the biggest heal, the cooldowns used by them or
 * on them, and the death.
 */
export function graphMarks(
  rows: readonly EventRow[],
  presses: readonly Press[],
  death: Pick<DeathData, "t_ms" | "ref" | "killer_name">,
  name: string,
  togetherMs: number,
): GraphMark[] {
  const hits = rows.filter((r) => r.type === "damage" && r.target === name && r.t_ms <= death.t_ms && (r.amount ?? 0) > 0);
  const kill = killingHit(rows, death, name);
  const last = kill ? hits.filter((r) => Math.abs(kill.t_ms - r.t_ms) <= togetherMs) : [];
  const largest = new Map<number | string, EventRow>();
  for (const r of hits) {
    if (last.includes(r)) continue;
    const key = r.ability_id ?? r.ability ?? "";
    if ((largest.get(key)?.amount ?? -1) < r.amount!) largest.set(key, r);
  }
  const big = [...largest.values()].sort((a, b) => b.amount! - a.amount!).slice(0, BIG_HITS);
  const together = [...last].sort((a, b) => (b.amount ?? 0) - (a.amount ?? 0)).slice(0, BIG_HITS);
  const heal = rows
    .filter((r) => r.type === "heal" && r.target === name && r.t_ms <= death.t_ms && (r.amount ?? 0) > 0)
    .reduce<EventRow | null>((a, r) => (a && a.amount! >= r.amount! ? a : r), null);

  const marks: GraphMark[] = [...big, ...together].map(hitMark);
  if (heal) marks.push({ ...hitMark(heal), kind: "heal", from: heal.source ?? null });
  for (const p of presses) {
    if (p.t_ms < death.t_ms - BEFORE_DEATH_MS || p.t_ms > death.t_ms) continue;
    const theirs = p.caster === name && (!p.recipient || p.recipient === name);
    if (!theirs && p.recipient !== name) continue;
    marks.push({
      kind: "press",
      t_ms: p.t_ms,
      pct: null,
      ref: p.ref,
      name: p.spell,
      abilityId: p.spell_id,
      from: p.caster === name ? null : p.caster,
      amount: null,
    });
  }
  marks.sort((a, b) => a.t_ms - b.t_ms);
  marks.push({
    kind: "death",
    t_ms: death.t_ms,
    pct: 0,
    ref: death.ref,
    name: death.killer_name ?? "Unknown",
    abilityId: null,
    from: null,
    amount: null,
  });
  return marks;
}
