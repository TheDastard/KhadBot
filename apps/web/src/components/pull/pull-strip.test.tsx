import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Profiler } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { currentPlayhead, resetPlayheadForTests, setLivePlayhead } from "@/lib/playhead";
import type { PullOverviewData } from "@/lib/queries";

import { buildNames } from "./names";
import { PullStrip } from "./pull-strip";
import { stripKeyTarget, stripTicks, stripWindows } from "./strip-logic";

const timeline = vi.hoisted(() => ({ data: undefined as unknown }));
vi.mock("@/lib/queries", () => ({ usePullTimeline: () => timeline }));

const win = (ref: string, t_ms: number, covered: boolean) =>
  ({ ref, window_id: "imbibe", occurrence: 1, t_ms, end_ms: t_ms + 5000, covered }) as PullOverviewData["windows"][number];

const overview = (outcome: "kill" | "wipe") =>
  ({
    outcome,
    duration_ms: 120_000,
    cutoff_ms: 113_000,
    windows: [win("w1", 24_000, true), win("w2", 108_000, false)],
    deaths: [{ ref: "d1", t_ms: 112_000, after_cutoff: false }],
  }) as unknown as PullOverviewData;

const names = buildNames(undefined, undefined);
const slider = () => screen.getByRole("slider", { name: "Pull timeline" });

beforeEach(() => {
  resetPlayheadForTests();
  window.history.replaceState(null, "", "/r/A/p/1");
});
afterEach(() => {
  cleanup();
  timeline.data = undefined;
});

describe("PullStrip", () => {
  it("marks windows, deaths and, on a wipe only, the wipe point", () => {
    const { container, unmount } = render(<PullStrip code="A" fight={1} overview={overview("wipe")} names={names} />);
    expect(container.querySelectorAll("[data-strip-window]")).toHaveLength(2);
    expect(container.querySelectorAll("[data-strip-death]")).toHaveLength(1);
    expect(container.querySelector("[data-strip-wipe]")?.textContent).toBe("Wipe 1:53");
    expect(container.textContent).toContain("Imbibe #1 not covered");
    unmount();
    const kill = render(<PullStrip code="A" fight={1} overview={overview("kill")} names={names} />);
    expect(kill.container.querySelector("[data-strip-wipe]")).toBeNull();
  });

  it("marks every death", () => {
    const deaths = Array.from({ length: 12 }, (_, i) => ({ ref: `d${i}`, t_ms: 100_000 + i, after_cutoff: false }));
    const all = { ...overview("wipe"), deaths } as unknown as PullOverviewData;
    const { container } = render(<PullStrip code="A" fight={1} overview={all} names={names} />);
    expect(container.querySelectorAll("[data-strip-death]")).toHaveLength(12);
    expect(container.textContent).toContain("Deaths: 12, the first at 1:40.");
  });

  it("moves the playhead by keyboard, and draws nothing again as it moves", () => {
    const drawn = vi.fn();
    render(
      <Profiler id="strip" onRender={drawn}>
        <PullStrip code="A" fight={1} overview={overview("wipe")} names={names} />
      </Profiler>,
    );
    drawn.mockClear();
    fireEvent.keyDown(slider(), { key: "ArrowRight" });
    expect(window.location.search).toBe("?t=1000");
    fireEvent.keyDown(slider(), { key: "PageUp" });
    expect(currentPlayhead()).toBe(11_000);
    fireEvent.keyDown(slider(), { key: "End" });
    expect(currentPlayhead()).toBe(120_000);
    act(() => setLivePlayhead(62_500));
    expect(slider().getAttribute("aria-valuetext")).toBe("1:02.5 of 2:00");
    expect(drawn).not.toHaveBeenCalled();
  });

  it("moves it to a press, writing the address on release", () => {
    render(<PullStrip code="A" fight={1} overview={overview("wipe")} names={names} />);
    vi.spyOn(slider(), "getBoundingClientRect").mockReturnValue({ left: 100, width: 1000 } as DOMRect);
    fireEvent.pointerDown(slider(), { button: 0, clientX: 350 });
    expect(currentPlayhead()).toBe(30_000);
    expect(window.location.search).toBe("");
    fireEvent.pointerUp(slider());
    expect(window.location.search).toBe("?t=30000");
  });
});

describe("strip logic", () => {
  it("ticks in round steps and ends at the pull's end", () => {
    expect(stripTicks(120_000)).toEqual([0, 15_000, 30_000, 45_000, 60_000, 75_000, 90_000, 105_000, 120_000]);
    expect(stripTicks(391_000)).toEqual([0, 60_000, 120_000, 180_000, 240_000, 300_000, 360_000, 391_000]);
  });

  it("puts a late window's name before it", () => {
    const [first, late] = stripWindows([win("w2", 108_000, false), win("w1", 24_000, true)], 120_000, (w) => w.ref);
    expect([first!.label, first!.labelBefore, late!.labelBefore]).toEqual(["w1", false, true]);
    expect([first!.short, late!.short]).toEqual(["✓ 1", "✗ 1"]);
  });

  it("halves a gap two names share, and never crosses the next window", () => {
    const [first, late] = stripWindows([win("w1", 24_000, true), win("w2", 108_000, false)], 120_000, (w) => w.ref);
    expect([first!.roomPct, late!.roomPct]).toEqual([35, 35]);
    const [a, b] = stripWindows([win("a", 10_000, true), win("b", 40_000, true)], 100_000, (w) => w.ref);
    expect([a!.roomPct, b!.roomPct]).toEqual([30, 60]);
  });

  it("keeps a name clear of the wipe's line", () => {
    const [near, clear] = stripWindows([win("a", 40_000, false), win("b", 80_000, false)], 100_000, (w) => w.ref, 41_000);
    expect(near!.labelBefore).toBe(true);
    expect(clear!.labelBefore).toBe(false);
    expect(stripWindows([win("c", 20_000, false)], 100_000, (w) => w.ref, 50_000)[0]!.roomPct).toBe(30);
  });

  it("keeps a key inside the pull", () => {
    expect(stripKeyTarget("ArrowLeft", false, 0, 1000)).toBe(0);
    expect(stripKeyTarget("ArrowRight", true, 5000, 60_000)).toBe(15_000);
    expect(stripKeyTarget("a", false, 0, 1000)).toBeNull();
  });
});
