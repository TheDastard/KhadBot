// apps/web/src/components/deaths/fixtures.ts
//
// Deaths as the API serves them, made up for the tests.

import type { DeathData, DeathsData } from "./queries";

const sentence = (text: string): DeathData["reason"] => ({
  parts: [{ text, kind: "text", id: null, t_ms: null, value: null }],
  refs: [],
});

export function death(n: number, over: Partial<DeathData> = {}): DeathData {
  return {
    ref: `ev:A:1:death:${n}`,
    t_ms: n * 10_000,
    player: { actor_id: n, name: `P${n}` },
    tank: false,
    life: 1,
    killer: { kind: "mechanic", id: "waves" },
    killer_name: "Caustic Waves",
    group: "before",
    verdict: "avoidable",
    reason: sentence(`Reason ${n}.`),
    time: { answer: "yes", below_ms: 4000, before_pct: null, blows: null, blows_amount: null, sentences: [sentence("Time.")] },
    ready: { answer: "no", life_too_short: false, build_known: true, personals: [], externals: [], sentences: [sentence("Ready.")] },
    hit: { answer: "avoidable", shares: [], window: null, sentences: [sentence("Hit.")] },
    ...over,
  } as DeathData;
}

export function pullDeaths(deaths: DeathData[], over: Partial<DeathsData> = {}): DeathsData {
  const judged = deaths.filter((d) => d.verdict !== null).length;
  return {
    pull_key: "A:1",
    outcome: "wipe",
    has_encounter_file: true,
    judged_to_ms: null,
    limits: { low_pct: 90, together_ms: 100, fold_ms: 1500 },
    counts: {
      before: 0, collapse: 0, after: 0, avoidable: 0, raid: 0, survivable: 0, check: 0, none: 0,
      not_judged: deaths.length - judged, short_ready: 0, proc_only: 0, externals_ready: 0,
    },
    deaths,
    ...over,
  } as DeathsData;
}
