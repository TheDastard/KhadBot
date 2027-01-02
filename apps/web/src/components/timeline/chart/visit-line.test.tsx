import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { CHANNELS_STORAGE_KEY, resetChannelStoreForTests } from "../channels";
import { timelineModel } from "../marker-build";
import type { PullTimelineData } from "../queries";
import { revealTimeline, useTimelineReveal } from "../reveal";
import TimelineChart from "./timeline-chart";

vi.mock("@/lib/queries", () => ({ usePlayers: () => ({ data: undefined }), useSpellIcons: () => ({ data: undefined }) }));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ data: undefined }) }));

const R = "ev:T:1";
const cluster = (n: number, t: number) => ({
  mechanic_id: "m", name: "Mech", cluster: n, t_ms: t, end_ms: t + 1000, hits: 1, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:m`,
});
const data = {
  pull_key: "T:1", ref: `${R}:pull`, duration_ms: 400_000, cutoff_ms: null, phases: [],
  deaths: [{ t_ms: 200_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }],
  mechanics: [cluster(1, 30_000), cluster(2, 90_000)],
  cooldowns: [], windows: [], burns: [], failures: [], dispels: [], damage_taken_per_s: [], tank_holds: [], taunts: [], healing_per_s: [],
} as unknown as PullTimelineData;

function Section({ openOn = null }: { openOn?: { startMs: number; endMs: number } | null }) {
  const section = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useTimelineReveal(section, heading);
  return (
    <TooltipProvider>
      <section ref={section}>
        <h2 ref={heading} tabIndex={-1}>
          Timeline
        </h2>
        <TimelineChart
          code="T" model={timelineModel(data)} durationMs={400_000} cutoffMs={null} phases={[]} selectedRef={null}
          zoom={null} onSelect={vi.fn()} onZoom={vi.fn()} onZoomAround={vi.fn()} openOn={openOn}
        />
      </section>
    </TooltipProvider>
  );
}

const at = (query: string) => window.history.replaceState(null, "", `/r/T/p/1/replay${query}`);
const line = () => screen.queryByTestId("timeline-visit");
/** Focus moves two animation frames after the chart is drawn (reveal.ts), however long a busy machine takes over them. */
const frames = () =>
  act(async () => {
    for (let i = 0; i < 3; i++) await new Promise((resolve) => requestAnimationFrame(resolve));
  });

beforeEach(() => {
  window.localStorage.clear();
  resetChannelStoreForTests();
});
afterEach(cleanup);

describe("the line above the chart", () => {
  it("names the preset, the tab it was opened on, and any change", () => {
    at("?preset=survival&from=throughput");
    render(<Section />);
    expect(line()!.querySelector("p")!.textContent).toBe("Showing Survival, from Throughput. Your own layout is untouched.");
    fireEvent.click(screen.getByRole("button", { name: "Show each mechanic" }));
    expect(line()!.querySelector("p")!.textContent).toBe(
      "Showing Survival, from Throughput, with your changes. Your own layout is untouched.",
    );
    expect(window.localStorage.getItem(CHANNELS_STORAGE_KEY)).toBeNull();
  });

  it("leaves out what the link doesn't say, and isn't there on the reader's own layout", () => {
    at("?preset=damage");
    const { unmount } = render(<Section />);
    expect(line()!.querySelector("p")!.textContent).toBe("Showing Damage. Your own layout is untouched.");
    expect(screen.queryByRole("button", { name: /^Back to (?!my)/ })).toBeNull();
    unmount();
    at("?preset=mechanics&from=deaths");
    render(<Section />);
    expect(line()).toBeNull();
  });

  it.each([
    ["Back to my layout", "Mechanics", "Back to your own layout"],
    ["Keep this layout", "Survival", "Saved as your own layout"],
  ])("%s ends it, with focus on the preset now drawn and the result read out", (button, preset, said) => {
    at("?preset=survival&from=deaths");
    render(<Section />);
    act(() => screen.getByRole("button", { name: button }).click());
    expect(line()).toBeNull();
    expect(window.location.search).toBe("");
    expect(document.activeElement!.textContent).toBe(preset);
    expect(document.activeElement!.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getAllByRole("status").some((s) => s.textContent === said)).toBe(true);
  });

  it("Back to the tab opens it", () => {
    at("?preset=survival&from=deaths&t=1000-2000");
    render(<Section />);
    act(() => screen.getByRole("button", { name: "Back to Deaths" }).click());
    expect(window.location.pathname + window.location.search).toBe("/r/T/p/1/deaths?t=1000-2000");
  });

  it("the channel list says a change isn't saved", () => {
    at("?preset=survival");
    render(<Section />);
    act(() => screen.getByRole("button", { name: /^Channels/ }).click());
    expect(screen.getByText("Not saved unless you keep this layout")).toBeTruthy();
  });
});

it("a link's window opens the axis on 40 s, only as the chart mounts", () => {
  at("?preset=survival");
  const { rerender } = render(<Section openOn={{ startMs: 195_000, endMs: 205_000 }} />);
  const zoom = () => screen.getByTestId("timeline-viewport").dataset.zoom;
  expect(zoom()).toBe("10");
  act(() => screen.getByRole("button", { name: "Whole pull" }).click());
  rerender(<Section openOn={{ startMs: 5_000, endMs: 15_000 }} />);
  expect(zoom()).toBe("1");
});

describe("focus after Open in timeline", () => {
  it("goes to the record's marker at its moment", async () => {
    at("?preset=mechanics");
    act(() => revealTimeline(false, { ref: `${R}:mech:m`, tMs: 90_000 }));
    render(<Section />);
    await frames();
    expect(document.activeElement!.getAttribute("data-marker")).toBe(
      timelineModel(data).ordered.find((m) => m.ref === `${R}:mech:m` && m.tMs === 90_000)!.id,
    );
    expect(screen.getByRole("tooltip")).toBeTruthy();
  });

  it("stays on the heading for a record the chart doesn't draw, and is left alone once the reader moved it", async () => {
    at("");
    render(<Section />);
    act(() => revealTimeline(true, { ref: `${R}:event:9`, tMs: 1000 }));
    await frames();
    expect(document.activeElement!.tagName).toBe("H2");
    cleanup();
    act(() => revealTimeline(true, null));
    render(<Section />);
    await frames();
    expect(document.activeElement!.tagName).toBe("H2");
  });
});
