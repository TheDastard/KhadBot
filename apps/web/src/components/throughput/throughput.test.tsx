import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";

import { DamageTakenPage } from "./damage-taken";
import { answer, R } from "./fixtures";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/r/A/p/1/throughput", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: { players: [{ id: 7, name: "Amy", class_name: "Priest" }] } }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: undefined }),
}));
const slice = vi.hoisted(() => vi.fn(() => <div data-testid="slice" />));
vi.mock("@/components/timeline/slice", () => ({ TimelineSlice: slice }));
const pulls = vi.hoisted(() => ({ byFight: {} as Record<number, unknown> }));
const none = { data: undefined, isPending: false, isError: false };
vi.mock("./queries", () => ({
  usePullDamageTaken: (_code: string, fight: number) => pulls.byFight[fight] ?? none,
}));

const value = {
  code: "A", fight: 1, full: false, names: buildNames(undefined, undefined), digest: { duration_ms: 100_000, deaths: [], outcome: "wipe" },
  group: { pulls: [{ fight: 1, label: "P1", outcome: "wipe", boss_pct: 50, cause: null }, { fight: 2, label: "P2", outcome: "kill", boss_pct: 0, cause: null }] },
} as unknown as PullValue;
const show = (page: React.ReactNode, over: Partial<PullValue> = {}) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...value, ...over }}>{page}</PullProvider>
    </TooltipProvider>,
  );
const rows = () => Array.from(document.querySelectorAll<HTMLElement>("[data-window]")).map((r) => r.dataset.window!.split(":").at(-1));

beforeEach(() => {
  pulls.byFight = { 1: { data: answer, isPending: false, isError: false } };
});
afterEach(() => {
  cleanup();
  slice.mockClear();
});

describe("Damage taken", () => {
  it("opens with the answer, then the chart, then each window", () => {
    const { container } = show(<DamageTakenPage />);
    expect(container.firstElementChild!.getAttribute("data-testid")).toBe("throughput-answer");
    expect(screen.getByRole("heading", { name: "A raid cooldown was up 2 of the 3 times Pulse hit." })).toBeTruthy();
    expect(screen.getByTestId("lanes-sentence").textContent).toContain("1 damage window hit after the wipe.");
    expect(rows()).toEqual(["3", "2"]);
    fireEvent.click(screen.getByRole("button", { name: "1 covered" }));
    fireEvent.click(screen.getByRole("button", { name: "1 after the wipe" }));
    expect(rows()).toEqual(["3", "2", "1", "4"]);
  });

  it("asks what may have been back, muted, and names nobody who had a cooldown ready", () => {
    show(<DamageTakenPage />);
    const row = document.querySelector<HTMLElement>(`[data-window="${R}:win:pulse:2"]`)!;
    expect(within(row).getByText("Came after")).toBeTruthy();
    const check = row.querySelector<HTMLElement>("[data-to-check]")!;
    expect(check.className).toContain("text-mut");
    expect(check.textContent).toBe("To checkWas Hymn back? It was cast 50.0 s before. Was Hymn back? It was cast 50.0 s before. 1 more to check.");
    for (const name of ["Bea", "Cat", "Dee"]) expect(row.textContent).not.toContain(name);
    expect(screen.getByTestId("section-windows").textContent).toContain("The log can't show what a ready cooldown was kept for");
  });

  it("opens what came after the wipe with the page's switch", () => {
    show(<DamageTakenPage />, { full: true });
    expect(rows()).toContain("4");
  });

  it("lists the other big hits with the limit they pass, or says why none is marked", () => {
    show(<DamageTakenPage />);
    const card = screen.getByTestId("section-big-hits");
    expect(card.textContent).toContain("80% of the raid's health or more in 5 seconds");
    expect(card.querySelectorAll("[data-big-hit]")).toHaveLength(2);
    cleanup();
    pulls.byFight = { 1: { data: { ...answer, raid_health: null, big_hits: [] } } };
    show(<DamageTakenPage />);
    expect(screen.getByTestId("section-big-hits").textContent).toContain("so none is marked");
  });

  it("keeps the chart while the answer loads, and when it can't be read", () => {
    pulls.byFight = { 1: { data: undefined, isPending: true } };
    show(<DamageTakenPage />);
    expect(screen.getByRole("status", { name: /cooldowns met/ })).toBeTruthy();
    expect(screen.getByTestId("slice")).toBeTruthy();
    cleanup();
    const refetch = vi.fn();
    pulls.byFight = { 1: { data: undefined, isPending: false, isError: true, error: new Error("no"), refetch } };
    show(<DamageTakenPage />);
    expect(screen.getByTestId("slice")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });
});
