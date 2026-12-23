import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import { createLoopClock, PAGE_CLOCK } from "./clock";

describe("a loop's clock", () => {
  beforeEach(() => void vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] }));
  afterEach(() => {
    vi.useRealTimers();
    resetPlayheadForTests();
  });

  it("plays at normal speed, starts over at its end, and leaves the page's playhead alone", () => {
    window.history.replaceState(null, "", "/r/A/p/1?t=4000");
    const c = createLoopClock(10_000, 18_000);
    const seen = vi.fn();
    const stop = c.subscribe(seen);
    expect([c.now(), c.playing()]).toEqual([10_000, false]);
    c.play();
    vi.advanceTimersByTime(3_000);
    expect(c.now()).toBeGreaterThan(12_900);
    expect(c.now()).toBeLessThanOrEqual(13_000);
    vi.advanceTimersByTime(6_000);
    expect(c.now()).toBeGreaterThanOrEqual(10_900);
    expect(c.now()).toBeLessThanOrEqual(11_000);
    expect(seen.mock.calls.length).toBeGreaterThan(100);
    expect(currentPlayhead()).toBe(4000);
    expect(PAGE_CLOCK.now()).toBe(4000);
    stop();
    expect(c.playing()).toBe(false);
  });

  it("pauses, seeks inside itself and plays on from there", () => {
    const c = createLoopClock(10_000, 18_000, 15_000);
    c.subscribe(() => undefined);
    c.seek(99_000);
    expect(c.now()).toBe(18_000);
    c.seek(12_000);
    c.play();
    vi.advanceTimersByTime(1_000);
    c.pause();
    const held = c.now();
    expect(held).toBeGreaterThan(12_900);
    vi.advanceTimersByTime(1_000);
    expect(c.now()).toBe(held);
  });

  it("plays one loop at a time", () => {
    const a = createLoopClock(0, 8_000);
    const b = createLoopClock(20_000, 28_000);
    a.subscribe(() => undefined);
    b.subscribe(() => undefined);
    a.play();
    b.play();
    expect([a.playing(), b.playing()]).toEqual([false, true]);
    a.pause();
    expect(b.playing()).toBe(true);
    b.pause();
  });
});
