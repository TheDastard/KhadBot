import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  focusHref,
  focusSearch,
  parseCluster,
  parseFocus,
  parseFollow,
  parsePlayhead,
  parseWindow,
  replaceFocus,
  useFocus,
  useFocusActions,
  useFocusCluster,
  useFocusRef,
  useIsFocusedRef,
  windowAround,
} from "./focus";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

const REF = "ev:H7z1fqDXjRTFnbtg:15:death:2";

describe("parseWindow", () => {
  it("reads start-end in whole milliseconds", () => {
    expect(parseWindow("420341-430341")).toEqual({ startMs: 420341, endMs: 430341 });
  });

  it.each([null, "", "430-420", "5-5", "a-b", "1.5-3", "-1-3", "10"])("rejects %j", (text) => {
    expect(parseWindow(text)).toBeNull();
  });
});

describe("parseCluster", () => {
  it("reads a positive whole number", () => {
    expect(parseCluster("2")).toBe(2);
    expect(parseCluster("17")).toBe(17);
  });

  it.each([null, "", "0", "-1", "02", "2.0", "1e3", " 2", "2a", "99999999999999999999"])("rejects %j", (text) => {
    expect(parseCluster(text)).toBeNull();
  });
});

describe("windowAround", () => {
  it("centres a 10 s window and never starts before zero", () => {
    expect(windowAround(425_341)).toEqual({ startMs: 420_341, endMs: 430_341 });
    expect(windowAround(2_000)).toEqual({ startMs: 0, endMs: 10_000 });
  });
});

describe("parseFocus and focusSearch", () => {
  it("reads ref, c, t and full", () => {
    expect(parseFocus(new URLSearchParams(`ref=${REF}&c=3&t=1-2&full=1&x=y`))).toEqual({
      ref: REF,
      c: 3,
      f: null,
      t: { startMs: 1, endMs: 2 },
      playhead: 1,
      full: true,
      follow: null,
    });
    expect(parseFocus(new URLSearchParams("full=true&t=bad&ref=&c=2"))).toEqual({
      ref: null,
      c: null,
      f: null,
      t: null,
      playhead: null,
      full: false,
      follow: null,
    });
    expect(parseFocus(new URLSearchParams(`ref=${REF}&c=x`)).c).toBeNull();
  });

  it("reads the playhead from t as one moment or a window's start, and follow as an actor ID", () => {
    expect(parsePlayhead("470800")).toBe(470_800);
    expect(parsePlayhead("420341-430341")).toBe(420_341);
    expect(parsePlayhead("4.5")).toBeNull();
    expect(parsePlayhead("-3")).toBeNull();
    expect(parsePlayhead(null)).toBeNull();
    expect(parseFocus(new URLSearchParams("t=1200&follow=12"))).toMatchObject({ t: null, playhead: 1200, follow: 12 });
    expect(parseFollow("12")).toBe(12);
    expect(parseFollow("012")).toBeNull();
    expect(parseFollow("0")).toBeNull();
    expect(parseFollow("abc")).toBeNull();
    expect(parseFollow(null)).toBeNull();
  });

  it("writes the playhead as one moment, replacing a window, and follow beside the rest", () => {
    const current = new URLSearchParams("t=1-2&ref=a");
    expect(focusSearch(current, { playhead: 1234.6 })).toBe("t=1235&ref=a");
    expect(focusSearch(current, { playhead: null })).toBe("ref=a");
    expect(focusSearch(current, { t: { startMs: 5, endMs: 9 }, playhead: 1 })).toBe("t=5-9&ref=a");
    expect(focusSearch(current, { follow: 12 })).toBe("t=1-2&ref=a&follow=12");
    expect(focusSearch(new URLSearchParams("follow=12"), { follow: null })).toBe("");
    expect(focusSearch(new URLSearchParams("follow=12"), { follow: -1 })).toBe("");
  });

  it("sets c with a ref and drops it when the ref changes without one", () => {
    const MECH = "ev:A:1:mech:rage";
    const withC = new URLSearchParams(focusSearch(new URLSearchParams("full=1"), { ref: MECH, c: 2 }));
    expect(withC.get("ref")).toBe(MECH);
    expect(withC.get("c")).toBe("2");
    expect(new URLSearchParams(focusSearch(withC, { t: { startMs: 1, endMs: 2 } })).get("c")).toBe("2");
    expect(new URLSearchParams(focusSearch(withC, { ref: REF })).has("c")).toBe(false);
    expect(new URLSearchParams(focusSearch(withC, { ref: MECH })).has("c")).toBe(false);
    expect(focusSearch(withC, { ref: null })).toBe("full=1");
    expect(focusSearch(new URLSearchParams(), { c: 2 })).toBe("");
    expect(new URLSearchParams(focusSearch(withC, { ref: MECH, c: 0 })).has("c")).toBe(false);
  });

  it("sets f like c, and the two exclude each other", () => {
    const MECH = "ev:A:1:mech:shell";
    const withF = new URLSearchParams(focusSearch(new URLSearchParams(), { ref: MECH, f: 3 }));
    expect([withF.get("ref"), withF.get("c"), withF.get("f")]).toEqual([MECH, null, "3"]);
    expect(parseFocus(withF)).toMatchObject({ c: null, f: 3 });
    expect(new URLSearchParams(focusSearch(withF, { ref: MECH })).has("f")).toBe(false);
    const toC = new URLSearchParams(focusSearch(withF, { ref: MECH, c: 1 }));
    expect([toC.get("c"), toC.has("f")]).toEqual(["1", false]);
    // A hand-written URL with both reads as the cluster.
    expect(parseFocus(new URLSearchParams(`ref=${MECH}&c=2&f=3`))).toMatchObject({ c: 2, f: null });
    expect(parseFocus(new URLSearchParams("f=3")).f).toBeNull();
  });

  it("changes only what it is given and keeps other parameters", () => {
    const current = new URLSearchParams("x=y&full=1");
    expect(focusSearch(current, { ref: REF })).toBe(`x=y&full=1&ref=${encodeURIComponent(REF)}`);
    expect(focusSearch(current, { full: false })).toBe("x=y");
    expect(focusSearch(new URLSearchParams("t=1-2&ref=a"), { t: null, ref: null })).toBe("");
    expect(focusHref("/p", new URLSearchParams(), { t: { startMs: 3, endMs: 9 } })).toBe("/p?t=3-9");
    expect(focusHref("/p", new URLSearchParams("t=1-2"), { t: null })).toBe("/p");
  });
});

describe("useFocus", () => {
  const PATH = "/r/H7z1fqDXjRTFnbtg/p/15";
  beforeEach(() => {
    window.history.replaceState(null, "", PATH);
  });

  it("reads the URL", () => {
    window.history.replaceState(null, "", `${PATH}?ref=${encodeURIComponent(REF)}&full=1`);
    const { result } = renderHook(() => useFocus());
    expect(result.current.ref).toBe(REF);
    expect(result.current.parsedRef).toEqual({ kind: "death", report: "H7z1fqDXjRTFnbtg", fight: 15, n: 2 });
    expect(result.current.full).toBe(true);
    expect(result.current.t).toBeNull();
  });

  it("replaces the history entry for each change without a router navigation, and the slices follow", () => {
    window.history.replaceState(null, "", `${PATH}?full=1`);
    const before = window.history.length;
    const { result } = renderHook(() => useFocus());
    act(() => result.current.setRef(REF));
    expect(window.location.pathname + window.location.search).toBe(`${PATH}?full=1&ref=${encodeURIComponent(REF)}`);
    expect(result.current.ref).toBe(REF);
    act(() => result.current.setWindow(windowAround(425_341)));
    expect(window.location.search).toBe(`?full=1&ref=${encodeURIComponent(REF)}&t=420341-430341`);
    expect(result.current.t).toEqual({ startMs: 420_341, endMs: 430_341 });
    act(() => result.current.setFocus({ ref: null, t: null, full: false }));
    expect(window.location.pathname + window.location.search).toBe(PATH);
    expect(result.current.full).toBe(false);
    expect(window.history.length).toBe(before);
  });

  it("sets a mechanic's ref and cluster in one replace, and a later ref change clears the cluster", () => {
    const MECH = "ev:H7z1fqDXjRTFnbtg:15:mech:rage";
    const before = window.history.length;
    const { result } = renderHook(() => ({ c: useFocusCluster(), ref: useFocusRef(), actions: useFocusActions() }));
    expect(result.current.c).toBeNull();
    act(() => result.current.actions.setRefAtCluster(MECH, 3));
    expect(window.location.search).toBe(`?ref=${encodeURIComponent(MECH)}&c=3`);
    expect(result.current).toMatchObject({ ref: MECH, c: 3 });
    act(() => result.current.actions.setRef(REF));
    expect(window.location.search).toBe(`?ref=${encodeURIComponent(REF)}`);
    expect(result.current.c).toBeNull();
    expect(window.history.length).toBe(before);
  });

  it("reads c from a reloaded URL", () => {
    window.history.replaceState(null, "", `${PATH}?ref=ev:H7z1fqDXjRTFnbtg:15:mech:rage&c=2`);
    const { result } = renderHook(() => useFocus());
    expect(result.current.c).toBe(2);
  });

  it("re-renders a slice only when its own value changes", () => {
    let renders = 0;
    const { result } = renderHook(() => {
      renders += 1;
      return useIsFocusedRef(REF);
    });
    const start = renders;
    act(() => replaceFocus({ ref: "ev:H7z1fqDXjRTFnbtg:15:death:3" }));
    expect(renders).toBe(start);
    act(() => replaceFocus({ ref: REF }));
    expect(result.current).toBe(true);
    expect(renders).toBe(start + 1);
    act(() => replaceFocus({ full: true }));
    expect(renders).toBe(start + 1);
  });

  it("follows Back", () => {
    const { result } = renderHook(() => useFocusRef());
    act(() => replaceFocus({ ref: REF }));
    expect(result.current).toBe(REF);
    act(() => {
      window.history.replaceState(null, "", PATH);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(result.current).toBeNull();
  });

  it("gives an unknown ref no parsed form", () => {
    window.history.replaceState(null, "", `${PATH}?ref=garbage`);
    const { result } = renderHook(() => useFocus());
    expect(result.current.ref).toBe("garbage");
    expect(result.current.parsedRef).toBeNull();
  });
});
