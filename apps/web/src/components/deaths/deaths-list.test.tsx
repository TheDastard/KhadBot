import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { buildNames } from "@/components/pull/names";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { Checks } from "./checks";
import { DeathsList } from "./deaths-list";
import { death, pullDeaths } from "./fixtures";
import { forgetLists } from "./list-state";
import type { DeathsData } from "./queries";

vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/1/deaths",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/queries", () => ({
  queryKeys: { pull: () => [] },
  usePlayers: () => ({ data: undefined }),
  useSpellIcons: () => ({ data: undefined }),
}));
vi.mock("@/components/summary/queries", () => ({ usePullStory: () => ({ isPending: false, data: undefined }) }));
vi.mock("@/components/summary/deaths", () => ({ usePullDeaths: () => [] }));

afterEach(() => {
  cleanup();
  forgetLists();
});

const pull = {
  code: "A",
  fight: 1,
  full: false,
  digest: { deaths: [], mechanics: [] },
  names: buildNames({ mechanics: { waves: "Caustic Waves" } } as unknown as EncounterNamesData, undefined),
} as unknown as PullValue;

const show = (data: DeathsData, full = false) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...pull, full }}>
        <DeathsList data={data} />
      </PullProvider>
    </TooltipProvider>,
  );

const together = [
  death(1, { t_ms: 1000, verdict: "raid", group: "collapse" }),
  death(2, { t_ms: 1200, verdict: "none", group: "collapse" }),
  death(3, { t_ms: 90_000, verdict: null, group: "after", reason: death(3).reason }),
];

describe("DeathsList", () => {
  it("says a folded row's verdicts differ rather than showing one, and opens to each with its own", () => {
    show(pullDeaths(together));
    const fold = screen.getByTestId("fold-verdict");
    expect(fold.textContent).toBe("Verdicts differ");
    expect(screen.queryByText("No clear answer")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "2 died together" }));
    const rows = within(screen.getByRole("list", { name: "The 2 deaths" })).getAllByRole("listitem");
    expect(rows.map((r) => r.querySelector("[data-verdict]")?.textContent)).toEqual(["Raid problem", "No clear answer"]);
  });

  it("keeps what was opened when the list comes back", () => {
    show(pullDeaths(together));
    fireEvent.click(screen.getByRole("button", { name: "2 died together" }));
    cleanup();
    show(pullDeaths(together));
    expect(screen.getByRole("button", { name: "2 died together" }).getAttribute("aria-expanded")).toBe("true");
  });

  it("folds away the unjudged deaths, says why once, and gives them no verdict", () => {
    show(pullDeaths(together));
    const group = screen.getByTestId("deaths-after");
    expect(within(group).getByTestId("after-why").textContent).toContain("Reason 3.");
    expect(within(group).queryByRole("listitem")).toBeNull();
    fireEvent.click(within(group).getByRole("button", { name: "Show 1 death" }));
    const row = within(group).getByRole("listitem");
    expect(row.querySelector("[data-verdict]")).toBeNull();
    expect(within(row).queryByTestId("death-reason")).toBeNull();
    cleanup();
    forgetLists();
    show(pullDeaths(together), true);
    expect(within(screen.getByTestId("deaths-after")).getByRole("listitem")).toBeTruthy();
  });

  it("says when no one died, and that a boss without rules can blame no one", () => {
    show(pullDeaths([]));
    expect(screen.getByText("No one died on this pull.")).toBeTruthy();
    expect(screen.queryByText(/No rules for this boss/)).toBeNull();
    cleanup();
    show(pullDeaths([death(1, { verdict: "none" })], { has_encounter_file: false }));
    expect(screen.getByText(/No rules for this boss yet/)).toBeTruthy();
  });
});

describe("Checks", () => {
  it("is the same three questions in the same order whatever the answers", () => {
    for (const d of together) {
      render(
        <PullProvider value={pull}>
          <Checks death={d} />
        </PullProvider>,
      );
      expect(screen.getAllByRole("term").map((t) => t.textContent)).toEqual([
        "Was there time?",
        "Was anything ready?",
        "Was the hit avoidable or foreseeable?",
      ]);
      cleanup();
    }
  });
});
