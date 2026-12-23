import { act, cleanup, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { currentPlayhead, resetPlayheadForTests, setLivePlayhead } from "@/lib/playhead";

import { compactRowLabel, PullRail } from "./rail";
import { isRailShortcut, RAIL_STORAGE_KEY, useRailCollapsed, useRailShortcut } from "./rail-state";

interface LinkProps {
  onNavigate: (event: { preventDefault: () => void }) => void;
  prefetch?: boolean;
  scroll?: boolean;
}

// A plain anchor that calls `onNavigate` for a click, as the App Router's link does (e2e/tabs.spec.ts drives the real one).
vi.mock("next/link", () => ({
  default: ({ onNavigate, prefetch: _prefetch, scroll: _scroll, ...rest }: Omit<ComponentProps<"a">, "ref"> & LinkProps) => (
    <a {...rest} onClick={onNavigate} />
  ),
}));
const push = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
  useRouter: () => ({ push }),
}));
vi.mock("@/components/shared/boss-art", () => ({
  useBossArt: () => ({ thumbnailSrc: undefined }),
  BossThumbnail: () => <span data-testid="boss-thumbnail" />,
}));
vi.mock("./coverage-badge", () => ({ CoverageBadge: () => <span /> }));

const pull = (fight: number, label: string, outcome: "kill" | "wipe", boss_pct: number) => ({
  fight,
  label,
  outcome,
  boss_pct,
  ref: `pull:A:${fight}`,
  duration_ms: fight * 100_000,
  coverage: "full" as const,
  cause: { short: "Malignance", basis: "cause" as const, sure: true, cause: "mechanic", sources: [] },
  cause_state: "ready" as const,
});

vi.mock("./queries", () => ({
  useReportDetail: () => ({
    isPending: false,
    isError: false,
    data: {
      groups: [
        {
          encounter_id: 3379,
          encounter_name: "Nymrissa Wavecaller",
          difficulty: 4,
          difficulty_name: "heroic",
          truncated: false,
          total: 3,
          pulls: [pull(1, "P1", "wipe", 82), pull(3, "P3", "kill", 0), { ...pull(2, "P2", "wipe", 21), cause: null, cause_state: "pending" }],
        },
      ],
    },
  }),
}));

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "/r/A/p/3");
  resetPlayheadForTests();
  push.mockClear();
});
afterEach(cleanup);

function renderRail(collapsed: boolean, onToggle: (() => void) | null = () => {}) {
  return render(
    <TooltipProvider>
      <PullRail code="A" fight={3} collapsed={collapsed} onToggle={onToggle} />
    </TooltipProvider>,
  );
}

describe("PullRail", () => {
  it("keeps every pull as a link when collapsed, each named in words", () => {
    renderRail(true);
    const rail = screen.getByRole("complementary", { name: "Pulls" });
    const links = within(rail).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("aria-label"))).toEqual([
      "P3 · Kill",
      "P1 · Wipe with 82.0% of the fight left · Malignance",
      "P2 · Wipe with 21.0% of the fight left · Cause not worked out yet",
    ]);
    expect(within(rail).getByRole("link", { name: "P3 · Kill" }).getAttribute("aria-current")).toBe("page");
    expect(within(rail).getByText("Nymrissa Wavecaller · Heroic")).toBeTruthy();
  });

  it("labels the toggle by what it does and reports the rail's state", () => {
    const onToggle = vi.fn();
    const { unmount } = renderRail(false, onToggle);
    const collapse = screen.getByRole("button", { name: "Collapse the pull list" });
    expect(collapse.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(collapse);
    expect(onToggle).toHaveBeenCalledOnce();
    unmount();
    renderRail(true);
    expect(screen.getByRole("button", { name: "Expand the pull list" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("held folded beside the timeline, keeps the pulls and offers no toggle", () => {
    renderRail(true, null);
    expect(screen.queryByTestId("rail-toggle")).toBeNull();
    expect(screen.getByTestId("rail-folded").textContent).toBe("Folded beside");
    expect(screen.getAllByRole("link")).toHaveLength(3);
  });
});

describe("a rail row", () => {
  const row = (fight: number) => document.querySelector<HTMLAnchorElement>(`a[data-fight="${fight}"]`)!;
  const at = (url: string) => window.history.replaceState(null, "", url);

  it.each([
    ["/r/A/p/3", "/r/A/p/1"],
    ["/r/A/p/3/deaths", "/r/A/p/1/deaths"],
    ["/r/A/p/3/replay", "/r/A/p/1/replay"],
    // A mechanic is the same on every pull; death 2 is another death there.
    ["/r/A/p/3/mechanics/waves", "/r/A/p/1/mechanics/waves"],
    ["/r/A/p/3/deaths/2", "/r/A/p/1/deaths"],
    ["/r/A/p/3/no-such-page", "/r/A/p/1"],
  ])("on %s leads to %s", (from, to) => {
    at(from);
    renderRail(false);
    expect(row(1).getAttribute("href")).toBe(to);
  });

  it("opens the pull at the playhead, with the followed player and no ref", () => {
    at("/r/A/p/3/replay?t=20000-30000&follow=7&full=1&ref=ev:A:3:death:2");
    renderRail(false);
    act(() => setLivePlayhead(90_000));
    expect(row(1).getAttribute("href")).toBe("/r/A/p/1/replay?full=1&follow=7");
    fireEvent.click(row(1));
    expect(push).toHaveBeenCalledExactlyOnceWith("/r/A/p/1/replay?follow=7&full=1&t=90000", { scroll: false });
    // The entry being left holds the playhead too.
    expect(currentPlayhead()).toBe(90_000);
    expect(new URLSearchParams(window.location.search).get("t")).toBe("90000");
  });

  it("leaves out a playhead the other pull never reached", () => {
    at("/r/A/p/3/replay?t=150000");
    renderRail(false);
    fireEvent.pointerDown(row(1));
    expect(row(1).getAttribute("href")).toBe("/r/A/p/1/replay");
    fireEvent.pointerDown(row(2));
    expect(row(2).getAttribute("href")).toBe("/r/A/p/2/replay?t=150000");
  });
});

it("says on each row what ended the pull", () => {
  const { container } = renderRail(false);
  const ended = [...container.querySelectorAll("[data-ended]")].map((e) => [e.textContent, e.getAttribute("data-ended")]);
  expect(ended).toEqual([
    ["Killed in 5:00", "known"],
    ["Malignance", "known"],
    ["Cause not worked out yet", "pending"],
  ]);
});

describe("compactRowLabel", () => {
  it("treats a missing fight % as the whole fight left", () => {
    expect(compactRowLabel({ ...pull(4, "P4", "wipe", 0), boss_pct: null })).toBe(
      "P4 · Wipe with 100.0% of the fight left · Malignance",
    );
  });
});

describe("useRailCollapsed", () => {
  it("starts open and remembers the choice in localStorage", () => {
    const { result } = renderHook(() => useRailCollapsed());
    expect(result.current.collapsed).toBe(false);
    act(() => result.current.toggle());
    expect(result.current.collapsed).toBe(true);
    expect(window.localStorage.getItem(RAIL_STORAGE_KEY)).toBe("collapsed");
    act(() => result.current.setCollapsed(false));
    expect(window.localStorage.getItem(RAIL_STORAGE_KEY)).toBe("open");
  });

  it("reads a saved choice", () => {
    window.localStorage.setItem(RAIL_STORAGE_KEY, "collapsed");
    const { result } = renderHook(() => useRailCollapsed());
    expect(result.current.collapsed).toBe(true);
  });
});

describe("the [ shortcut", () => {
  const press = (target: Element, init: KeyboardEventInit = {}) => {
    const event = new KeyboardEvent("keydown", { key: "[", bubbles: true, cancelable: true, ...init });
    Object.defineProperty(event, "target", { value: target });
    return event;
  };

  it("toggles from the page", () => {
    const toggle = vi.fn();
    renderHook(() => useRailShortcut(toggle));
    fireEvent.keyDown(document.body, { key: "[" });
    expect(toggle).toHaveBeenCalledOnce();
  });

  it("ignores typing, modifiers, repeats, other keys and dialogs", () => {
    const input = document.createElement("input");
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    const inside = document.createElement("button");
    dialog.append(inside);
    expect(isRailShortcut(press(document.body))).toBe(true);
    expect(isRailShortcut(press(input))).toBe(false);
    expect(isRailShortcut(press(inside))).toBe(false);
    expect(isRailShortcut(press(document.body, { ctrlKey: true }))).toBe(false);
    expect(isRailShortcut(press(document.body, { repeat: true }))).toBe(false);
    expect(isRailShortcut(press(document.body, { key: "]" }))).toBe(false);
  });
});
