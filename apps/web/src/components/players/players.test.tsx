import { cleanup, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/2/players",
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

const mechanics = vi.fn();
const casts = vi.fn();
const deaths = vi.fn();
vi.mock("@/components/mechanics/queries", async (original) => ({
  ...(await original<typeof import("@/components/mechanics/queries")>()),
  usePullMechanics: () => mechanics(),
}));
vi.mock("@/components/deaths/queries", () => ({ usePullDeathVerdicts: () => deaths() }));
vi.mock("@/components/throughput/queries", () => ({ usePullDamageTaken: () => ({ data: undefined, isError: false }) }));
vi.mock("@/lib/queries", async (original) => ({
  ...(await original<typeof import("@/lib/queries")>()),
  usePlayers: () => ({ data: { players: [1, 2, 3, 9].map((id) => ({ id, name: ["", "Ann", "Bea", "Cal", "", "", "", "", "", "Zed"][id], class_name: "Mage" })) } }),
  usePullTimeline: () => ({ data: timeline(casts()), isPending: false }),
}));
vi.mock("@/components/pull/queries", async (original) => ({
  ...(await original<typeof import("@/components/pull/queries")>()),
  useEncounterNames: () => ({ data: { mechanic_info: { waves: { fix: { text: "Step out of the waves.", authored: true } } } } }),
}));
vi.mock("@/components/summary/deaths", () => ({ usePullDeaths: () => [] }));
vi.mock("@/components/timeline/slice", () => ({
  TimelineSlice: ({ lanes }: { lanes: { only?: string } }) => <div data-testid="slice" data-only={lanes.only} />,
}));

const PLAYERS = [player(1, "Ann", "tank"), player(2, "Bea", "damage"), player(3, "Cal")];
const WAVES = mechanic(
  "waves",
  "Waves",
  [{ actor_id: 2, failures: 3, occurrences: 3, chances: 15, stand_out: 3, failed_damage: 2_200_000 }],
  [[reading(2, 1, "repeat")], [reading(2, 1, "repeat")], [reading(2, 1, "repeat")]],
);

const pull = {
  code: "A",
  fight: 2,
  full: false,
  group: { encounter_id: 1, difficulty: 5 },
  digest: { outcome: "wipe", cutoff_ms: 90_000 },
  names: buildNames({ mechanics: { waves: "Waves" }, mechanic_verified: {}, mechanic_info: {} } as unknown as EncounterNamesData, undefined),
} as unknown as PullValue;

const show = (subject: string | null) =>
  render(
    <TooltipProvider>
      <PullProvider value={pull}>
        <PlayersPage subject={subject} />
      </PullProvider>
    </TooltipProvider>,
  );

beforeEach(() => {
  window.history.replaceState(null, "", "/r/A/p/2/players");
  casts.mockReturnValue([cast("Bea", "Cloak", 2, 15_000, { health_pct: 4.2 })]);
  mechanics.mockReturnValue({ data: pullMechanics(PLAYERS, [WAVES]), isError: false });
  deaths.mockReturnValue({ data: pullDeaths([death(2, { verdict: "survivable" })]), isPending: false });
});
afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
});

describe("the players list", () => {
  it("has a group per role, the unknown one apart, and a name that opens the player's page", () => {
    show(null);
    const table = screen.getByTestId("players-table");
    expect(within(table).getAllByRole("rowheader").map((r) => r.textContent)).toEqual(["Tanks", "Ann", "Damage", "Bea", "Role not known", "Cal"]);
    expect([...table.querySelectorAll("tbody")].map((b) => b.dataset.group)).toEqual(["tank", "damage", "unknown"]);
    expect(within(table).getByRole("link", { name: "Bea" }).getAttribute("href")).toBe("/r/A/p/2/players/2");
    expect(screen.getByTestId("roles-unknown").textContent).toContain("The role of 1 player isn't known");
    expect(within(table).getAllByRole("columnheader").map((c) => c.textContent)).toEqual([
      "Player",
      "Failures",
      "Damage from failed mechanics",
      "Death",
    ]);
  });

  it("leaves out the columns without data rather than drawing them empty", () => {
    mechanics.mockReturnValue({ data: pullMechanics(PLAYERS, [], {}, { has_encounter_file: false }), isError: false });
    deaths.mockReturnValue({ data: pullDeaths([]), isPending: false });
    show(null);
    expect(within(screen.getByTestId("players-table")).getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Player"]);
    expect(screen.queryByTestId("players-totals")).toBeNull();
  });

  it("marks the focus player's row and hides no one", () => {
    window.history.replaceState(null, "", "/r/A/p/2/players?follow=3");
    show(null);
    expect(document.querySelector("[data-focus-player]")?.getAttribute("data-player")).toBe("3");
    expect(document.querySelectorAll("[data-player]")).toHaveLength(3);
  });

  it("says when the deaths couldn't be read, and shows no death column", () => {
    deaths.mockReturnValue({ data: undefined, isPending: false, refetch: () => {} });
    show(null);
    expect(screen.getByText(/deaths couldn't be read/)).toBeTruthy();
    expect(within(screen.getByTestId("players-table")).queryByText("Death")).toBeNull();
  });
});

describe("a player's page", () => {
  it("says what to work on, their death's verdict, failures over chances and what each cast met", () => {
    show("2");
    expect(screen.getByTestId("player-answer").textContent).toBe("Bea died at 0:20 to Caustic Waves.");
    const work = screen.getByTestId("player-work");
    expect([...work.querySelectorAll("li")].map((li) => li.dataset.work)).toEqual(["ev:A:1:death:2", "waves"]);
    expect(work.textContent).toContain("Failed 3 of 15 times. They failed it again and again.");
    expect(work.textContent).toContain("Next pull: Step out of the waves.");
    const died = screen.getByTestId("player-deaths");
    expect(died.textContent).toContain("Reason 2.");
    expect(died.querySelector("[data-verdict]")?.textContent).toBe("Survivable");
    expect(screen.getByTestId("player-failures").textContent).toContain("3 of 15 times");
    expect(screen.getByTestId("player-cooldowns").textContent).toContain("used 1");
    expect(screen.getByTestId("player-cooldowns").textContent).toContain("cast at 4% health, up for Nova #2");
  });

  it("reads Nothing stands out this pull. for a player with nothing over the limits", () => {
    show("3");
    expect(screen.getByTestId("player-answer").textContent).toBe("Nothing stands out this pull.");
    expect(screen.getByTestId("player-work").textContent).toContain("Nothing stands out this pull.");
    expect(screen.queryByTestId("player-deaths")).toBeNull();
    expect(screen.getByTestId("player-figures").textContent).toContain("Mage, role not known");
  });

  it("says no health for a cast the log gives none", () => {
    casts.mockReturnValue([cast("Bea", "Cloak", 2, 15_000, { health_pct: null })]);
    show("2");
    const card = screen.getByTestId("player-cooldowns").textContent;
    expect(card).toContain("up for Nova #2");
    expect(card).not.toContain("health");
  });

  it("gives a healer with a raid cooldown their own lanes", () => {
    mechanics.mockReturnValue({ data: pullMechanics([player(1, "Ann", "tank"), player(2, "Bea", "healer")], [WAVES]), isError: false });
    casts.mockReturnValue([cast("Bea", "Hymn", 4, 20_000, { target: "raid" })]);
    show("2");
    expect(within(screen.getByTestId("player-lanes")).getByTestId("slice").dataset.only).toBe("Bea");
  });

  it("steps to the players beside them in the list's order", () => {
    show("2");
    const nav = screen.getByTestId("player-nav");
    expect(nav.querySelector('[data-nav="previous"]')?.getAttribute("href")).toBe("/r/A/p/2/players/1");
    expect(nav.querySelector('[data-nav="next"]')?.getAttribute("href")).toBe("/r/A/p/2/players/3");
  });

  it("shows the list under a line when the player wasn't in the pull", () => {
    show("9");
    expect(screen.getByText("Zed wasn't in this pull.")).toBeTruthy();
    expect(screen.getByTestId("players-list")).toBeTruthy();
  });
});
