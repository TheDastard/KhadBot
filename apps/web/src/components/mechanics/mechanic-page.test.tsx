import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { MechanicPage } from "./mechanic-page";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/2/mechanics/waves",
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
const timeline = vi.fn();
vi.mock("@/lib/queries", async (original) => ({
  ...(await original<typeof import("@/lib/queries")>()),
  usePlayers: () => ({ data: { players: [{ id: 1, name: "Fay", class_name: "Mage" }, { id: 2, name: "Gus", class_name: "Druid" }] } }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: timeline() }),
}));
vi.mock("@/components/replay/queries", () => ({ useArenaList: () => undefined }));
vi.mock("@/components/summary/deaths", () => ({ usePullDeaths: () => [] }));
const names = {
  mechanics: { waves: "Waves", vapor: "Vapor", gust: "Gust" },
  mechanic_descriptions: { waves: "Waves roll out." },
  mechanic_verified: { waves: false, vapor: true, gust: true },
  mechanic_info: {
    waves: { ability_ids: [9], icon_ability_id: 9, kind: "avoidable", severity: "low", failure_summary: "Every hit is a failure.", fix: { text: "Move.", authored: true } },
  },
} as unknown as EncounterNamesData;
vi.mock("@/components/pull/queries", () => ({ useEncounterNames: () => ({ data: names }) }));
const night = vi.fn();
vi.mock("@/components/summary/queries", () => ({ useBossMechanics: () => night() }));
const mechanics = vi.fn();
vi.mock("./queries", async (original) => ({
  ...(await original<typeof import("./queries")>()),
  usePullMechanics: () => ({ data: { has_encounter_file: true, mechanics: mechanics() }, isPending: false }),
}));
vi.mock("./mechanics-list", async (original) => ({
  ...(await original<typeof import("./mechanics-list")>()),
  MechanicsList: () => <p>the list</p>,
}));

const say = (text: string) => ({ parts: [{ text, kind: "text" }], refs: ["ev:A:2:pull"], text });
const occurrence = (n: number, outcome: string, over = {}) => ({
  n,
  ref: `ev:A:2:event:${n}`,
  t_ms: n * 10_000,
  outcome,
  after_wipe: false,
  measured: null,
  started: null,
  players: outcome === "failed" ? [{ actor_id: 1, failures: 1, failures_after_wipe: 0, reason: "repeat", hit: true, measured: null, dist_yd: null }] : [],
  ...over,
});
const WAVES = {
  mechanic_id: "waves",
  name: "Waves",
  group: "listed",
  rule: "any_hit",
  limit: { value: null, ms: null },
  basis: "all",
  charges: true,
  why_no_one: null,
  hits: 1,
  damage: 5,
  text: [say("Failed a lot.")],
  players: [],
  occurrences: [occurrence(1, "clean"), occurrence(2, "failed"), occurrence(3, "failed", { after_wipe: true })],
};
const VAPOR = { ...WAVES, mechanic_id: "vapor", name: "Vapor", group: "no_rule", rule: null, basis: null, hits: 1132, damage: 9_500_000, text: [], occurrences: [] };

const nightOf = (over = {}, state = "ready") => ({
  isError: false,
  data: {
    pulls: [1, 2, 3].map((fight) => ({
      fight,
      label: `P${fight}`,
      outcome: "wipe",
      duration_ms: 60_000,
      decided_ms: 50_000,
      state: fight === 3 ? "pending" : state,
    })),
    mechanics: [
      {
        mechanic_id: "waves",
        name: "Waves",
        basis: "all",
        summary: [say("Failed in 1 of 2 wipes.")],
        players: [{ actor_id: 1, failures: 1, failed_chances: 1, chances: 3, failed_damage: 4_000_000 }],
        occurrences: [
          { fight: 1, ...occurrence(1, "clean"), failures: 0 },
          { fight: 2, ...occurrence(1, "clean"), failures: 0 },
          { fight: 2, ...occurrence(2, "failed"), failures: 1 },
        ],
        ...over,
      },
    ],
  },
});

const pull = {
  code: "A",
  fight: 2,
  full: false,
  group: { encounter_id: 1, difficulty: 5 },
  digest: { outcome: "wipe", cutoff_ms: 50_000 },
  names: buildNames(names, undefined),
} as unknown as PullValue;
const show = (id = "waves", value: Partial<PullValue> = {}) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...pull, ...value }}>
        <MechanicPage id={id} />
      </PullProvider>
    </TooltipProvider>,
  );

beforeEach(() => {
  window.history.replaceState(null, "", "/r/A/p/2/mechanics/waves");
  mechanics.mockReturnValue([WAVES, VAPOR]);
  night.mockReturnValue(nightOf());
  timeline.mockReturnValue({
    cutoff_ms: 50_000,
    phases: [],
    dispels: [],
    mechanics: [
      {
        mechanic_id: "waves",
        failed_hits: [
          { event_ref: "ev:A:2:event:2", t_ms: 20_000, player: "Fay", place: { x: 1, y: 1, uimap_id: 7 } },
          { event_ref: "ev:A:2:event:4", t_ms: 20_100, player: "Gus", place: null },
        ],
      },
    ],
  });
});
afterEach(cleanup);

const place = (row: number, col: number) => document.querySelector<HTMLElement>(`[data-place="${row}:${col}"]`)!;

describe("a mechanic's page", () => {
  it("says what it is, that nobody checked it, how it is counted and what to do", () => {
    show();
    const page = screen.getByTestId("mechanic-page");
    expect(within(page).getByRole("heading", { name: "Waves" })).toBeTruthy();
    for (const text of ["Unverified", "Waves roll out.", "Every hit is a failure.", "Move."]) expect(within(page).getByText(text)).toBeTruthy();
    expect(screen.getByTestId("mechanic-said").textContent).toBe("Tonight: Failed in 1 of 2 wipes. This pull: Failed a lot.");
    expect(within(page).getByRole("link", { name: "All mechanics" }).getAttribute("href")).toBe("/r/A/p/2/mechanics");
    expect(within(page).getByRole("link", { name: "Next: Vapor" }).getAttribute("href")).toBe("/r/A/p/2/mechanics/vapor");
    expect(within(page).queryByRole("link", { name: /^Previous/ })).toBeNull();
  });

  it("opens this pull's moments in place and another pull's on its own page", () => {
    show();
    expect(place(1, 2).tagName).toBe("BUTTON");
    expect(place(1, 2).getAttribute("aria-label")).toBe("P2, 2nd time, 0:20.0: failed, 1 failure: Fay");
    expect(place(0, 1).getAttribute("href")).toBe("/r/A/p/1/mechanics/waves?t=10000");
    expect(place(0, 0).getAttribute("href")).toBe("/r/A/p/1/mechanics/waves");
  });

  it("is one tab stop on this pull, and moves by the arrow keys with a line saying what it is on", () => {
    show();
    const stops = () => [...document.querySelectorAll('[data-place][tabindex="0"]')].map((e) => (e as HTMLElement).dataset.place);
    expect(stops()).toEqual(["1:0"]);
    fireEvent.focus(place(1, 0));
    fireEvent.keyDown(place(1, 0), { key: "ArrowRight" });
    expect(document.activeElement).toBe(place(1, 1));
    expect(stops()).toEqual(["1:1"]);
    fireEvent.keyDown(place(1, 1), { key: "End" });
    expect(screen.getByTestId("grid-detail").textContent).toBe("P2, 2nd time, 0:20.0: failed, 1 failure: Fay");
    fireEvent.keyDown(place(1, 2), { key: "ArrowDown" });
    expect(screen.getByTestId("grid-detail").textContent).toBe("P3: Not worked out yet");
  });

  it("draws a pull that isn't worked out as that, with no mark in its row", () => {
    show();
    const row = screen.getByTestId("night-grid").querySelector<HTMLElement>("[data-fight='3']")!;
    expect(row.textContent).toBe("P3Not worked out yet");
    expect(row.querySelector("[data-mark]")).toBeNull();
    expect(screen.getByTestId("mechanic-tonight").textContent).toContain("1 of 3 pulls not worked out");
  });

  it("claims nothing about the night when no pull is worked out", () => {
    night.mockReturnValue(nightOf({ summary: [], players: [], occurrences: [] }, "stale"));
    show();
    expect(screen.getByTestId("night-grid").querySelector("tbody [data-mark]")).toBeNull();
    expect(screen.getByTestId("mechanic-who").textContent).toContain("No pull is worked out yet.");
    expect(screen.getByTestId("mechanic-who").textContent).not.toContain("Nobody");
  });

  it("never draws or says clean where the log shows only failures", () => {
    mechanics.mockReturnValue([{ ...WAVES, basis: "failures_only", occurrences: [occurrence(1, "failed")], text: [] }]);
    night.mockReturnValue(nightOf({ basis: "failures_only", occurrences: [{ fight: 2, ...occurrence(1, "failed"), failures: 1 }], summary: [] }));
    show();
    expect(document.querySelector("[data-mark=clean]")).toBeNull();
    const said = document.body.textContent!.replace("The log can't show a clean one.", "");
    expect(said).not.toMatch(/clean/i);
    expect(screen.getByTestId("grid-legend").textContent).toContain("Empty: no failure logged.");
  });

  it("puts this pull's failures first and counts its clean and late ones", () => {
    show();
    const card = screen.getByTestId("mechanic-pull");
    const times = () => [...card.querySelectorAll("[data-time]")].map((e) => (e as HTMLElement).dataset.time);
    expect(times()).toEqual(["2"]);
    expect(card.textContent).toContain("Keep failing it: Fay");
    fireEvent.click(within(card).getByRole("button", { name: "Show the clean one" }));
    expect(times()).toEqual(["1", "2"]);
    fireEvent.click(within(card).getByRole("button", { name: "Show 1 more from after the wipe" }));
    expect(new URLSearchParams(window.location.search).get("full")).toBe("1");
  });

  it("gives a rate over the night, and marks the focus player", () => {
    window.history.replaceState(null, "", "/r/A/p/2/mechanics/waves?follow=1");
    show();
    expect(screen.getByTestId("mechanic-who").textContent).toContain("1 of 34M");
    expect(screen.getByTestId("mechanic-who").querySelector("[data-focus-player]")?.textContent).toContain("Fay");
    expect(screen.getByTestId("night-grid").querySelectorAll("tbody [data-mine]")).toHaveLength(1);
    expect(screen.getByTestId("grid-legend").textContent).toContain("Fay failed it");
  });

  it("says why nobody can be charged instead of naming anyone", () => {
    mechanics.mockReturnValue([{ ...WAVES, charges: false, why_no_one: "The log shows the cast, not who should have stopped it." }]);
    show();
    expect(screen.getByTestId("mechanic-who").textContent).toContain("No one can be charged. The log shows the cast");
  });

  it("says how many hits have a place, and one line when none has", () => {
    show();
    expect(screen.getByTestId("mechanic-floor").textContent).toContain("1 of 2 placed");
    expect(screen.getByRole("img", { name: "Where 1 failed hit landed" })).toBeTruthy();
    cleanup();
    const hits = [{ event_ref: "e", t_ms: 1, player: "Fay", place: null }];
    timeline.mockReturnValue({ cutoff_ms: null, phases: [], dispels: [], mechanics: [{ mechanic_id: "waves", failed_hits: hits }] });
    show();
    expect(screen.getByText("This pull's log has no positions for these hits.")).toBeTruthy();
    expect(screen.queryByTestId("floor-map")).toBeNull();
  });

  it("draws how long each debuff stayed on, by who had it", () => {
    const players = [{ actor_id: 1, failures: 1, failures_after_wipe: 0, reason: null, hit: false, measured: 16_000, dist_yd: null }];
    mechanics.mockReturnValue([{ ...WAVES, rule: "debuff_duration_gt", limit: { value: null, ms: 8000 }, occurrences: [occurrence(1, "failed", { players })] }]);
    show();
    expect(screen.getByTestId("mechanic-waits").textContent).toContain("16.0 s, too long, no dispel in the log");
    expect(screen.getByRole("heading", { name: "Who carried it" })).toBeTruthy();
    expect(screen.queryByText("Who failed it")).toBeNull();
  });

  it("keeps the night on a pull it didn't happen on", () => {
    mechanics.mockReturnValue([{ ...WAVES, group: "absent", occurrences: [], text: [] }]);
    show();
    expect(screen.getByText("Waves didn't happen on this pull.")).toBeTruthy();
    expect(screen.getByTestId("night-grid")).toBeTruthy();
    expect(screen.queryByTestId("mechanic-pull")).toBeNull();
  });

  it("shows what came up only after the wipe was decided, and says so", () => {
    const late = occurrence(1, "failed", { after_wipe: true });
    mechanics.mockReturnValue([{ ...WAVES, group: "absent", occurrences: [late], text: [] }]);
    show();
    expect(screen.queryByText("Waves didn't happen on this pull.")).toBeNull();
    expect(screen.getByText("Waves came up only after the wipe was decided.")).toBeTruthy();
    const card = screen.getByTestId("mechanic-pull");
    expect(within(card).getByRole("button", { name: "Show 1 more from after the wipe" })).toBeTruthy();
    cleanup();
    show("waves", { full: true });
    expect(within(screen.getByTestId("mechanic-pull")).getAllByRole("row")).toHaveLength(2);
  });

  it("tells a mechanic the log shows no hit by from one the boss doesn't have", () => {
    show("gust");
    expect(screen.getByText("The log shows no hit by Gust on this pull.")).toBeTruthy();
    cleanup();
    show("nonsense");
    expect(screen.getByText(/^This boss has no mechanic called/)).toBeTruthy();
    cleanup();
    show("gust", { names: buildNames(undefined, undefined) });
    expect(screen.queryByText(/^This boss has no mechanic called/)).toBeNull();
  });

  it("calls nothing a failure without a rule", () => {
    show("vapor");
    expect(screen.getByTestId("mechanic-pull").textContent).toContain("1,132 hits for 9.5M over the whole pull.");
    expect(screen.queryByTestId("mechanic-tonight")).toBeNull();
    expect(document.querySelector("[data-mark]")).toBeNull();
  });
});
