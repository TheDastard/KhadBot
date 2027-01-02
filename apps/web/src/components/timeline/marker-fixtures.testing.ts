// apps/web/src/components/timeline/marker-fixtures.testing.ts
//
// A made-up pull and its casts, shared by the marker tests.

import type { PullTimelineData } from "./queries";

export const R = "ev:TEST:15";

export type Cast = PullTimelineData["cooldowns"][number];
let castN = 0;
/** A cast row with the fields a test doesn't care about filled in. */
export function cast(over: Partial<Cast> & Pick<Cast, "t_ms" | "spell_id">): Cast {
  castN += 1;
  return {
    spell: `Spell ${over.spell_id}`,
    caster: "A",
    category: "defensive",
    target: "raid",
    role: null,
    end_ms: null,
    recipient: null,
    ref: `${R}:cd:${over.spell_id}:${castN}`,
    ...over,
  };
}

export function sample(): PullTimelineData {
  return {
    pull_key: "TEST:15",
    ref: `${R}:pull`,
    duration_ms: 100_000,
    cutoff_ms: 80_000,
    phases: [{ id: "p1", name: "Stage One", start_ms: 0, end_ms: 100_000 }],
    deaths: [
      { t_ms: 50_000, name: "Kouw", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
      { t_ms: 20_000, name: "Mortamur", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
      { t_ms: 90_000, name: "Late", after_cutoff: true, ref: `${R}:death:3`, personals_ready: [] },
    ],
    mechanics: [
      { mechanic_id: "quiet", name: null, cluster: 1, t_ms: 20_000, end_ms: 21_000, hits: 9, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:quiet` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 1, t_ms: 20_000, end_ms: 25_000, hits: 3, failures: 2, failed_players: [], blame_state: "beyond_reach", ref: `${R}:mech:caustic_waves` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 2, t_ms: 60_000, end_ms: 61_000, hits: 3, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:caustic_waves` },
    ],
    cooldowns: [
      { t_ms: 30_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:1` },
      { t_ms: 31_000, spell_id: 29166, spell: "Innervate", caster: "B", category: "utility", target: "external", role: "mana", end_ms: null, recipient: "C", ref: `${R}:cd:29166:1` },
      { t_ms: 70_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:2` },
    ],
    windows: [{ t_ms: 50_000, end_ms: 50_000, window_id: "rots", name: "Rage of the Shackled", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:rots:1` }],
    burns: [],
    failures: [],
    dispels: [],
    damage_taken_per_s: [],
    tank_holds: [], taunts: [], healing_per_s: [],
  };
}

/** A pull with a cast in every lane, two windows and two deaths. */
export function lanes(): PullTimelineData {
  const data = sample();
  data.deaths = [
    { t_ms: 54_000, name: "Tank", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
    { t_ms: 90_000, name: "Mage", after_cutoff: true, ref: `${R}:death:2`, personals_ready: [] },
  ];
  data.windows = [
    { t_ms: 50_000, end_ms: 50_000, window_id: "pulse", name: "Pulse", occurrence: 1, covered: true, defensive_cooldowns_active: [97462], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:pulse:1` },
    { t_ms: 80_000, end_ms: 80_000, window_id: "pulse", name: "Pulse", occurrence: 2, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:pulse:2` },
  ];
  data.cooldowns = [
    cast({ t_ms: 2_000, spell_id: 2825, spell: "Bloodlust", caster: "Sham", category: "offensive", target: "raid", end_ms: 42_000, ref: `${R}:cd:2825:1` }),
    cast({ t_ms: 45_000, spell_id: 97462, spell: "Rallying Cry", caster: "War", end_ms: 55_000, ref: `${R}:cd:97462:1` }),
    cast({ t_ms: 48_000, spell_id: 62618, spell: "Power Word: Barrier", caster: "Pri", end_ms: null, ref: `${R}:cd:62618:1` }),
    cast({ t_ms: 52_000, spell_id: 102342, spell: "Ironbark", caster: "Dru", target: "external", recipient: "Tank", end_ms: 64_000, ref: `${R}:cd:102342:1` }),
    cast({ t_ms: 56_000, spell_id: 20484, spell: "Rebirth", caster: "Dru", category: "utility", target: "external", role: "resurrect", recipient: "Tank", ref: `${R}:cd:20484:1` }),
    cast({ t_ms: 10_000, spell_id: 1719, spell: "Recklessness", caster: "War", category: "offensive", target: "personal", end_ms: 22_000, ref: `${R}:cd:1719:1` }),
    cast({ t_ms: 40_000, spell_id: 871, spell: "Shield Wall", caster: "Tank", target: "personal", end_ms: 48_000, ref: `${R}:cd:871:1` }),
    cast({ t_ms: 60_000, spell_id: 45438, spell: "Ice Block", caster: "Mage", target: "personal", end_ms: 70_000, ref: `${R}:cd:45438:1` }),
    cast({ t_ms: 30_000, spell_id: 29166, spell: "Innervate", caster: "Dru", category: "utility", target: "external", role: "mana", recipient: "Pri", ref: `${R}:cd:29166:1` }),
  ];
  return data;
}
