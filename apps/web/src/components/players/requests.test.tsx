import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { death, pullDeaths } from "@/components/deaths/fixtures";
import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { cast, mechanic, player, pullMechanics, reading, timeline } from "./fixtures";
import { PlayersPage } from "./players-page";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/r/A/p/2/players/2", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/components/summary/deaths", () => ({ usePullDeaths: () => [] }));
vi.mock("@/components/timeline/slice", () => ({ TimelineSlice: () => <div data-testid="slice" /> }));

const get = vi.fn();
vi.mock("@/lib/api", () => ({ api: () => ({ GET: get }) }));

const PLAYERS = [player(1, "Ann", "tank"), player(2, "Bea", "healer")];
const WAVES = mechanic(
  "waves",
  "Waves",
  [{ actor_id: 2, failures: 3, occurrences: 3, chances: 15, stand_out: 3, failed_damage: 100 }],
  [[reading(2, 1, "repeat")]],
);

/** `n` casts of each kind the page lists: personals, externals, raid cooldowns and offensives. */
const casts = (n: number) =>
  Array.from({ length: n }, (_, i) => [
    cast("Bea", "Fade", 2, 1_000 * i),
    cast("Bea", "Life", 3, 1_000 * i + 100, { target: "external", recipient: "Ann" }),
    cast("Bea", "Hymn", 4, 1_000 * i + 200, { target: "raid" }),
    cast("Bea", "Power", 5, 1_000 * i + 300, { category: "offensive" }),
  ]).flat();

const pull = {
  code: "A",
  fight: 2,
  full: false,
  group: { encounter_id: 1, difficulty: 5 },
  digest: { outcome: "wipe", cutoff_ms: 90_000 },
  names: buildNames({ mechanics: { waves: "Waves" }, mechanic_verified: {}, mechanic_info: {} } as unknown as EncounterNamesData, undefined),
} as unknown as PullValue;

/** The paths a player's page asks the API for, once everything has arrived. */
async function asked(n: number): Promise<string[]> {
  const answers: Record<string, unknown> = {
    "/v1/reports/{code}/pulls/{fight}/mechanics": pullMechanics(PLAYERS, [WAVES]),
    "/v1/reports/{code}/pulls/{fight}/deaths": pullDeaths([death(2)]),
    "/v1/reports/{code}/pulls/{fight}/timeline": timeline(casts(n)),
    "/v1/reports/{code}/pulls/{fight}/damage-taken": { casts: [] },
    "/v1/reports/{code}/players": { players: [] },
    "/v1/encounters/{encounter_id}/names": { mechanic_info: {} },
  };
  get.mockReset().mockImplementation((path: string) =>
    Promise.resolve({ data: answers[path] ?? {}, response: new Response(null, { status: 200 }) }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <PullProvider value={pull}>
          <PlayersPage subject="2" />
        </PullProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  await screen.findByTestId("player-cooldowns");
  await waitFor(() => {
    expect(document.querySelectorAll("[data-cast]")).toHaveLength(4 * n);
    expect(client.isFetching()).toBe(0);
  });
  const paths = get.mock.calls.map((c) => c[0] as string).sort();
  cleanup();
  client.clear();
  return paths;
}

afterEach(cleanup);

it("makes the same requests for a player's page however many casts there are", async () => {
  const one = await asked(1);
  expect(one).toEqual([
    "/v1/encounters/{encounter_id}/names",
    "/v1/reports/{code}/players",
    "/v1/reports/{code}/pulls/{fight}/damage-taken",
    "/v1/reports/{code}/pulls/{fight}/deaths",
    "/v1/reports/{code}/pulls/{fight}/mechanics",
    "/v1/reports/{code}/pulls/{fight}/timeline",
  ]);
  expect(await asked(30)).toEqual(one);
});
