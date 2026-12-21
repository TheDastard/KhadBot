import { act, cleanup, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { compactRowLabel, PullRail } from "./rail";
import { isRailShortcut, RAIL_STORAGE_KEY, useRailCollapsed, useRailShortcut } from "./rail-state";

vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/3",
  useSearchParams: () => new URLSearchParams(),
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
  coverage: "full",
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
          pulls: [pull(1, "P1", "wipe", 82), pull(3, "P3", "kill", 0), pull(2, "P2", "wipe", 21)],
        },
      ],
    },
  }),
}));

beforeEach(() => window.localStorage.clear());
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
      "P1 · Wipe with 82.0% of the fight left",
      "P2 · Wipe with 21.0% of the fight left",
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

describe("compactRowLabel", () => {
  it("treats a missing fight % as the whole fight left", () => {
    expect(compactRowLabel({ label: "P4", outcome: "wipe", boss_pct: null })).toBe(
      "P4 · Wipe with 100.0% of the fight left",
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
