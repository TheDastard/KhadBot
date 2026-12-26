import { describe, expect, it } from "vitest";

import {
  parsePullPath,
  parseWindowSubject,
  burnSubject,
  parseBurnSubject,
  PULL_TABS,
  pullSearch,
  pullTabPath,
  recordPagePath,
  tabSearch,
  windowSubject,
} from "./pull-route";
import { parseRef } from "./refs";

const REF = "ev:A:1:mech:waves";
const get = (search: string) => Object.fromEntries(new URLSearchParams(search));

describe("a pull's addresses", () => {
  it("reads back every tab's path, Summary being the pull's own", () => {
    expect(pullTabPath("A", 1, "summary")).toBe("/r/A/p/1");
    expect(pullTabPath("A", 1, "deaths")).toBe("/r/A/p/1/deaths");
    for (const { id } of PULL_TABS) {
      expect(parsePullPath(pullTabPath("A", 1, id))).toEqual({ code: "A", fight: 1, tab: id, subject: null });
    }
    expect(parsePullPath("/r/A/p/1/deaths/")?.tab).toBe("deaths");
  });

  it("reads back a subject whatever its letters", () => {
    for (const subject of ["waves", "a/b c?d", "100%"]) {
      const path = pullTabPath("A", 1, "mechanics", subject);
      expect(parsePullPath(path)).toEqual({ code: "A", fight: 1, tab: "mechanics", subject });
    }
    expect(parsePullPath("/r/A/p/1/mechanics/100%")?.subject).toBe("100%");
  });

  it("gives a player a page by their actor ID, which they keep on another pull", () => {
    expect(pullTabPath("A", 1, "players", "7")).toBe("/r/A/p/1/players/7");
    expect(parsePullPath("/r/A/p/1/players/7")).toEqual({ code: "A", fight: 1, tab: "players", subject: "7" });
    expect(PULL_TABS.find((t) => t.id === "players")?.subject).toBe("carries");
  });

  it("gives a mechanic's record its page, and one without a page none", () => {
    expect(recordPagePath(parseRef(REF)!)).toBe("/r/A/p/1/mechanics/waves");
    expect(recordPagePath(parseRef("ev:A:1:event:4")!)).toBeNull();
  });

  it("reads back one hit of a damage window, which is its record's own page", () => {
    const subject = windowSubject("rage of?", 2);
    const path = pullTabPath("A", 1, "throughput", subject);
    expect(path).toBe("/r/A/p/1/throughput/windows/rage%20of%3F/2");
    expect(parsePullPath(path)).toEqual({ code: "A", fight: 1, tab: "throughput", subject });
    expect(parseWindowSubject(subject)).toEqual({ windowId: "rage of?", n: 2 });
    expect(recordPagePath(parseRef("ev:A:1:win:imbibe:2")!)).toBe("/r/A/p/1/throughput/windows/imbibe/2");
    expect(recordPagePath(parseRef("ev:A:1:cd:7:1")!)).toBeNull();
  });

  it("reads Throughput's views and one occurrence of a burn window, which is its record's own page", () => {
    for (const subject of ["burns", "tanks", burnSubject("living_venoms", 4)]) {
      const path = pullTabPath("A", 1, "throughput", subject);
      expect(path).toBe(`/r/A/p/1/throughput/${subject}`);
      expect(parsePullPath(path)).toEqual({ code: "A", fight: 1, tab: "throughput", subject });
    }
    expect(parseBurnSubject("burns")).toBeNull();
    expect(parseBurnSubject("burns/living_venoms/4")).toEqual({ burnId: "living_venoms", n: 4 });
    expect(recordPagePath(parseRef("ev:A:1:burn:living_venoms:4")!)).toBe("/r/A/p/1/throughput/burns/living_venoms/4");
  });

  it.each(["throughput/tanks/1", "throughput/burns/venoms", "throughput/burns/venoms/0", "players/bob", "players/0", "players/7/8", "summary", "replay/3", "throughput/x", "throughput/windows/imbibe", "throughput/windows/imbibe/0", "throughput/windows/imbibe/2/3", "throughput/spikes/imbibe/2", "deaths/1/2"])("knows %s is no page of a pull", (rest) => {
    expect(parsePullPath(`/r/A/p/1/${rest}`)).toEqual({ code: "A", fight: 1, tab: null, subject: null });
  });

  it.each(["/", "/r/A", "/r/A/p", "/r/A/p/x", "/account"])("knows %s is no pull's address", (path) => {
    expect(parsePullPath(path)).toBeNull();
  });
});

describe("what a link keeps", () => {
  const now = new URLSearchParams({ t: "1000-11000", ref: REF, c: "2", follow: "7", full: "1", x: "y" });

  it("another tab: the whole focus, and nothing else", () => {
    expect(get(tabSearch(now))).toEqual({ t: "1000-11000", ref: REF, c: "2", follow: "7", full: "1" });
    expect(tabSearch(new URLSearchParams("x=y"))).toBe("");
  });

  it("another pull: the playhead as one moment, the followed player and full, never the ref", () => {
    expect(get(pullSearch(now, 4000.4, 60_000))).toEqual({ t: "4000", follow: "7", full: "1" });
    expect(get(pullSearch(now, 60_000, 60_000)).t).toBe("60000");
    // The preset a link opened the timeline in goes to the other pull's Replay, but not to another tab.
    const visit = new URLSearchParams({ t: "1000-11000", preset: "survival", from: "deaths" });
    expect(get(pullSearch(visit, 4000, 60_000))).toEqual({ t: "4000", preset: "survival", from: "deaths" });
    expect(get(tabSearch(visit))).toEqual({ t: "1000-11000" });
  });

  it("another pull that was over by then: no playhead", () => {
    expect(get(pullSearch(now, 60_001, 60_000))).toEqual({ follow: "7", full: "1" });
    expect(pullSearch(new URLSearchParams(), null, 60_000)).toBe("");
  });
});
