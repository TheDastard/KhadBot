// apps/web/src/components/replay/replay-renders.test.tsx
//
// How often the replay and the timeline beside it redraw, counted so a change to it is seen: over 10 s of playback,
// while the pointer crosses raid frames, and over a drag of the slider. Every number here is what the code does now,
// not what it should do. A change that makes one of them smaller updates it; the ones worth lowering are named
// `TOO_OFTEN`.
//
// Renders are read from React's commits through the DevTools hook, which needs nothing of the components: after each
// commit the tree is walked, and a component counts when React ran it (a memoized one that bailed out doesn't).
// Time is made up: one frame of playback is one call of a queued requestAnimationFrame callback, 20 ms after the last.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { PullTimeline } from "@/components/timeline/pull-timeline";
import { TooltipProvider } from "@/components/ui/tooltip";
import { resetPlayheadForTests } from "@/lib/playhead";

import { ReplayAndTimeline } from "./layout";
import { ReplayView } from "./replay-view";

// ---------------------------------------------------------------------------
// Counting renders
// ---------------------------------------------------------------------------

const renders = vi.hoisted(() => {
  interface Fiber {
    type: unknown;
    flags: number;
    child: Fiber | null;
    sibling: Fiber | null;
    alternate: Fiber | null;
  }
  const PERFORMED_WORK = 1;
  const counts = new Map<string, number>();
  const count = (fiber: Fiber) => {
    const type = fiber.type as { name?: string; displayName?: string } | null;
    if (typeof type !== "function") return; // host elements, and memo's outer fiber (its inner one is counted)
    const name = (type as { displayName?: string }).displayName ?? (type as { name?: string }).name ?? "";
    if (name) counts.set(name, (counts.get(name) ?? 0) + 1);
  };
  const mounted = (fiber: Fiber) => {
    count(fiber);
    for (let c = fiber.child; c; c = c.sibling) mounted(c);
  };
  const updated = (fiber: Fiber, before: Fiber) => {
    if (fiber.flags & PERFORMED_WORK) count(fiber);
    // The same children as before: React never went below this fiber, so their flags are an earlier commit's.
    if (fiber.child === before.child) return;
    for (let c = fiber.child; c; c = c.sibling) {
      if (c.alternate) updated(c, c.alternate);
      else mounted(c);
    }
  };
  // React reads the hook when it loads, so this runs before the imports.
  (globalThis as Record<string, unknown>).__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
    supportsFiber: true,
    renderers: new Map(),
    inject: () => 1,
    checkDCE: () => {},
    onScheduleFiberRoot: () => {},
    onCommitFiberUnmount: () => {},
    onPostCommitFiberRoot: () => {},
    onCommitFiberRoot: (_: number, root: { current: Fiber }) => {
      const { current } = root;
      if (current.alternate) updated(current, current.alternate);
      else mounted(current);
    },
  };
  return {
    reset: () => counts.clear(),
    /** The counts of the named components, 0 for one that never rendered. */
    of: <T extends string>(...names: T[]) =>
      Object.fromEntries(names.map((n) => [n, counts.get(n) ?? 0])) as Record<T, number>,
  };
});

// ---------------------------------------------------------------------------
// A made-up pull
// ---------------------------------------------------------------------------

const FIXTURE = vi.hoisted(() => {
  const PLAYERS = 20;
  const DURATION = 60_000;
  const times = Array.from({ length: DURATION / 1000 + 1 }, (_, i) => i * 1000);
  const ids = Array.from({ length: PLAYERS }, (_, i) => i + 1);
  const name = (id: number) => `Player${String(id).padStart(2, "0")}`;
  const R = "ev:T:1";
  const positions = {
    pull_key: "T:1",
    positions_hash: "x",
    uimap_ids: [1],
    actors: ids.map((id) => ({
      id, instance: null, name: name(id), kind: "player", class_name: "Warrior", boss: false,
      role: id <= 2 ? "tank" : id <= 6 ? "healer" : "damage",
    })), // prettier-ignore
    tracks: ids.map((id) => ({
      actor_id: id, instance: null, t_ms: times, x: times.map((t) => id * 3 + t / 10_000), y: times.map(() => id * 2),
      uimap_id: times.map(() => 1),
    })), // prettier-ignore
    health: ids.map((id) => ({ actor_id: id, instance: null, t_ms: times, pct: times.map((t) => 100 - ((t / 1000 + id) % 50)) })),
    debuffs: ids.slice(0, 5).map((id) => ({
      actor_id: id,
      intervals: [{ ability_id: 900_001, mechanic_id: "venom", start_ms: 1000, end_ms: 40_000, stacks: [{ t_ms: 1000, n: 1 }] }],
    })),
  };
  const timeline = {
    pull_key: "T:1", ref: `${R}:pull`, duration_ms: DURATION, cutoff_ms: null, phases: [],
    deaths: [], cooldowns: [], windows: [], burns: [], dispels: [], damage_taken_per_s: [], healing_per_s: [],
    tank_holds: [], taunts: [],
    mechanics: [
      { mechanic_id: "venom", name: "Venom", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 1, failures: 1,
        failed_players: [], blame_state: null, ref: `${R}:mech:venom` },
    ], // prettier-ignore
    failures: [],
  }; // prettier-ignore
  const sentence = { parts: [{ text: "Venom landed.", kind: "text" }], refs: [] };
  const responses: Record<string, unknown> = {
    "/v1/reports/{code}": { code: "T", title: null, total: 0, truncated: false, groups: [] },
    "/v1/reports/{code}/players": { players: ids.map((id) => ({ id, name: name(id), class_name: "Warrior" })) },
    "/v1/reports/{code}/abilities": { abilities: [] },
    "/v1/reports/{code}/pulls/{fight}/positions": positions,
    "/v1/reports/{code}/pulls/{fight}/timeline": timeline,
    "/v1/reports/{code}/pulls/{fight}/findings": { findings: [] },
    // Three steps, so the key list has rows.
    "/v1/reports/{code}/pulls/{fight}/story": {
      sure: false,
      changes: [],
      steps: [5000, 20_000, 40_000].map((t_ms) => ({
        t_ms, group: "before", subject: { kind: "moment", id: null }, sentences: [sentence],
      })), // prettier-ignore
    },
    "/v1/reports/{code}/pulls/{fight}/deaths": { deaths: [] },
    "/v1/reports/{code}/pulls/{fight}/mechanics": { counts: { after_wipe: 0 }, mechanics: [] },
    "/v1/cooldowns": { cooldowns: [] },
  };
  return { responses, name };
});

vi.mock("@/lib/api", () => ({
  api: () => ({
    // A route the fixture doesn't have is refused, as a server without it would: the floor draws without it.
    GET: async (path: string) =>
      path in FIXTURE.responses
        ? { data: FIXTURE.responses[path], response: new Response(null, { status: 200 }) }
        : { error: { error: { code: "not_found", message: "none" } }, response: new Response(null, { status: 404 }) },
  }),
  apiBase: () => "http://localhost:8000",
  apiHref: (path: string) => path,
}));
vi.mock("next/link", () => ({
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  default: ({ onNavigate, prefetch, scroll, ...rest }: Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
  useRouter: () => ({ replace: () => {}, push: () => {} }),
}));

// ---------------------------------------------------------------------------
// The page's Replay tab, and time
// ---------------------------------------------------------------------------

const FRAME_MS = 20;
let now = 0;
let frames: Array<[number, FrameRequestCallback]> = [];
let frameId = 0;

beforeEach(() => {
  renders.reset();
  now = 0;
  frames = [];
  window.history.replaceState(null, "", "/r/T/p/1/replay");
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push([++frameId, callback]);
    return frameId;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    frames = frames.filter(([other]) => other !== id);
  });
  // jsdom has no canvas; the floor draws nothing, and React's work is what is counted.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

afterEach(() => {
  cleanup();
  resetPlayheadForTests();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Run the next `n` animation frames, React committing after each as it does in a browser. */
function play(n: number) {
  for (let i = 0; i < n; i++) {
    now += FRAME_MS;
    const due = frames;
    frames = [];
    act(() => due.forEach(([, callback]) => callback(now)));
  }
}

async function openReplay() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const names = { mechanic: (id: string) => id, window: (id: string) => id };
  const pull = { code: "T", fight: 1, names, overview: { deaths: [] } } as unknown as PullValue;
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <PullProvider value={pull}>
          <ReplayAndTimeline replay={<ReplayView code="T" fight={1} />} timeline={<PullTimeline code="T" fight={1} />} />
        </PullProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(screen.getByTestId("replay-play")).toBeTruthy());
  await waitFor(() => expect(client.isFetching()).toBe(0));
  // The key list comes a frame after the floor.
  await waitFor(() => {
    play(1);
    expect(screen.getByRole("list", { name: "Key moments" })).toBeTruthy();
  });
  await waitFor(() => expect(screen.getByRole("group", { name: "Timeline markers" })).toBeTruthy());
  await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
}

const PARTS = ["ReplayBody", "ReplayStage", "ReplaySidePanel", "ReplayControls", "PullTimeline", "TimelineChart"] as const;

/** Press play, run 10 s of it, and leave the counts of those 10 s. */
function playTenSeconds() {
  fireEvent.click(screen.getByTestId("replay-play"));
  renders.reset();
  play(10_000 / FRAME_MS);
  expect(screen.getByTestId("replay-clock").textContent).toBe("0:10.0");
}

// ---------------------------------------------------------------------------
// The counts
// ---------------------------------------------------------------------------

describe("redraws over 10 s of playback", () => {
  it("with the Moments tab open", async () => {
    await openReplay();
    playTenSeconds();
    // TOO_OFTEN: once per 100 ms of the pull, all of them but the controls, which follow the playhead without React.
    const TOO_OFTEN = { ReplayBody: 100, ReplayStage: 100, ReplaySidePanel: 100 };
    expect(renders.of(...PARTS)).toEqual({ ...TOO_OFTEN, ReplayControls: 0, PullTimeline: 0, TimelineChart: 0 });
    // The key list is memoized and its props hold: only its own 250 ms reading of the playhead renders it.
    expect(renders.of("KeyList", "KeyRow", "FloorCaption")).toEqual({ KeyList: 40, KeyRow: 1, FloorCaption: 120 });
  });

  it("with the Raid tab open", async () => {
    await openReplay();
    fireEvent.click(screen.getByRole("tab", { name: "Raid" }));
    playTenSeconds();
    // TOO_OFTEN: the frames read the playhead every 250 ms (40 times), and the body hands them new props 100 times.
    // The two fall together every 500 ms, which is one render: 100 from the body and 20 more of their own.
    expect(renders.of("ReplayBody", "ReplayStage", "ReplaySidePanel", "RaidFrames", "Frame")).toEqual({
      ReplayBody: 100,
      ReplayStage: 100,
      ReplaySidePanel: 100,
      RaidFrames: 120,
      Frame: 2400,
    });
  });
});

describe("redraws over 10 s of playback with a key moment chosen", () => {
  it("leaves the moment's card and the controls alone", async () => {
    await openReplay();
    const rows = within(screen.getByRole("list", { name: "Key moments" })).getAllByRole("button");
    fireEvent.click(rows[0]!);
    await waitFor(() => expect(screen.getByTestId("replay-moment-card")).toBeTruthy());
    fireEvent.click(screen.getByTestId("replay-play"));
    renders.reset();
    play(10_000 / FRAME_MS);
    expect(screen.getByTestId("replay-clock").textContent).toBe("0:15.0");
    // Both are memoized and their props hold while it plays.
    expect(renders.of("ReplayBody", "WhyCard", "ReplayControls")).toEqual({ ReplayBody: 100, WhyCard: 0, ReplayControls: 0 });
  });
});

describe("redraws as the pointer crosses raid frames", () => {
  it("renders the whole replay for every player entered and left", async () => {
    await openReplay();
    fireEvent.click(screen.getByRole("tab", { name: "Raid" }));
    const roster = within(screen.getByTestId("replay-roster"));
    renders.reset();
    for (let id = 1; id <= 10; id++) {
      const frame = roster.getByRole("button", { name: new RegExp(`^${FIXTURE.name(id)},`) });
      fireEvent.pointerEnter(frame);
      fireEvent.pointerLeave(frame);
    }
    // TOO_OFTEN: 10 players entered and left is 20 changes of the linked player, each a render of all of these.
    expect(renders.of("ReplayBody", "ReplayStage", "ReplaySidePanel", "RaidFrames", "Frame")).toEqual({
      ReplayBody: 20,
      ReplayStage: 20,
      ReplaySidePanel: 20,
      RaidFrames: 20,
      Frame: 400,
    });
    expect(renders.of("ReplayControls", "PullTimeline")).toEqual({ ReplayControls: 0, PullTimeline: 0 });
  });
});

describe("a drag of the slider", () => {
  it("writes the address once, on release", async () => {
    await openReplay();
    const slider = screen.getByTestId("replay-slider");
    const writes = vi.spyOn(window.history, "replaceState");
    // The counter does see the section and the chart: they rendered as the page opened.
    expect(renders.of("PullTimeline", "TimelineChart").PullTimeline).toBeGreaterThan(0);
    expect(renders.of("TimelineChart").TimelineChart).toBeGreaterThan(0);
    renders.reset();
    fireEvent.pointerDown(slider, { button: 0 });
    for (let i = 1; i <= 50; i++) fireEvent.change(slider, { target: { value: String(i * 200) } });
    expect(writes).not.toHaveBeenCalled();
    fireEvent.pointerUp(slider);
    expect(window.location.search).toBe("?t=10000");
    expect(writes).toHaveBeenCalledTimes(1);
    // The section reads the whole focus, so the one write renders it.
    expect(renders.of("PullTimeline", "TimelineChart")).toEqual({ PullTimeline: 1, TimelineChart: 0 });
    // One per step of the live playhead, and one for the address gaining its first `t` on release.
    expect(renders.of("ReplayBody", "ReplayControls")).toEqual({ ReplayBody: 51, ReplayControls: 0 });
  });
});
