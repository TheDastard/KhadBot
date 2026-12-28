import { focusManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useOpenPull } from "@/components/open-pull/use-open-pull";
import { POLL_MS, useReview } from "@/components/review/use-review";

import { usePullOverview, usePullTimeline } from "./queries";

// The API's answers by route, and how often each was asked for.
const answers: Record<string, () => { status: number; data: unknown }> = {};
const asked: Record<string, number> = {};
vi.mock("./api", () => {
  const call = async (route: string) => {
    asked[route] = (asked[route] ?? 0) + 1;
    const { status, data } = answers[route]!();
    return { data, error: data, response: new Response(null, { status }) };
  };
  return { api: () => ({ GET: call, POST: (route: string) => call(`POST ${route}`) }), apiEvents: vi.fn(), healthApi: vi.fn() };
});

const PULL = "/v1/reports/{code}/pulls/{fight}";
const OVERVIEW = PULL;
const TIMELINE = `${PULL}/timeline`;
const reads = () => [asked[OVERVIEW] ?? 0, asked[TIMELINE] ?? 0];

/** The route's layout: it holds the pull's queries while `children`, a tab, come and go. */
function Layout({ children }: { children?: React.ReactNode }) {
  const overview = usePullOverview("A", 1);
  return (
    <>
      <p>{overview.isError ? "not loaded" : overview.data ? "loaded" : "loading"}</p>
      {children}
    </>
  );
}

function Replay() {
  const timeline = usePullTimeline("A", 1);
  return <p>{timeline.data ? "chart" : "no chart"}</p>;
}

let client: QueryClient;
const app = (tree: React.ReactNode) => <QueryClientProvider client={client}>{tree}</QueryClientProvider>;
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  // The app's own defaults (app/providers.tsx).
  client = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false } } });
  for (const key of Object.keys(asked)) delete asked[key];
  answers[OVERVIEW] = () => ({ status: 200, data: {} });
  answers[TIMELINE] = () => ({ status: 200, data: {} });
});
afterEach(() => {
  cleanup();
  client.clear();
  focusManager.setFocused(undefined);
  vi.useRealTimers();
});

describe("how long a pull's overview and timeline are good for", () => {
  it("asks once however long the pull stays open and whichever tab is shown", async () => {
    const { rerender } = render(app(<Layout />));
    await wait();
    expect(reads()).toEqual([1, 1]);
    for (let i = 0; i < 3; i++) {
      await wait(6 * 60_000);
      rerender(app(<Layout><Replay /></Layout>));
      await wait();
      expect(screen.getByText("chart")).toBeTruthy();
      rerender(app(<Layout />));
    }
    expect(reads()).toEqual([1, 1]);
  });

  it("asks for both again when the pull is opened again after half a minute, as for new records on the server", async () => {
    const { rerender } = render(app(<Layout />));
    await wait();
    rerender(app(null));
    await wait(10_000);
    rerender(app(<Layout><Replay /></Layout>));
    await wait();
    expect(reads()).toEqual([1, 1]);
    rerender(app(null));
    await wait(30_000);
    rerender(app(<Layout><Replay /></Layout>));
    await wait();
    expect(reads()).toEqual([2, 2]);
  });

  it("asks for both again when a review ends", async () => {
    let state = "running";
    answers[`${PULL}/review`] = () => ({ status: 200, data: { job: { id: "j1" } } });
    answers["/v1/jobs/{job_id}"] = () => ({ status: 200, data: { id: "j1", state, pulls: [] } });
    function Header() {
      useReview("A", 1);
      return null;
    }
    render(app(<Layout><Header /></Layout>));
    await wait(3 * POLL_MS);
    expect(reads()).toEqual([1, 1]);
    state = "done";
    await wait(2 * POLL_MS);
    expect(reads()).toEqual([2, 2]);
  });

  it("asks for both again once a pull is loaded, and shows it", async () => {
    let loaded = false;
    const pull = () =>
      loaded ? { status: 200, data: {} } : { status: 404, data: { code: "pull_not_found", message: "No such pull." } };
    answers[OVERVIEW] = pull;
    answers[TIMELINE] = pull;
    answers["POST /v1/reports"] = () => ({ status: 200, data: { ready: true, job: null } });
    function Opening() {
      useOpenPull("A", 1);
      return null;
    }
    const { rerender } = render(app(<Layout />));
    await wait();
    expect(screen.getByText("not loaded")).toBeTruthy();
    loaded = true;
    rerender(app(<Layout><Opening /></Layout>));
    await wait();
    rerender(app(<Layout><Replay /></Layout>));
    await wait();
    expect(screen.getByText("loaded")).toBeTruthy();
    expect(screen.getByText("chart")).toBeTruthy();
  });
});
