// apps/web/src/components/replay/slider.test.tsx
//
// The slider in the replay itself, with its playback loop: a drag while playing pauses it and writes the address for
// the first move and the release only, and a drag while paused writes it on release. What the slider does on its own
// (keys, cancel, blur, a zoomed window) is in controls.test.tsx.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";
import { currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import { ReplayView } from "./replay-view";

vi.mock("@/lib/api", () => {
  const responses: Record<string, unknown> = {
    "/v1/reports/{code}/pulls/{fight}/positions": {
      pull_key: "T:1", positions_hash: "x", uimap_ids: [], actors: [], tracks: [], health: [], debuffs: [],
    }, // prettier-ignore
    "/v1/reports/{code}/pulls/{fight}/timeline": {
      pull_key: "T:1", ref: "ev:T:1:pull", duration_ms: 60_000, cutoff_ms: null, phases: [], deaths: [], cooldowns: [],
      windows: [], burns: [], dispels: [], damage_taken_per_s: [], healing_per_s: [], tank_holds: [], taunts: [],
      mechanics: [], failures: [],
    }, // prettier-ignore
  };
  return {
    api: () => ({
      GET: async (path: string) =>
        path in responses
          ? { data: responses[path], response: new Response(null, { status: 200 }) }
          : { error: { error: { code: "not_found", message: "none" } }, response: new Response(null, { status: 404 }) },
    }),
    apiBase: () => "http://localhost:8000",
    apiHref: (path: string) => path,
  };
});
vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
  useRouter: () => ({ replace: () => {}, push: () => {} }),
}));

let now = 0;
let frames: Array<[number, FrameRequestCallback]> = [];
let frameId = 0;

beforeEach(() => {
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
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

afterEach(() => {
  cleanup();
  resetPlayheadForTests();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Run the next `n` animation frames, 20 ms apart. */
function play(n: number) {
  for (let i = 0; i < n; i++) {
    now += 20;
    const due = frames;
    frames = [];
    act(() => due.forEach(([, callback]) => callback(now)));
  }
}

it("pauses playback on a drag and writes the released time", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const names = { mechanic: (id: string) => id, window: (id: string) => id, phase: () => null };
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
  const slider = screen.getByTestId("replay-slider");
  const playButton = screen.getByTestId("replay-play");
  fireEvent.click(playButton);
  play(50);
  expect(currentPlayhead()).toBe(1000);
  const writes = vi.spyOn(window.history, "replaceState");

  fireEvent.pointerDown(slider, { button: 0 });
  fireEvent.change(slider, { target: { value: "20000" } });
  expect(playButton.getAttribute("aria-label")).toBe("Play");
  expect(window.location.search).toBe("?t=20000");
  for (let i = 1; i <= 30; i++) fireEvent.change(slider, { target: { value: String(20_000 + i * 100) } });
  play(10);
  // Paused: the frames move nothing.
  expect(currentPlayhead()).toBe(23_000);
  fireEvent.pointerUp(slider);
  expect(window.location.search).toBe("?t=23000");
  expect(writes).toHaveBeenCalledTimes(2);

  // And playing again carries on from the released time.
  fireEvent.click(playButton);
  play(50);
  expect(currentPlayhead()).toBe(24_000);
});
