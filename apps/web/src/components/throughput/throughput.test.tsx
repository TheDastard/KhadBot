import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";

import { DamageTakenPage } from "./damage-taken";
import { answer, R } from "./fixtures";
import { WindowPage } from "./window-page";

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
vi.mock("@/components/timeline/slice/slice", () => ({ TimelineSlice: slice }));
const pulls = vi.hoisted(() => ({ byFight: {} as Record<number, unknown> }));
const none = { data: undefined, isPending: false, isError: false };
vi.mock("./queries", () => ({
  usePullDamageTaken: (_code: string, fight: number) => pulls.byFight[fight] ?? none,
  useWindowLows: () => ({
    isPending: false,
    data: { kind: "lows", t_from_ms: 0, players: [{ actor_id: 1, name: "Bea", pct: 0, t_ms: 5, dead: true }, { actor_id: 2, name: "Cat", pct: 28.4, t_ms: 5, dead: false }] },
  }),
}));

const value = {
  code: "A", fight: 1, full: false, names: buildNames(undefined, undefined), overview: { duration_ms: 100_000, deaths: [], outcome: "wipe" },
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
    expect(container.firstElementChild!.querySelector('[data-testid="throughput-answer"]')).toBeTruthy();
    expect(screen.getByRole("link", { name: "Damage taken" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Tanks" }).getAttribute("href")).toBe("/r/A/p/1/throughput/tanks");
    expect(screen.getByRole("heading", { name: "A raid cooldown was up 2 of the 3 times Pulse hit." })).toBeTruthy();
    expect(screen.getByTestId("lanes-sentence").textContent).toContain("1 damage window hit after the wipe.");
    expect(rows()).toEqual(["3", "2"]);
    fireEvent.click(screen.getByRole("button", { name: "1 covered" }));
    fireEvent.click(screen.getByRole("button", { name: "1 after the wipe" }));
    expect(rows()).toEqual(["3", "2", "1", "4"]);
    expect(screen.getByRole("link", { name: "Pulse #2" }).getAttribute("href")).toBe("/r/A/p/1/throughput/windows/pulse/2");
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

describe("one window's page", () => {
  const group = (name: string) => document.querySelector<HTMLElement>(`[data-group="${name}"]`);

  it("opens with its own answer and names the cooldowns around it", () => {
    show(<WindowPage id={{ windowId: "pulse", n: 2 }} />);
    expect(screen.getByRole("heading", { name: "No raid cooldown was up for Pulse #2, and one was ready." })).toBeTruthy();
    expect(group("up")!.textContent).toContain("None");
    expect(group("after")!.textContent).toContain("Amy");
    expect(group("after")!.textContent).toContain("1.4 s after its first hit");
    expect(group("before")!.textContent).toContain("ended 3.5 s before");
    // A cast whose effect nobody had can be any time before, so the heading claims no nearness.
    expect(group("before")!.textContent).toMatch(/^Before it hit/);
    expect(group("ready")!.textContent).toContain("Bea, Cat");
    expect(group("ready")!.textContent).toContain("The log can't show what they were kept for.");
    expect(group("on-cooldown")!.textContent).toContain("cast 30.0 s before");
    const asked = group("to-check")!.querySelectorAll<HTMLElement>("[data-question]");
    expect(asked).toHaveLength(3);
    expect(asked[0]!.textContent).toBe("Dee: Was Hymn back? It was cast 50.0 s before.");
    expect(asked[0]!.className).toContain("text-mut");
    expect(screen.getByTestId("window-lowest").textContent).toContain("BeaDiedCat28%");
    expect(slice).toHaveBeenCalledWith(expect.objectContaining({ subject: `${R}:win:pulse:2`, span: { startMs: 0, endMs: 85_000 } }), undefined);
    const links = within(screen.getByRole("navigation", { name: "Damage windows" })).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["‹ All damage taken", "‹ Pulse #1", "Pulse #3 ›"]);
  });

  it("tells a proc from a cast", () => {
    show(<WindowPage id={{ windowId: "pulse", n: 3 }} />);
    expect(group("up")!.textContent).toContain("Ascendanceprocced, with no cast in the log");
  });

  it("sets it beside the same hit on the kill, and leaves that out when the kill lacks it", () => {
    show(<WindowPage id={{ windowId: "pulse", n: 1 }} />);
    expect(screen.queryByTestId("window-elsewhere")).toBeNull();
    cleanup();
    pulls.byFight[2] = { data: answer };
    show(<WindowPage id={{ windowId: "pulse", n: 1 }} />);
    const card = screen.getByTestId("window-elsewhere");
    expect(within(card).getByRole("heading", { name: "Pulse #1 on the kill" })).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Open it on P2" }).getAttribute("href")).toBe("/r/A/p/2/throughput/windows/pulse/1");
  });

  it("says so over the list when this pull lacks it", () => {
    show(<WindowPage id={{ windowId: "pulse", n: 9 }} />);
    expect(screen.getByText("Pulse #9 didn't hit on this pull.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Each Pulse" })).toBeTruthy();
  });
});
