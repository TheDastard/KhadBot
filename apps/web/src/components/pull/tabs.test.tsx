import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Profiler, type ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { replaceFocus } from "@/lib/focus";
import { currentPlayhead, resetPlayheadForTests, setLivePlayhead } from "@/lib/playhead";

import { PullTabs } from "./tabs";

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
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));

const at = (url: string) => window.history.replaceState(null, "", url);
const link = (name: string) => screen.getByRole("link", { name }) as HTMLAnchorElement;
const here = () => window.location.pathname + window.location.search;
const REF = "ev:A:1:death:2";

beforeEach(() => {
  resetPlayheadForTests();
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  at("/r/A/p/1/deaths?t=4000&follow=7");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  at("/");
});

describe("PullTabs", () => {
  it("is a named nav of links in order, the open one current", () => {
    render(<PullTabs code="A" fight={1} current="deaths" />);
    expect(screen.getByRole("navigation", { name: "Pull pages" })).toBeTruthy();
    expect(screen.getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href"), l.getAttribute("aria-current")])).toEqual([
      ["Summary", "/r/A/p/1?follow=7", null],
      ["Deaths", "/r/A/p/1/deaths?follow=7", "page"],
      ["Mechanics", "/r/A/p/1/mechanics?follow=7", null],
      ["Throughput", "/r/A/p/1/throughput?follow=7", null],
      ["Players", "/r/A/p/1/players?follow=7", null],
      ["Replay", "/r/A/p/1/replay?follow=7", null],
    ]);
  });

  it("scrolls a row too narrow for every tab to the open one, and leaves a wide one alone", () => {
    vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockReturnValue(400);
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(80);
    vi.spyOn(Element.prototype, "scrollWidth", "get").mockReturnValue(560);
    const clientWidth = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(300);
    const { rerender } = render(<PullTabs code="A" fight={1} current="players" />);
    const row = screen.getByRole("navigation", { name: "Pull pages" });
    expect(row.scrollLeft).toBe(290);
    row.scrollLeft = 0;
    rerender(<PullTabs code="A" fight={1} current="players" numbers={{ deaths: 10 }} />);
    expect(row.scrollLeft).toBe(290);
    row.scrollLeft = 0;
    clientWidth.mockReturnValue(900);
    rerender(<PullTabs code="A" fight={1} current="replay" />);
    expect(row.scrollLeft).toBe(0);
  });

  it("draws a tab's number only when there is one to draw", () => {
    render(<PullTabs code="A" fight={1} current="summary" numbers={{ deaths: 10, mechanics: 0 }} />);
    expect(screen.getByRole("link", { name: "Deaths, 10 to look at" })).toBeTruthy();
    expect(document.querySelectorAll("[data-tab-number]")).toHaveLength(1);
  });

  it("offers Include after the wipe only on a pull with a death cutoff", () => {
    const { rerender } = render(<PullTabs code="A" fight={1} current="summary" />);
    expect(screen.queryByRole("switch")).toBeNull();
    rerender(<PullTabs code="A" fight={1} current="summary" hasCutoff />);
    fireEvent.click(screen.getByRole("switch", { name: "Include after the wipe" }));
    expect(new URLSearchParams(window.location.search).get("full")).toBe("1");
  });

  it("adds a history entry on a plain click, both entries holding the playhead", () => {
    render(<PullTabs code="A" fight={1} current="deaths" />);
    const push = vi.spyOn(window.history, "pushState");
    const replace = vi.spyOn(window.history, "replaceState");
    act(() => setLivePlayhead(5000));
    fireEvent.click(link("Replay"));
    expect(replace.mock.lastCall?.[2]).toBe("/r/A/p/1/deaths?t=5000&follow=7");
    expect(push).toHaveBeenCalledOnce();
    expect(here()).toBe("/r/A/p/1/replay?t=5000&follow=7");
    expect(currentPlayhead()).toBe(5000);
    // The tab already open adds nothing.
    fireEvent.click(link("Replay"));
    expect(push).toHaveBeenCalledOnce();
  });

  it("holds the whole address once the reader reaches for a link", () => {
    render(<PullTabs code="A" fight={1} current="deaths" />);
    act(() => replaceFocus({ ref: REF, playhead: 4000 }));
    act(() => setLivePlayhead(5000));
    const whole = { t: "5000", follow: "7", ref: REF };
    const query = (name: string) => Object.fromEntries(new URL(link(name).href).searchParams);
    fireEvent.pointerDown(link("Replay"));
    expect(query("Replay")).toEqual(whole);
    act(() => link("Mechanics").focus());
    expect(query("Mechanics")).toEqual(whole);
    // A zoomed window stays one, as it does for the click.
    act(() => replaceFocus({ t: { startMs: 1000, endMs: 11_000 } }));
    fireEvent.pointerDown(link("Replay"));
    expect(query("Replay").t).toBe("1000-11000");
  });

  it("draws nothing again as the playhead and the selection move", () => {
    const drawn = vi.fn();
    render(
      <Profiler id="tabs" onRender={drawn}>
        <PullTabs code="A" fight={1} current="deaths" />
      </Profiler>,
    );
    drawn.mockClear();
    act(() => setLivePlayhead(5000));
    act(() => replaceFocus({ playhead: 6000 }));
    act(() => replaceFocus({ ref: REF }));
    expect(drawn).not.toHaveBeenCalled();
    act(() => replaceFocus({ follow: 9 }));
    expect(drawn).toHaveBeenCalled();
    expect(link("Replay").getAttribute("href")).toBe("/r/A/p/1/replay?follow=9");
  });
});
