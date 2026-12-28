import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import type { PullOverviewData } from "@/lib/queries";

import { coverageExplanation } from "./coverage-badge";
import { buildNames } from "./names";
import { PullDetails } from "./pull-details";

vi.mock("@/lib/focus", () => ({ useFocusFull: () => false }));

afterEach(cleanup);

const abilities = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ ability_id: 100 + i, name: `Hit ${i + 1}`, damage: 1000 - i, share_pct: 1 }));

function show(unregistered: PullOverviewData["unregistered"]) {
  const overview = {
    outcome: "wipe",
    duration_ms: 120_000,
    boss_pct: 20,
    boss_hp_pct: 30,
    phase_reached: null,
    coverage: "partial",
    cutoff_ms: null,
    anomalies: [],
    unregistered,
  } as unknown as PullOverviewData;
  render(
    <TooltipProvider>
      <PullDetails fight={1} overview={overview} names={buildNames(undefined, undefined)} total={0} before={null} open onOpenChange={() => {}}>
        <button type="button">Details</button>
      </PullDetails>
    </TooltipProvider>,
  );
  return screen.getByTestId("section-unregistered");
}

describe("unregistered abilities", () => {
  it("lists every one, folding those past the eighth", () => {
    const section = show(abilities(12));
    expect(section.querySelectorAll("[data-unregistered]")).toHaveLength(12);
    const fold = section.querySelector("details")!;
    expect(fold.open).toBe(false);
    expect(within(fold).getByText("4 more, each smaller than these")).toBeTruthy();
    expect(fold.querySelectorAll("[data-unregistered]")).toHaveLength(4);
  });

  it("folds nothing for one more than eight", () => {
    const section = show(abilities(9));
    expect(section.querySelectorAll("[data-unregistered]")).toHaveLength(9);
    expect(section.querySelector("details")).toBeNull();
  });

  it("says in the badge's tooltip how many it leaves out", () => {
    expect(coverageExplanation("partial", abilities(7))).toMatch(/Hit 5 1(\.0)?%, and 2 more$/);
    expect(coverageExplanation("partial", abilities(5))).not.toContain("more");
  });
});
