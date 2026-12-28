import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  commitPlayhead,
  currentPlayhead,
  dropLivePlayhead,
  resetPlayheadForTests,
  setLivePlayhead,
  subscribePlayhead,
  usePlayheadSlice,
} from "./playhead";
import { replaceFocus } from "./focus";

function at(search: string) {
  window.history.replaceState(null, "", `/r/X/p/1${search}`);
}

describe("the shared playhead", () => {
  beforeEach(() => {
    resetPlayheadForTests();
    at("");
  });
  afterEach(() => at(""));

  it("reads the URL's t", () => {
    expect(currentPlayhead()).toBeNull();
    at("?t=4200");
    expect(currentPlayhead()).toBe(4200);
    at("?t=1000-11000");
    expect(currentPlayhead()).toBe(1000);
  });

  it("moves live without writing the URL, and commits on request", () => {
    at("?t=4200&ref=a");
    const seen = vi.fn();
    const off = subscribePlayhead(seen);
    setLivePlayhead(5000);
    expect(currentPlayhead()).toBe(5000);
    expect(window.location.search).toBe("?t=4200&ref=a");
    commitPlayhead(6000.4);
    expect(window.location.search).toBe("?t=6000&ref=a");
    expect(currentPlayhead()).toBe(6000);
    expect(seen).toHaveBeenCalled();
    off();
  });

  it("gives way to any later change of t", () => {
    at("?t=4200");
    setLivePlayhead(5000);
    replaceFocus({ playhead: 100 });
    expect(currentPlayhead()).toBe(100);
  });

  it("belongs to its pull, on every tab of it", () => {
    at("?t=4200");
    setLivePlayhead(5000);
    window.history.pushState(null, "", "/r/X/p/1/deaths?t=4200");
    expect(currentPlayhead()).toBe(5000);
    window.history.pushState(null, "", "/r/X/p/2/deaths?t=4200");
    expect(currentPlayhead()).toBe(4200);
  });

  it("is forgotten when the replay leaves the page, except inside a window, its only record", () => {
    at("?t=4200");
    setLivePlayhead(5000);
    dropLivePlayhead();
    expect(currentPlayhead()).toBe(4200);
    at("?t=1000-11000");
    setLivePlayhead(5000);
    dropLivePlayhead();
    expect(currentPlayhead()).toBe(5000);
  });

  it("renders a slice's reader only when its value changes, and reads a new selector at once", () => {
    let renders = 0;
    const { result, rerender } = renderHook(
      ({ from }) => {
        renders += 1;
        return usePlayheadSlice((ms) => (ms ?? 0) >= from);
      },
      { initialProps: { from: 1000 } },
    );
    expect(result.current).toBe(false);
    act(() => setLivePlayhead(500));
    act(() => setLivePlayhead(999));
    expect(renders).toBe(1);
    act(() => setLivePlayhead(1000));
    expect([result.current, renders]).toEqual([true, 2]);
    rerender({ from: 2000 });
    expect(result.current).toBe(false);
    act(() => setLivePlayhead(2000));
    expect(result.current).toBe(true);
    act(() => commitPlayhead(1500));
    expect(result.current).toBe(false);
  });

  it("keeps a window the playhead stops inside, and replaces one it leaves", () => {
    at("?t=1000-11000");
    commitPlayhead(3000);
    expect(window.location.search).toBe("?t=1000-11000");
    expect(currentPlayhead()).toBe(3000);
    commitPlayhead(20_000);
    expect(window.location.search).toBe("?t=20000");
  });
});
