// apps/web/src/components/panel/views/test-setup.tsx
//
// What the view tests share: the API reads they stand in for, an encounter's names, a mechanic record and the render
// wrapper. A test file mocks a module with `vi.mock(path, async () => (await import("./test-setup")).theMock)`.

import { render } from "@testing-library/react";

import { buildNames } from "@/components/pull/names";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import type { RecordOf } from "../parts";

export const navigationMock = {
  usePathname: () => "/r/A/p/1",
  useSearchParams: () => new URLSearchParams(),
};

export const queriesMock = {
  usePlayers: () => ({ data: undefined }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({
    data: {
      duration_ms: 300_000,
      phases: [
        { id: "p1", name: "One", start_ms: 0, end_ms: 150_000 },
        { id: "p2", name: "Two", start_ms: 150_000, end_ms: 300_000 },
      ],
    },
  }),
};

export const pullQueriesMock = {
  useLazyOverview: () => ({
    data: {
      deaths: [
        { ref: "ev:A:1:death:3", name: "Fay", phase_id: "p1", mechanic_ids: ["rage"], t_ms: 75_600 },
        { ref: "ev:A:1:death:4", name: "Gus", phase_id: null, mechanic_ids: ["waves"], t_ms: 90_000 },
        { ref: "ev:A:1:death:5", name: "Hal", phase_id: null, mechanic_ids: ["rage"], t_ms: 242_300 },
      ],
      windows: [
        { ref: "ev:A:1:win:rots:1", window_id: "rots", occurrence: 1, t_ms: 135_500, covered: true, defensive_cooldowns_active: [357170, 196718], ready_unused: [] },
        { ref: "ev:A:1:win:rots:2", window_id: "rots", occurrence: 2, t_ms: 284_542, covered: false, defensive_cooldowns_active: [], ready_unused: [] },
        {
          ref: "ev:A:1:win:rots:3",
          window_id: "rots",
          occurrence: 3,
          t_ms: 573_700,
          covered: false,
          defensive_cooldowns_active: [],
          ready_unused: [{ player: "Novic", spell_id: 47788, spell_name: "Guardian Spirit", known_by: "cast" }],
        },
        { ref: "ev:A:1:win:other:1", window_id: "other", occurrence: 1, t_ms: 60_000, covered: true, defensive_cooldowns_active: [64843], ready_unused: [] },
      ],
    },
  }),
  useReportAbilities: () => ({
    data: {
      code: "A",
      abilities: [
        { id: 1301007, name: "Unchecked Rage", icon: null },
        { id: 1302000, name: "Venom", icon: null },
      ],
    },
  }),
};

export const ENCOUNTER = {
  encounter_id: 1,
  difficulty: 4,
  difficulty_name: "heroic",
  encounter_name: "Boss",
  phases: { p1: { name: "Stage One: Start", short_name: "Stage One" } },
  mechanics: { rage: "Unchecked Rage", waves: "Caustic Waves" },
  mechanic_descriptions: { rage: "The boss hits the raid when nobody is in melee." },
  mechanic_verified: { rage: false, waves: true },
  mechanic_info: {
    rage: {
      ability_ids: [1301007, 1301009],
      icon_ability_id: 1301007,
      kind: "avoidable",
      severity: "high",
      failure_summary: "Every occurrence is a failure, charged to whoever last held the NPC's aggro.",
      fix: null,
    },
    waves: { ability_ids: [1301100], icon_ability_id: 1301100, kind: "avoidable", severity: "medium", failure_summary: null, fix: null },
  },
  damage_windows: {},
  burn_windows: {},
} as EncounterNamesData;
export const names = buildNames(ENCOUNTER, undefined);

export const MECH: RecordOf<"mech"> = {
  mechanic_id: "rage",
  ref: "ev:A:1:mech:rage",
  hits: 40,
  failures: 2,
  clusters: 2,
  damage_taken: 4_812_330,
  deaths_in_window: 1,
  failures_by_player: { Ana: 1, Bob: 1 },
  cluster_rows: [
    {
      cluster: 1,
      event_ref: "ev:A:1:event:812",
      t_ms: 72_400,
      end_ms: 72_900,
      hits: 20,
      failures: 1,
      damage: 1,
      players: 20,
      phase_id: "p1",
      failed_players: [],
      blamed: "Ana",
      blame_state: "beyond_reach",
      blame_dist_yd: 26.8,
      blame_reach_yd: 21,
    },
    {
      cluster: 2,
      event_ref: "ev:A:1:event:2930",
      t_ms: 242_100,
      end_ms: 242_400,
      hits: 20,
      failures: 1,
      damage: 1,
      players: 20,
      phase_id: "p1",
      failed_players: [],
      blamed: "Bob",
      blame_state: "dead",
    },
  ],
  failure_rows: [
    { failure: 1, event_ref: "ev:A:1:event:1500", t_ms: 120_300, player: "Cy", target: "Cy" },
    { failure: 2, event_ref: "ev:A:1:event:2100", t_ms: 180_000, player: null, target: "Dee" },
  ],
};

export function renderIn(node: React.ReactNode) {
  return render(<TooltipProvider>{node}</TooltipProvider>);
}
