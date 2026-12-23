import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { commitPlayhead, currentPlayhead, dropLivePlayhead, resetPlayheadForTests, setLivePlayhead, subscribePlayhead } from "./playhead";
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

  it("keeps a window the playhead stops inside, and replaces one it leaves", () => {
    at("?t=1000-11000");
    commitPlayhead(3000);
    expect(window.location.search).toBe("?t=1000-11000");
    expect(currentPlayhead()).toBe(3000);
    commitPlayhead(20_000);
    expect(window.location.search).toBe("?t=20000");
  });
});
