// apps/web/src/components/replay/followed-request.test.tsx
//
// The followed player's casts are asked for only while somebody is followed.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PullTimelineData } from "./moments/marks";
import type { PullPositionsData } from "./tracks";
import { useScene } from "./use-scene";

const get = vi.hoisted(() => vi.fn((path: string, init?: unknown) => Promise.resolve({ data: null, response: { ok: true }, path, init })));
vi.mock("@/lib/api", () => ({ api: () => ({ GET: get }) }));
vi.mock("@/components/pull/use-pull-context", () => ({ usePullContext: () => ({ names: {}, group: undefined }) }));
vi.mock("@/components/pull/queries", () => ({ useReportAbilities: () => ({}) }));
vi.mock("@/components/shared/boss-art", () => ({ useBossArt: () => ({}) }));
vi.mock("./queries", () => ({ useArenaList: () => ({}) }));

const positions = { actors: [], health: [], units: [], tracks: [] } as unknown as PullPositionsData;
const timeline = { deaths: [], phases: [], failures: [], mechanics: [], clusters: [], casts: [], hits: [] } as unknown as PullTimelineData;
const casts = () => get.mock.calls.filter(([path]) => path.endsWith("/scene/casts"));

describe("the followed player's casts", () => {
  it("are asked for only once somebody is followed", async () => {
    const client = new QueryClient();
    const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    const { rerender } = renderHook(({ follow }: { follow: number | null }) => useScene("code", 1, positions, timeline, follow), {
      wrapper,
      initialProps: { follow: null as number | null },
    });
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(casts()).toEqual([]);
    rerender({ follow: 5 });
    await waitFor(() => expect(casts()).toHaveLength(1));
    expect(casts()[0]![1]).toEqual({ params: { path: { code: "code", fight: 1 }, query: { player: 5 } } });
  });
});
