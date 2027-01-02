import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { currentEntry, resetOpenRequestForTests, watchPresses, windowState } from "@/components/panel/open-request";
import { TooltipProvider } from "@/components/ui/tooltip";
import { currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import { CHANNELS_STORAGE_KEY } from "../channels";
import type { PullTimelineData } from "../queries";
import { TimelineSlice, type TimelineSliceProps } from "./slice";
import SliceChart from "./slice-chart";

const timeline = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
const roster = vi.hoisted(() => ({ current: undefined as { players: { name: string; class_name: string }[] } | undefined }));
vi.mock("../queries", () => ({ usePullTimeline: () => timeline.current }));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: roster.current }),
  useSpellIcons: () => ({ data: undefined }),
}));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ data: undefined }) }));
// The chart at once, where the app loads it after the page.
vi.mock("@/components/pull/player-link", () => ({ PlayerLink: ({ name }: { name: string }) => <span>{name}</span> }));
vi.mock("next/dynamic", () => ({ default: () => (props: ComponentProps<typeof SliceChart>) => <SliceChart {...props} /> }));
vi.mock("next/link", () => ({
  default: ({ onNavigate, prefetch: _p, scroll: _s, ...rest }: Omit<ComponentProps<"a">, "ref"> & { onNavigate: (e: { preventDefault: () => void }) => void; prefetch?: boolean; scroll?: boolean }) => (
    <a {...rest} onClick={onNavigate} />
  ),
}));

const R = "ev:T:1";
const cast = (t_ms: number, spell_id: number, over: Partial<PullTimelineData["cooldowns"][number]> = {}) => ({
  t_ms, spell_id, spell: `Spell ${spell_id}`, caster: `P${spell_id}`, caster_role: null, category: "defensive" as const,
  target: "raid" as const, role: null, end_ms: null, recipient: null, ref: `${R}:cd:${spell_id}:1`, ...over,
});
const data: PullTimelineData = {
  pull_key: "T:1", ref: `${R}:pull`, duration_ms: 100_000, cutoff_ms: null, phases: [], deaths: [], mechanics: [],
  cooldowns: [cast(20_000, 1, { caster_role: "healer" }), ...[0, 1, 2, 3, 4, 5].map((i) => cast(60_000 + i, 10 + i))],
  windows: [{ t_ms: 40_000, end_ms: 45_000, window_id: "w", name: "Pulse", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:w:1` }],
  burns: [], failures: [], dispels: [], damage_taken_per_s: [1, 2, 3], tank_holds: [], taunts: [], healing_per_s: [1, 1, 1],
};
const ROWS: TimelineSliceProps["rows"] = ["taken-vs-healing", "damage-windows", "healer-cooldowns", "raid-defensives"];

/** Draws the slice and waits for its chart, which follows the first paint. */
async function draw(over: Partial<TimelineSliceProps> = {}) {
  const drawn = render(
    <TooltipProvider>
      <TimelineSlice code="T" fight={1} label="Damage taken" rows={ROWS} preset="survival" {...over} />
    </TooltipProvider>,
  );
  await act(() => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 5))));
  return drawn;
}
const markers = () => Array.from(document.querySelectorAll<HTMLElement>("[data-marker]"));
let stop = () => {};

beforeEach(() => {
  timeline.current = { data };
  roster.current = undefined;
  window.history.replaceState(null, "", "/r/T/p/1/throughput?follow=7");
  window.localStorage.clear();
  resetPlayheadForTests();
  resetOpenRequestForTests();
  stop = watchPresses();
});
afterEach(() => {
  stop();
  cleanup();
  vi.restoreAllMocks();
});

describe("TimelineSlice", () => {
  it("draws its rows with none of the timeline's controls, whatever layout is saved", async () => {
    const read = vi.spyOn(Storage.prototype, "getItem");
    const write = vi.spyOn(Storage.prototype, "setItem");
    await draw();
    const rows = Array.from(document.querySelectorAll<HTMLElement>("[data-row-channel]")).map((el) => el.dataset.rowChannel);
    expect(rows).toEqual(ROWS);
    expect(screen.getAllByRole("button").every((b) => "marker" in b.dataset)).toBe(true);
    expect(screen.queryByRole("separator")).toBeNull();
    expect(document.querySelector("[data-label-channel=raid-defensives]")!.textContent).toBe("Other raid defensives+2 more in the timeline");
    expect([...read.mock.calls, ...write.mock.calls].map(([key]) => key)).not.toContain(CHANNELS_STORAGE_KEY);
  });

  it("holds the chart's height before the chart is drawn", () => {
    render(<TimelineSlice code="T" fight={1} label="Damage taken" rows={ROWS} preset="survival" />);
    expect(markers()).toEqual([]);
    const box = document.querySelector<HTMLElement>("[data-slot=timeline-slice] > div")!;
    expect(parseInt(box.style.minHeight)).toBeGreaterThan(150);
  });

  it("opens the pop-up replay at a marker's moment, on its record", async () => {
    await draw();
    const healer = markers().find((m) => m.dataset.group === "healer")!;
    fireEvent.click(healer);
    expect(windowState()).toMatchObject({ onReplay: false });
    expect(currentEntry()).toMatchObject({ ref: `${R}:cd:1:1`, tMs: 20_000, view: "replay" });
    expect(currentPlayhead()).toBe(20_000);
    expect(new URLSearchParams(window.location.search).get("ref")).toBe(`${R}:cd:1:1`);
  });

  it("is one tab stop that the arrows step through, and a press off the markers does nothing", async () => {
    await draw();
    expect(markers().filter((m) => m.tabIndex === 0)).toHaveLength(1);
    act(() => markers().find((m) => m.tabIndex === 0)!.focus());
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(document.activeElement!.getAttribute("aria-label")).toContain("Pulse");
    expect(document.querySelector("[role=tooltip]")).toBeTruthy();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(document.querySelector("[role=tooltip]")).toBeNull();
    fireEvent.click(screen.getByTestId("slice-viewport"));
    expect(currentEntry()).toBeNull();
    expect(currentPlayhead()).toBeNull();
  });

  it("gives every raid cast a lane that says what it met, folds those by players of unknown role, and still steps as one", async () => {
    const lanes = { notes: { [`${R}:cd:1:1`]: { text: "up for #1", up: true, more: ["The bar follows the buff in the log."] } }, focus: null };
    await draw({ rows: ["damage-windows", "healer-cooldowns"], lanes });
    const label = () => document.querySelector("[data-label-channel=healer-cooldowns]")!.textContent;
    expect(label()).toBe("P1Spell 1");
    expect(document.querySelector("[data-lane-count]")!.textContent).toBe("cast once");
    const cast = markers().find((m) => m.dataset.group === "healer")!;
    expect(cast.getAttribute("aria-label")).toContain("up for #1");
    expect(cast.querySelector<HTMLElement>("[data-text]")!.className).toContain("text-ok");
    fireEvent.focus(cast);
    expect(document.querySelector("[data-tip-section=met]")!.textContent).toBe("The bar follows the buff in the log.");
    const fold = screen.getByRole("button", { name: "6 more lanes, by players whose role isn't known" });
    expect(fold.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(fold);
    expect(label()).toContain("P15Spell 15");
    expect(markers().filter((m) => m.tabIndex === 0)).toHaveLength(1);
    fireEvent.focus(markers().find((m) => m.getAttribute("aria-label")!.startsWith("Spell 15"))!);
    expect(document.querySelector("[role=tooltip]")!.textContent).toContain("Raid defensive");
  });

  it("opens the lanes by itself, and says why, when no healer is known", async () => {
    timeline.current = { data: { ...data, cooldowns: data.cooldowns.map((c) => ({ ...c, caster_role: null })) } };
    await draw({ rows: ["healer-cooldowns"], lanes: { notes: {}, focus: "P12" } });
    expect(document.querySelectorAll("[data-healer-lane]")).toHaveLength(7);
    expect(document.querySelector("[data-healer-lane]")!.textContent).toBe("P12(your focus player)Spell 12");
    expect(screen.getByText(/doesn't show who the healers are/)).toBeTruthy();
  });

  it("says a marker opens a dialog, and rings the page's subject", async () => {
    await draw({ subject: `${R}:win:w:1` });
    expect(markers().every((m) => m.getAttribute("aria-haspopup") === "dialog" && !m.hasAttribute("aria-pressed"))).toBe(true);
    expect(markers().filter((m) => m.getAttribute("aria-current") === "true").map((m) => m.dataset.marker)).toEqual([`${R}:win:w:1`]);
  });

  it("draws one span on a track shifted to it", async () => {
    await draw({ span: { startMs: 50_000, endMs: 75_000 } });
    const view = screen.getByTestId("slice-viewport");
    const track = view.firstElementChild as HTMLElement;
    expect([track.style.width, track.style.left]).toEqual(["400%", "-200%"]);
    expect(markers().every((m) => m.dataset.group === "raid")).toBe(true);
  });

  it("links to the same rows in the timeline, holding the page's place", async () => {
    window.history.replaceState(null, "", "/r/T/p/1/throughput?follow=7&t=5000");
    await draw();
    const link = screen.getByRole("link", { name: "Open in timeline" });
    fireEvent.focus(link);
    const whole = "/r/T/p/1/replay?t=5000&follow=7&preset=survival&from=throughput";
    expect(link.getAttribute("href")).toBe(whole);
    fireEvent.click(link);
    expect(window.location.pathname + window.location.search).toBe(whole);
  });

  it("links a span to its middle, at most the 30 s a window can be", async () => {
    await draw({ span: { startMs: 20_000, endMs: 80_000 } });
    fireEvent.click(screen.getByRole("link", { name: "Open in timeline" }));
    expect(new URLSearchParams(window.location.search).get("t")).toBe("35000-65000");
  });

  it("colours a holder's marks by class, and by place when two share one", async () => {
    const hold = (player: string, start_ms: number) => ({
      npc_id: 21, npc_instance: null, npc: "Boss", player_id: start_ms, player, start_ms, end_ms: start_ms + 40_000,
      start: "melee" as const, swings: 1, ref: `${R}:event:${start_ms + 1}`,
    });
    timeline.current = { data: { ...data, tank_holds: [hold("Ana", 0), hold("Bo", 40_000)] } };
    const bands = () => markers().filter((m) => m.dataset.player).map((m) => m.style.backgroundColor);
    roster.current = { players: [{ name: "Ana", class_name: "Druid" }, { name: "Bo", class_name: "Warrior" }] };
    const { unmount } = await draw({ rows: ["tanks"] });
    expect(bands()).toEqual([
      expect.stringContaining("--cls-druid"),
      expect.stringContaining("--cls-warrior"),
    ]);
    unmount();
    roster.current = { players: [{ name: "Ana", class_name: "Druid" }, { name: "Bo", class_name: "Druid" }] };
    await draw({ rows: ["tanks"] });
    expect(bands()).toEqual(["", ""]);
  });

  it("has a loading state, an error with a way back, and words for a pull with none of its rows", async () => {
    timeline.current = { data: undefined };
    const { unmount } = await draw();
    expect(screen.getByRole("status", { name: "Loading the timeline: Damage taken" })).toBeTruthy();
    unmount();
    const refetch = vi.fn();
    timeline.current = { isError: true, error: new Error("no"), refetch };
    const failed = await draw();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
    failed.unmount();
    timeline.current = { data: { ...data, cooldowns: [], windows: [], damage_taken_per_s: [], healing_per_s: [] } };
    await draw();
    expect(screen.getByText("The timeline has nothing on this for this pull.")).toBeTruthy();
  });
});
