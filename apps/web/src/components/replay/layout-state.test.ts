import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import {
  BESIDE_MIN_WIDTH,
  DEFAULT_PREFERENCE,
  LAYOUT_STORAGE_KEY,
  effectiveLayout,
  followWindow,
  parsePreference,
  resetLayoutStoreForTests,
  serializePreference,
  useLayoutPreference,
  windowLabel,
} from "./layout-state";

afterEach(() => {
  window.localStorage.clear();
  resetLayoutStoreForTests();
});

describe("the preference", () => {
  it("defaults to Stacked with a one minute window", () => {
    expect(DEFAULT_PREFERENCE).toEqual({ layout: "stacked", windowMs: 60_000 });
    expect(parsePreference(null)).toEqual(DEFAULT_PREFERENCE);
  });

  it("round-trips and reads anything malformed as the default", () => {
    const pref = { layout: "beside", windowMs: 30_000 } as const;
    expect(parsePreference(serializePreference(pref))).toEqual(pref);
    expect(parsePreference("{not json")).toEqual(DEFAULT_PREFERENCE);
    expect(parsePreference('{"layout":"sideways","windowMs":45000}')).toEqual(DEFAULT_PREFERENCE);
    expect(parsePreference('{"layout":"beside"}')).toEqual({ layout: "beside", windowMs: 60_000 });
  });

  it("is read and written in this browser's storage, never the URL", () => {
    const { result } = renderHook(() => useLayoutPreference());
    expect(result.current.preference.layout).toBe("stacked");
    act(() => result.current.setLayout("beside"));
    expect(result.current.preference.layout).toBe("beside");
    act(() => result.current.setWindow(120_000));
    expect(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)!)).toEqual({ layout: "beside", windowMs: 120_000 });
    expect(window.location.search).toBe("");
    // A second reader (a reload) sees the saved choice.
    const { result: again } = renderHook(() => useLayoutPreference());
    expect(again.current.preference).toEqual({ layout: "beside", windowMs: 120_000 });
  });
});

describe("the narrow-window fallback", () => {
  it("draws Stacked below the minimum width and Beside at or above it", () => {
    expect(effectiveLayout("beside", BESIDE_MIN_WIDTH - 1)).toBe("stacked");
    expect(effectiveLayout("beside", BESIDE_MIN_WIDTH)).toBe("beside");
    expect(effectiveLayout("stacked", 4000)).toBe("stacked");
  });
});

describe("followWindow", () => {
  it("centres the playhead and holds the window inside the pull", () => {
    expect(followWindow(100_000, 60_000, 300_000)).toEqual({ startMs: 70_000, endMs: 130_000 });
    expect(followWindow(5000, 60_000, 300_000)).toEqual({ startMs: 0, endMs: 60_000 });
    expect(followWindow(295_000, 60_000, 300_000)).toEqual({ startMs: 240_000, endMs: 300_000 });
    expect(followWindow(10_000, 60_000, 40_000)).toEqual({ startMs: 0, endMs: 40_000 });
  });

  it("labels the windows", () => {
    expect([30_000, 60_000, 120_000].map(windowLabel)).toEqual(["30 s", "1 min", "2 min"]);
  });
});
