// apps/web/src/components/throughput/fixtures.ts
//
// A made-up damage taken answer for this folder's tests: a wipe with four windows, one of each state and one after the
// wipe, two big hits and four casts. The names and IDs are the tests' own.

import type { Sentence } from "@/components/summary/queries";

import type { BigHit, DamageTakenData, DamageWindow, RaidCast, WindowCooldown } from "./queries";

export const R = "ev:A:1";

/** A sentence: plain text, or its parts. */
export function say(...parts: Array<string | Sentence["parts"][number]>): Sentence {
  const whole = parts.map((p) => (typeof p === "string" ? { text: p, kind: "text" as const } : p)) as Sentence["parts"];
  return { parts: whole, refs: [], text: whole.map((p) => p.text).join("") } as Sentence;
}

export const near = (name: string, player: string | null, over: Partial<WindowCooldown> = {}): WindowCooldown => ({
  spell_id: 1, name, player, player_id: null, ref: player ? `${R}:cd:1:1` : null, procced: false, gap_ms: null, from_cast: false, question: null, ...over,
});

export const pulse = (occurrence: number, over: Partial<DamageWindow> = {}): DamageWindow => ({
  ref: `${R}:win:pulse:${occurrence}`, window_id: "pulse", name: "Pulse", occurrence, t_ms: occurrence * 20_000, end_ms: occurrence * 20_000,
  after_wipe: false, state: "covered", active: 1, needs: 1, damage: 10, share: 0.5, health_before_pct: 90, health_low_pct: 60,
  up: [], came_after: [], ended_before: [], ready: [], on_cooldown: [], to_check: [], killed: [],
  answer: say(`A raid cooldown was up for Pulse #${occurrence}.`), detail: [], row: [say("Barrier was up.")], ...over,
});

export const bigHit = (t_ms: number, damage: number): BigHit => ({
  t_ms, from_ms: t_ms - 2_000, to_ms: t_ms + 3_000, damage, share: 1, label: `at ${t_ms}`, casts: [], sentences: [say(`Size ${damage}.`)],
});

export const raidCast = (n: number, over: Partial<RaidCast> = {}): RaidCast => ({
  ref: `${R}:cd:1:${n}`, spell_id: 1, name: "Barrier", player: "Amy", player_id: 1, t_ms: n * 10_000, end_ms: n * 10_000 + 5_000,
  after_wipe: false, kind: "between", note: "between windows", met: [], shared_with: [], ...over,
});

const asked = say("Was Hymn back? It was cast 50.0 s before.");

export const answer: DamageTakenData = {
  pull_key: "A:1", outcome: "wipe", has_encounter_file: true, windows_known: true, raid_health: 100,
  limits: { span_s: 5, big_share: 0.8, apart_s: 10, after_ms: 5_000, before_ms: 5_000 },
  answer: say("A raid cooldown was up 2 of the 3 times Pulse hit."), detail: [say("Pulse #3 killed Bea.")],
  lanes: [say("Of 4 raid cooldowns cast, 1 was up as Pulse hit.")],
  windows: [
    pulse(1),
    pulse(2, {
      state: "after", answer: say("No raid cooldown was up for Pulse #2, and one was ready."), row: [say("Barrier came 1.4 s after its first hit.")],
      came_after: [near("Barrier", "Amy", { gap_ms: 1_400 })], ready: [{ spell_id: 2, name: "Totem", players: ["Bea", "Cat"] }],
      to_check: [1, 2, 3].map((i) => near("Hymn", "Dee", { spell_id: 10 + i, gap_ms: 50_000, question: asked })),
      on_cooldown: [near("Zone", "Eve", { gap_ms: 30_000 })], ended_before: [near("Darkness", "Fay", { gap_ms: 3_500 })],
    }),
    pulse(3, { killed: [{ actor_id: 2, name: "Bea", ref: `${R}:death:1`, t_ms: 60_100 }], up: [near("Ascendance", null, { procced: true })] }),
    pulse(4, { after_wipe: true, state: "uncovered", row: [say("No raid cooldown was up.")] }),
  ],
  big_hits: [bigHit(30_000, 80), bigHit(70_000, 95)],
  casts: [
    raidCast(1, { kind: "up", note: "up for #1", met: [{ kind: "up", ref: `${R}:win:pulse:1`, t_ms: 20_000, gap_ms: null, text: "up for Pulse #1" }], shared_with: ["Bea"] }),
    raidCast(2, {
      kind: "during", note: "1.4 s into #2",
      met: [
        { kind: "during", ref: `${R}:win:pulse:2`, t_ms: 40_000, gap_ms: 1_400, text: "1.4 s into Pulse #2" },
        { kind: "before", ref: `${R}:win:pulse:3`, t_ms: 60_000, gap_ms: 900, text: "ended 0.9 s before Pulse #3" },
      ],
    }),
    raidCast(3, { end_ms: null }),
  ],
  after_wipe: { windows: 1, casts: 0, sentence: say("1 damage window hit after the wipe.") },
};
