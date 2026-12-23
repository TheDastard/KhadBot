import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";

import { SummaryPage } from "./summary-page";
import { glued } from "./words";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/r/A/p/2", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: { players: [{ id: 7, name: "Teppic", class_name: "Rogue" }] } }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: undefined }),
}));
vi.mock("@/lib/capabilities", () => ({ useFeature: () => false }));
vi.mock("@/components/pull/queries", () => ({ usePullFindings: () => ({ data: undefined, isPending: false, isError: false }) }));

const story = vi.fn();
vi.mock("./queries", () => ({
  usePullStory: () => story(),
  useRaidHealth: () => ({ data: { kind: "raid", players: 2, avg_pct: [100, 50], alive: [2, 1] }, isPending: false }),
  useBossMechanics: () => ({ data: undefined, isError: false }),
}));

const text = (t: string) => ({ text: t, kind: "text" });
const LOST = {
  basis: "cause",
  cause: "mechanic",
  sure: false,
  short: "Malignance",
  sources: [],
  verdict: {
    parts: [
      text("Probably lost to "),
      { text: "Malignance", kind: "mechanic", id: "malignance" },
      text(" at "),
      { text: "1:52.7", kind: "time", t_ms: 112_700 },
      text("."),
    ],
    refs: ["ev:A:2:death:1"],
  },
  detail: [],
  steps: [
    {
      t_ms: 112_700,
      group: "cause",
      subject: { kind: "mechanic", id: "malignance" },
      sentences: [
        {
          parts: [
            { text: "Teppic", kind: "player", id: "7" },
            text(" and "),
            { text: "Novic", kind: "player", id: "8" },
            text(" were hit."),
          ],
          refs: ["ev:A:2:death:1", "ev:A:2:event:4"],
        },
      ],
    },
  ],
  after: [],
  changes: [],
};

const pulls = [1, 2].map((fight) => ({
  fight,
  label: `P${fight}`,
  outcome: "wipe",
  boss_pct: 40 + fight,
  duration_ms: 120_000,
  first_death: null,
  cause: null,
  cause_state: fight === 1 ? "pending" : "stale",
}));
const value = {
  code: "A",
  fight: 2,
  full: false,
  names: buildNames(undefined, undefined),
  group: { encounter_id: 1, difficulty: 5, pulls },
  digest: {
    outcome: "wipe",
    duration_ms: 120_000,
    cutoff_ms: null,
    coverage: "full",
    deaths: [{ ref: "ev:A:2:death:1", t_ms: 112_700, name: "Teppic", after_cutoff: false }],
  },
} as unknown as PullValue;

const show = (over: Partial<PullValue["digest"]> = {}) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...value, digest: { ...value.digest, ...over } as PullValue["digest"] }}>
        <SummaryPage />
      </PullProvider>
    </TooltipProvider>,
  );

beforeEach(() => story.mockReturnValue({ data: LOST, isPending: false }));
afterEach(cleanup);

describe("SummaryPage", () => {
  it("makes each time, mechanic and player usable, in the story's own words", () => {
    show();
    const verdict = screen.getByTestId("summary-verdict");
    expect(verdict.textContent).toContain("Probably lost to Malignance at 1:52.7.");
    expect(within(verdict).getByRole("button", { name: /1:52.7/ }).getAttribute("data-time-ref")).toBe("ev:A:2:death:1");
    expect(within(verdict).getByRole("link", { name: "Malignance" }).getAttribute("href")).toBe("/r/A/p/2/mechanics/malignance");
    const steps = screen.getByTestId("summary-steps");
    // A player who died opens that death; one who lived, Mechanics.
    expect(within(steps).getByRole("link", { name: "Teppic" }).getAttribute("href")).toBe("/r/A/p/2/deaths/1");
    expect(within(steps).getByRole("link", { name: "Novic" }).getAttribute("href")).toBe("/r/A/p/2/mechanics");
    expect(steps.textContent).toContain("Probable cause");
  });

  it("holds back the records after the first until asked", () => {
    show();
    const steps = screen.getByTestId("summary-steps");
    expect(steps.querySelectorAll("a[data-ref]")).toHaveLength(1);
    fireEvent.click(within(steps).getByRole("button", { name: "Show 1 more record" }));
    expect(steps.querySelectorAll("a[data-ref]")).toHaveLength(2);
  });

  it("compares under this story's cause, and never passes a pull not worked out off as no clear cause", () => {
    show();
    const against = screen.getByTestId("summary-against");
    expect(against.querySelector('[data-lost-to="this"]')?.textContent).toBe("Probably Malignance");
    expect(against.textContent).toContain("Cause not worked out yet");
    expect(against.textContent).not.toContain("No clear cause");
  });

  it("says why a boss without rules has nothing to change", () => {
    show({ coverage: "none" });
    expect(screen.getByTestId("summary-changes").textContent).toContain("no rules for this boss yet");
  });

  it("is a verdict alone on a reset", () => {
    story.mockReturnValue({
      data: { ...LOST, basis: "short", short: "Reset", steps: [], verdict: { parts: [text("Over in 0:19.4.")], refs: [] } },
      isPending: false,
    });
    show();
    expect(screen.getByTestId("summary-verdict").textContent).toBe("Over in 0:19.4.");
    for (const id of ["steps", "chart", "changes", "against"]) expect(screen.queryByTestId(`summary-${id}`)).toBeNull();
  });

  it("keeps the page's shape while the story loads, and offers another try when it fails", () => {
    story.mockReturnValue({ data: undefined, isPending: true });
    show();
    expect(screen.getByRole("status", { name: "Working out what ended the pull" })).toBeTruthy();
    cleanup();
    const refetch = vi.fn();
    story.mockReturnValue({ data: undefined, isPending: false, error: new Error("no"), refetch });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("reads the chart out by keyboard", () => {
    show();
    const chart = screen.getByRole("slider");
    fireEvent.keyDown(chart, { key: "End" });
    expect(screen.getByTestId("chart-readout").textContent).toBe("0:01: 50% average health, 1 of 2 alive");
  });
});

it("keeps the punctuation around a time on its line, changing no word", () => {
  const parts = [text("fell to 59% ("), { text: "1:48", kind: "time", t_ms: 1 }, text("). Then.")] as Parameters<typeof glued>[0];
  const out = glued(parts);
  expect(out[1]).toMatchObject({ before: "(", after: ")." });
  expect(out.map((g) => g.before + g.part.text + g.after).join("")).toBe("fell to 59% (1:48). Then.");
});
