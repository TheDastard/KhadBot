import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { MechanicsList } from "./mechanics-list";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/2/mechanics",
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/lib/queries", async (original) => ({
  ...(await original<typeof import("@/lib/queries")>()),
  usePlayers: () => ({
    data: { players: [1, 2, 3, 4, 5].map((id) => ({ id, name: ["", "Fay", "Gus", "Hal", "Ivy", "Jo"][id], class_name: "Mage" })) },
  }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: undefined }),
}));
vi.mock("@/components/summary/deaths", () => ({ usePullDeaths: () => [] }));
const night = vi.fn();
vi.mock("@/components/summary/queries", () => ({ useBossMechanics: () => night() }));
const mechanics = vi.fn();
vi.mock("./queries", async (original) => ({
  ...(await original<typeof import("./queries")>()),
  usePullMechanics: () => mechanics(),
}));

const say = (text: string) => ({ parts: [{ text, kind: "text" }], refs: ["ev:A:2:pull"], text });
const reading = (actor_id: number | null, failures: number, reason: string | null, late = 0) => ({
  actor_id,
  failures,
  failures_after_wipe: late,
  reason,
  hit: true,
  measured: null,
  dist_yd: null,
});
const occurrence = (n: number, players: object[], over = {}) => ({
  n,
  ref: `ev:A:2:event:${n}`,
  t_ms: n * 10_000,
  end_ms: n * 10_000,
  outcome: "failed",
  after_wipe: false,
  measured: null,
  started: null,
  damage: 0,
  players,
  ...over,
});
const mechanic = (mechanic_id: string, name: string, group: string, over = {}) => ({
  mechanic_id,
  name,
  group,
  charges: true,
  basis: "all",
  failures: 0,
  hits: 0,
  damage: 0,
  text: [],
  players: [],
  occurrences: [],
  ...over,
});

const DATA = {
  has_encounter_file: true,
  headline: say("Waves killed 1 player."),
  summary: say("7 failures before the wipe was decided: 5 stand out, and 2 more are under the limits."),
  largest_under: say("Of the 2 under the limits, the most are Waves, 1 by 1 player."),
  limits_text: ["It killed someone.", "One player failed it a lot."],
  counts: { failures: 7, stand_out: 5, under: 2, after_wipe: 1 },
  mechanics: [
    mechanic("waves", "Waves", "listed", {
      failures: 6,
      text: [say("Killed Fay."), say("6 failures by 5 players.")],
      players: [1, 2, 3, 4, 5].map((id) => ({ actor_id: id, failures: 6 - id, occurrences: id === 1 ? 2 : 1, chances: id === 1 ? 3 : null })),
      occurrences: [
        occurrence(1, [reading(1, 1, "killed"), reading(5, 1, null)]),
        occurrence(2, [], { outcome: "clean" }),
        occurrence(3, [reading(2, 0, null, 1)], { after_wipe: true }),
      ],
    }),
    mechanic("curse", "Curse", "under", { failures: 1, occurrences: [occurrence(1, [reading(3, 1, null)])] }),
    mechanic("bile", "Bile", "none_logged", { basis: "failures_only" }),
    mechanic("vapor", "Vapor", "no_rule", { hits: 1132, damage: 9_500_000 }),
  ],
  taken: null,
};

const pull = {
  code: "A",
  fight: 2,
  full: false,
  group: { encounter_id: 1, difficulty: 5 },
  digest: { outcome: "wipe", cutoff_ms: 90_000 },
  names: buildNames(
    {
      mechanics: { waves: "Waves" },
      mechanic_descriptions: { waves: "Waves roll out." },
      mechanic_verified: { waves: false, bile: false },
      mechanic_info: {},
    } as unknown as EncounterNamesData,
    undefined,
  ),
} as unknown as PullValue;

const show = (value: Partial<PullValue> = {}) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...pull, ...value }}>
        <MechanicsList />
      </PullProvider>
    </TooltipProvider>,
  );

beforeEach(() => {
  window.history.replaceState(null, "", "/r/A/p/2/mechanics");
  mechanics.mockReturnValue({ data: DATA, isPending: false });
  night.mockReturnValue({
    isError: false,
    data: {
      pulls: [
        { fight: 1, label: "P1", state: "pending" },
        { fight: 2, label: "P2", state: "ready" },
      ],
      mechanics: [
        { mechanic_id: "waves", basis: "all", occurrences: [{ fight: 2, outcome: "failed", failures: 6, after_wipe: false, players: [] }] },
      ],
    },
  });
});
afterEach(cleanup);

const row = (id: string) => document.querySelector<HTMLElement>(`[data-testid=mechanics-rows] [data-mechanic=${id}]`)!;

describe("the mechanics list", () => {
  it("says what is under the limits before the rows, and shows all of it in one press", () => {
    show();
    const under = screen.getByTestId("under-limits");
    expect(under.textContent).toContain("2 more are under the limits. Of the 2 under the limits, the most are Waves");
    expect(under.compareDocumentPosition(screen.getByTestId("mechanics-rows"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.queryByTestId("under-limits-list")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show the 2 under the limits" }));
    const list = screen.getByTestId("under-limits-list");
    expect([...list.querySelectorAll("[data-left-out]")].map((e) => (e as HTMLElement).dataset.leftOut)).toEqual(["waves", "curse"]);
    expect(within(list).getByText("Jo")).toBeTruthy();
    expect(within(list).getByText("Hal")).toBeTruthy();
    expect(within(list).queryByText("Fay")).toBeNull();
  });

  it("says what the limits are", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "What are the limits?" }));
    expect(screen.getByText("One player failed it a lot.")).toBeTruthy();
  });

  it("counts what came after the wipe, and lists it only with the pull's switch on", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "1 more came after the wipe" }));
    expect(new URLSearchParams(window.location.search).get("full")).toBe("1");
    cleanup();
    show({ full: true });
    expect(within(screen.getByTestId("after-wipe-list")).getByText("Gus")).toBeTruthy();
  });

  it("gives a mechanic's name its page, KhadBot's tooltip and its Unverified tag", () => {
    show();
    const name = within(row("waves")).getByRole("link", { name: "Waves" });
    expect(name.getAttribute("href")).toBe("/r/A/p/2/mechanics/waves");
    act(() => name.focus());
    expect(document.querySelector("[data-slot=tooltip-content]")?.textContent).toContain("Waves roll out.");
    expect(within(row("waves")).getByText("Unverified")).toBeTruthy();
    expect(within(row("waves")).getByRole("link", { name: /^mech: open evidence ev:A:2:mech:waves$/ })).toBeTruthy();
    expect(document.querySelector("a[href*=wowhead]")).toBeNull();
  });

  it("draws each time it came up, with words for each", () => {
    show();
    const cells = within(row("waves")).getAllByRole("button");
    expect(cells.map((c) => c.getAttribute("aria-label"))).toEqual([
      "1st time, 0:10.0: failed, 2 failures, show on the replay",
      "2nd time, 0:20.0: clean, show on the replay",
      "3rd time, 0:30.0: failed, 1 failure, after the pull was decided, show on the replay",
    ]);
  });

  it("names three players and counts the rest, a rate, of the times each could fail it, only where the log has one", () => {
    show();
    const text = row("waves").textContent!;
    expect(text).toContain("Fay2 of 3"); // five failures in two of its three times
    expect(text).toContain("Gus4");
    expect(text).toContain("2 more players");
    expect(within(row("waves")).queryByText("Jo")).toBeNull();
  });

  it("adds the focus player to the three, and hides nobody", () => {
    window.history.replaceState(null, "", "/r/A/p/2/mechanics?follow=5");
    show();
    expect(row("waves").dataset.focusPlayer).toBe("true");
    for (const name of ["Fay", "Gus", "Hal", "Jo"]) expect(within(row("waves")).getByText(name)).toBeTruthy();
    expect(row("waves").querySelectorAll("[data-mine]")).toHaveLength(1);
  });

  it("shows a pull that isn't worked out as not ready", () => {
    show();
    expect(within(row("waves")).getByText("P1: not ready")).toBeTruthy();
    expect(within(row("waves")).getByText("P2: failed, 6 failures")).toBeTruthy();
  });

  it("groups the others, and never calls one the log can't clear clean", () => {
    show();
    const rest = screen.getByTestId("mechanics-rest");
    expect([...rest.querySelectorAll("[data-group]")].map((g) => (g as HTMLElement).dataset.group)).toEqual(["under", "none_logged", "no_rule"]);
    expect(rest.textContent).toContain("No failure logged");
    expect(rest.textContent).toContain("1,132 hits, 9.5M");
    expect(rest.textContent).not.toContain("Clean");
  });

  it("lists abilities by damage on a boss with no encounter file, and calls nothing a failure", () => {
    mechanics.mockReturnValue({
      isPending: false,
      data: {
        ...DATA,
        has_encounter_file: false,
        headline: say("Slam hurt the raid most, for 9M."),
        summary: say("Nothing here is called a failure: this boss has no rules yet."),
        largest_under: null,
        mechanics: [],
        taken: {
          abilities: Array.from({ length: 9 }, (_, i) => ({ ability_id: i + 1, name: `Slam ${i}`, damage: 1000, hits: 1, players: 1, killing_blows: 0 })),
          own_damage: 500,
        },
      },
    });
    show();
    expect(screen.getByText("2 more, 2k together")).toBeTruthy();
    expect(screen.queryByTestId("under-limits")).toBeNull();
    expect(screen.queryByTestId("mechanics-rows")).toBeNull();
    expect(screen.getByTestId("mechanics-abilities").textContent).toContain("until the wipe was decided");
  });

  it("offers another try when the mechanics can't be read", () => {
    const refetch = vi.fn();
    mechanics.mockReturnValue({ data: undefined, isPending: false, isError: true, error: new Error("no"), refetch });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });
});
