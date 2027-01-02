// apps/web/src/components/replay/replay-view.test.tsx
//
// What the replay reads off the playhead shows at the right moment of playback and after a scrub back (the phase, the
// followed player's death, the end of the pull), and pointing at a player links the floor and the raid frames both
// ways. Time is made up: one frame of playback is one call of a queued requestAnimationFrame callback, 20 ms after the
// last.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";
import { currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import { makeView, samplesBounds } from "./floor-geometry";
import { ReplayView } from "./replay-view";

// ---------------------------------------------------------------------------
// A made-up pull: two phases, and a first player who dies at 0:06. Its times are between tenths of a second, as a
// log's are.
// ---------------------------------------------------------------------------

const FIXTURE = vi.hoisted(() => {
  const track = (actor_id: number, x: number, y: number, untilMs: number) => {
    const t_ms = Array.from({ length: untilMs / 1000 + 1 }, (_, i) => i * 1000);
    return { actor_id, instance: null, t_ms, x: t_ms.map(() => x), y: t_ms.map(() => y), uimap_id: t_ms.map(() => 1) };
  };
  const tracks = [track(1, 10, 10, 6000), track(2, 40, 50, 20_000)];
  const positions = {
    pull_key: "T:1",
    positions_hash: "x",
    uimap_ids: [1],
    actors: [1, 2].map((id) => ({
      id, instance: null, name: `Player0${id}`, kind: "player", class_name: "Warrior", boss: false, role: "damage",
    })), // prettier-ignore
    tracks,
    health: [],
    debuffs: [],
  };
  const timeline = {
    pull_key: "T:1", ref: "ev:T:1:pull", duration_ms: 20_037, cutoff_ms: null,
    phases: [
      { id: "one", name: "Opening", start_ms: 0, end_ms: 8013 },
      { id: "two", name: "Burn", start_ms: 8013, end_ms: 20_037 },
    ],
    deaths: [{ ref: "ev:T:1:death:1", name: "Player01", t_ms: 6013, place: null }],
    cooldowns: [], windows: [], burns: [], dispels: [], damage_taken_per_s: [], healing_per_s: [], tank_holds: [],
    taunts: [], mechanics: [], failures: [],
  }; // prettier-ignore
  const responses: Record<string, unknown> = {
    "/v1/reports/{code}": { code: "T", title: null, total: 0, truncated: false, groups: [] },
    "/v1/reports/{code}/pulls/{fight}/positions": positions,
    "/v1/reports/{code}/pulls/{fight}/timeline": timeline,
    "/v1/reports/{code}/pulls/{fight}/findings": { findings: [] },
  };
  return { responses, tracks };
});

vi.mock("@/lib/api", () => ({
  api: () => ({
    GET: async (path: string) =>
      path in FIXTURE.responses
        ? { data: FIXTURE.responses[path], response: new Response(null, { status: 200 }) }
        : { error: { error: { code: "not_found", message: "none" } }, response: new Response(null, { status: 404 }) },
  }),
  apiBase: () => "http://localhost:8000",
  apiHref: (path: string) => path,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
  useRouter: () => ({ replace: () => {}, push: () => {} }),
}));

// ---------------------------------------------------------------------------
// The page, the canvas and time
// ---------------------------------------------------------------------------

const FRAME_MS = 20;
/** The floor's size under the stubbed layout: 800 px wide, and the height the stage gives that width. */
const FLOOR = { width: 800, height: 496 };
let now = 0;
let frames: Array<[number, FrameRequestCallback]> = [];
let frameId = 0;

beforeEach(() => {
  now = 0;
  frames = [];
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push([++frameId, callback]);
    return frameId;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    frames = frames.filter(([other]) => other !== id);
  });
  // jsdom has no canvas and lays nothing out. A canvas that takes every call, and a size, make the floor draw, so the
  // pointer can find a player on it.
  const context = new Proxy({} as Record<string | symbol, unknown>, {
    get: (own, key) => own[key] ?? (() => ({ width: 40, addColorStop: () => {} })),
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as CanvasRenderingContext2D);
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({
    left: 0, top: 0, right: FLOOR.width, bottom: 0, width: FLOOR.width, height: 0, x: 0, y: 0, toJSON: () => ({}),
  }); // prettier-ignore
});

afterEach(() => {
  cleanup();
  resetPlayheadForTests();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function openReplay(search = "") {
  window.history.replaceState(null, "", `/r/T/p/1/replay${search}`);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const names = { mechanic: (id: string) => id, window: (id: string) => id };
  const pull = { code: "T", fight: 1, names, overview: { deaths: [] } } as unknown as PullValue;
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <PullProvider value={pull}>
          <ReplayView code="T" fight={1} />
        </PullProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(screen.getByTestId("replay-play")).toBeTruthy());
  await waitFor(() => expect(client.isFetching()).toBe(0));
}

/** Run animation frames until playback reaches `ms`, React committing after each. */
function playTo(ms: number) {
  while ((currentPlayhead() ?? 0) < ms) {
    now += FRAME_MS;
    const due = frames;
    frames = [];
    act(() => due.forEach(([, callback]) => callback(now)));
  }
  expect(currentPlayhead()).toBe(ms);
}

const phase = () => screen.queryByTestId("replay-phase")?.textContent ?? null;
const followChip = () => screen.getByTestId("replay-follow-chip").textContent;
const playButton = () => screen.getByTestId("replay-play").getAttribute("aria-label");
const floor = () => screen.getByRole("group", { name: "Replay floor" });

// ---------------------------------------------------------------------------
// What playback shows, and when
// ---------------------------------------------------------------------------

describe("the replay through playback", () => {
  it("changes the phase and marks the followed player dead at their moments, also after a step back", async () => {
    await openReplay("?follow=1");
    fireEvent.click(screen.getByTestId("replay-play"));
    playTo(6000);
    expect(phase()).toBe("Opening");
    expect(followChip()).not.toContain("(dead)");
    playTo(6020);
    expect(followChip()).toContain("Following Player01 (dead)");
    playTo(8000);
    expect(phase()).toBe("Opening");
    playTo(8020);
    expect(phase()).toBe("Burn");

    // 5 s back while it plays: the first phase again, and the player alive again until their death comes round.
    fireEvent.keyDown(floor(), { key: "ArrowLeft" });
    expect(phase()).toBe("Opening");
    expect(followChip()).not.toContain("(dead)");
    expect(playButton()).toBe("Pause");
    playTo(6020);
    expect(followChip()).toContain("(dead)");
    playTo(8020);
    expect(phase()).toBe("Burn");
  });

  it("shows the end of the pull when playback reaches it, and not after a scrub back", async () => {
    await openReplay();
    fireEvent.click(screen.getByTestId("replay-play"));
    playTo(20_020);
    expect(screen.queryByText("End of the pull")).toBeNull();
    playTo(20_037);
    expect(screen.getByText("End of the pull")).toBeTruthy();
    expect(playButton()).toBe("Play from the start");

    fireEvent.change(screen.getByTestId("replay-slider"), { target: { value: "3000" } });
    expect(screen.queryByText("End of the pull")).toBeNull();
    expect(playButton()).toBe("Play");
    expect(phase()).toBe("Opening");
  });

  it("shows a death everywhere when paused exactly on it, and a phase at its first moment", async () => {
    await openReplay("?follow=1");
    fireEvent.click(screen.getByRole("button", { name: "Deaths 1" }));
    fireEvent.click(screen.getByRole("button", { name: /Player01.*Died/ }));
    expect(currentPlayhead()).toBe(6013);
    expect(followChip()).toContain("Following Player01 (dead)");
    expect(screen.getByTestId("replay-caption").textContent).toContain("1 of 2 players alive");
    fireEvent.click(screen.getByRole("tab", { name: "Raid" }));
    expect(screen.getByTestId("replay-roster").querySelector('[data-actor="1"]')!.hasAttribute("data-dead")).toBe(true);

    cleanup();
    await openReplay("?t=8013");
    expect(phase()).toBe("Burn");
  });
});

// ---------------------------------------------------------------------------
// The linked player
// ---------------------------------------------------------------------------

describe("pointing at a player", () => {
  const frame = (actorId: number) => screen.getByTestId("replay-roster").querySelector(`[data-actor="${actorId}"]`)!;
  const canvas = () => screen.getByTestId("replay-canvas");

  it("links their raid frame to their marker, and their marker to their frame", async () => {
    await openReplay();
    fireEvent.click(screen.getByRole("tab", { name: "Raid" }));

    fireEvent.pointerEnter(frame(1));
    expect(frame(1).hasAttribute("data-linked")).toBe(true);
    expect(canvas().dataset.linked).toBe("1");
    fireEvent.pointerLeave(frame(1));
    expect(frame(1).hasAttribute("data-linked")).toBe(false);
    expect(canvas().dataset.linked).toBe("");

    const view = makeView(samplesBounds(FIXTURE.tracks, 1)!, FLOOR.width, FLOOR.height);
    const [clientX, clientY] = view.toScreen(40, 50);
    fireEvent.pointerMove(canvas(), { clientX, clientY });
    expect(frame(2).hasAttribute("data-linked")).toBe(true);
    expect(frame(1).hasAttribute("data-linked")).toBe(false);
    expect(canvas().dataset.linked).toBe("2");
    fireEvent.pointerLeave(canvas());
    expect(frame(2).hasAttribute("data-linked")).toBe(false);
    expect(canvas().dataset.linked).toBe("");
  });
});
