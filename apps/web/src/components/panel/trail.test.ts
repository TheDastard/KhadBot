import { describe, expect, it } from "vitest";

import { CLOSED, reduceWindow, shownEntry, type WindowEvent, type WindowState } from "./trail";

const PULL = "/r/A/p/1";
const url = (ref: string | null, over: Partial<Extract<WindowEvent, { type: "url" }>> = {}): WindowEvent => ({
  type: "url",
  pull: PULL,
  onReplay: false,
  opensAs: "dialog",
  ref,
  c: null,
  f: null,
  ...over,
});
const moment = (tMs: number, ref: string | null, over: object = {}): WindowEvent => ({
  type: "moment",
  tMs,
  ref,
  c: null,
  f: null,
  caption: null,
  ...over,
});
const run = (...events: WindowEvent[]): WindowState => events.reduce(reduceWindow, CLOSED);
const shows = (s: WindowState) => {
  const e = shownEntry(s);
  return e && `${e.view} ${e.ref ?? "-"} ${e.tMs ?? "-"} ${s.mode} ${s.index + 1}/${s.entries.length}`;
};
const back: WindowEvent = { type: "step", by: -1 };
const forward: WindowEvent = { type: "step", by: 1 };

describe("reduceWindow", () => {
  it("opens a record on Evidence in the form asked for, and a time on Replay in the movable form", () => {
    expect(shows(run(url("a")))).toBe("evidence a - dialog 1/1");
    expect(shows(run(url("a", { opensAs: "inspector" })))).toBe("evidence a - inspector 1/1");
    expect(shows(run(url(null), moment(5, "a"), url("a")))).toBe("replay a 5 inspector 1/1");
    expect(shows(run(url(null), moment(5, null), url(null)))).toBe("replay - 5 inspector 1/1");
  });

  it("keeps one list for both views: Back and Forward show each place in the view it was last seen in", () => {
    let s = run(url("a"), moment(7, "b"), url("b"), url("c"));
    expect(shows(s)).toBe("evidence c - inspector 3/3");
    s = reduceWindow(s, back);
    expect(shows(s)).toBe("replay b 7 inspector 2/3");
    s = reduceWindow(reduceWindow(s, { type: "view", view: "evidence" }), forward);
    expect(shows(reduceWindow(s, back))).toBe("evidence b 7 inspector 2/3");
    s = reduceWindow(reduceWindow(reduceWindow(s, back), back), url("d"));
    expect(shows(s)).toBe("evidence d - inspector 2/2");
  });

  it("a switch of view keeps the place and its moment, adds nothing to the list and never leaves Replay modal", () => {
    let s = run(url("a"));
    s = reduceWindow(s, { type: "view", view: "replay" });
    expect(shows(s)).toBe("replay a - inspector 1/1");
    expect(reduceWindow(s, { type: "mode", mode: "dialog" })).toBe(s);
    s = reduceWindow(reduceWindow(s, { type: "view", view: "evidence" }), { type: "mode", mode: "dialog" });
    expect(shows(s)).toBe("evidence a - dialog 1/1");
    // Back from a modal record to a moment last seen on Replay.
    s = run(url(null), moment(5, "a"), url("a"), url("b"), { type: "mode", mode: "dialog" }, back);
    expect(shows(s)).toBe("replay a 5 inspector 1/2");
  });

  it("a moment without a record has no Evidence view", () => {
    const s = run(url(null), moment(5, null));
    expect(reduceWindow(s, { type: "view", view: "evidence" })).toBe(s);
  });

  it("two moments of one record are two places; the same one twice is one", () => {
    expect(shows(run(url("a"), moment(5, "a"), moment(9, "a")))).toBe("replay a 9 inspector 3/3");
    expect(shows(run(url("a"), moment(5, "a"), moment(5, "a")))).toBe("replay a 5 inspector 2/2");
  });

  it("a chip for the record on screen shows its Evidence, and leaves a moment of it one step back", () => {
    const viewed = run(url("a"), { type: "view", view: "replay" }, { type: "chip", ref: "a" });
    expect(shows(viewed)).toBe("evidence a - inspector 1/1");
    const timed = run(url(null), moment(5, "a"), url("a"), { type: "chip", ref: "a" });
    expect(shows(timed)).toBe("evidence a - inspector 2/2");
    expect(shows(reduceWindow(timed, back))).toBe("replay a 5 inspector 1/2");
  });

  it("a mechanic's row moves the place on screen, with its cluster", () => {
    const s = run(url("m"), url("m", { c: 3 }));
    expect(s.entries).toMatchObject([{ ref: "m", c: 3, f: null }]);
  });

  it("no ref closes a record's window, and leaves a moment without one open", () => {
    expect(shows(run(url("a"), url(null)))).toBeNull();
    expect(shows(run(url("a"), moment(5, null), url(null)))).toBe("replay - 5 inspector 2/2");
    expect(shows(run(url(null), moment(5, null), { type: "close" }))).toBeNull();
  });

  it("a held ref stays closed until another ref, a chip for it or an explicit open", () => {
    const held = run(url(null), { type: "quiet", ref: "a" }, url("a"));
    expect(shows(held)).toBeNull();
    // Back to a page before the selection, then Forward.
    expect(shows(reduceWindow(reduceWindow(held, url(null)), url("a")))).toBeNull();
    expect(shows(reduceWindow(held, url("b")))).toBe("evidence b - dialog 1/1");
    expect(shows(reduceWindow(reduceWindow(held, { type: "chip", ref: "a" }), url("a")))).toBe("evidence a - dialog 1/1");
    expect(shows(reduceWindow(held, { type: "evidence", mode: "inspector", ref: "a", c: null, f: null }))).toBe(
      "evidence a - inspector 1/1",
    );
  });

  it("on Replay a time moves the page: a closed window stays closed, an open one follows as the inspector", () => {
    const on = (ref: string | null) => url(ref, { onReplay: true });
    const closed = run(on(null), moment(5, "a"), on("a"));
    expect(shows(closed)).toBeNull();
    expect(closed.held).toBe("a");
    expect(shows(run(on("a"), moment(5, "b"), on("b")))).toBe("evidence b 5 inspector 2/2");
    expect(shows(run(on("a"), moment(5, null), on("a")))).toBe("evidence a - inspector 1/1");
    const s = run(on("a"));
    expect(reduceWindow(s, { type: "view", view: "replay" })).toBe(s);
  });

  it("arriving on Replay hands a window on Replay to the page, its ref still selected, and keeps one on Evidence", () => {
    const arrive = (ref: string | null) => url(ref, { onReplay: true });
    const handed = run(url(null), moment(5, "a"), url("a"), arrive("a"));
    expect(shows(handed)).toBeNull();
    expect(handed.held).toBe("a");
    // Browser Back to the tab it was left on: still selected, still closed.
    expect(shows(reduceWindow(handed, url("a")))).toBeNull();
    const kept = run(url(null), moment(5, null), moment(6, "a"), url("a"), url("b"), arrive("b"));
    expect(shows(kept)).toBe("evidence b - inspector 2/2");
    expect(shows(reduceWindow(kept, back))).toBe("evidence a 6 inspector 1/2");
  });

  it("Open in timeline closes the window with its record held, there and after Back, until its marker is pressed", () => {
    const held = run(url("a"), url("b"), { type: "hold" }, url("b", { onReplay: true }));
    expect(shows(held)).toBeNull();
    expect(held.held).toBe("b");
    expect(shows(reduceWindow(held, url("b")))).toBeNull();
    const pressed = run(url("b"), { type: "hold" }, url("b", { onReplay: true }), { type: "chip", ref: "b" }, url("b", { onReplay: true }));
    expect(shows(pressed)).toBe("evidence b - dialog 1/1");
    const alone = run(url(null), moment(5, null), { type: "hold" }, url(null, { onReplay: true }));
    expect([shows(alone), alone.held]).toEqual([null, null]);
    expect(run(url(null), { type: "hold" })).toEqual(run(url(null)));
  });

  it("an address opened with a timeline visit holds its record; a record chosen later opens", () => {
    const visit = (ref: string | null) => url(ref, { onReplay: true, visiting: true });
    const s = run(visit("a"));
    expect([shows(s), s.held]).toEqual([null, "a"]);
    expect(shows(reduceWindow(s, visit("b")))).toBe("evidence b - dialog 1/1");
    expect(shows(run(url("a", { onReplay: true })))).toBe("evidence a - dialog 1/1");
  });

  it("another pull starts again, and so does leaving the page", () => {
    const other = url("z", { pull: "/r/A/p/2" });
    expect(shows(run(url("a"), moment(5, "b"), url("b"), other))).toBe("evidence z - dialog 1/1");
    expect(shows(run(url(null), moment(5, null), url(null, { pull: "/r/A/p/2" })))).toBeNull();
    expect(shows(run(url("a"), { type: "leave" }))).toBeNull();
  });

  it("returns the same state for an address it already shows", () => {
    for (const s of [run(url("a")), run(url(null), moment(5, null)), run(url(null), { type: "quiet", ref: "a" })]) {
      const ref = shownEntry(s)?.ref ?? null;
      expect(reduceWindow(s, url(ref))).toBe(s);
    }
  });
});
