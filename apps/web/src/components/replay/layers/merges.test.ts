import { describe, expect, it } from "vitest";

import type { SceneData } from "./layer";
import { badgeOf, merges } from "./merges";
import { drawAt, makeSource } from "./testing/test-frame";

type Wave = SceneData["merges"][number];
type Hold = Wave["holds"][number];
type Meeting = Wave["merges"][number];

const hold = (player_id: number, o: Partial<Hold> = {}): Hold => ({
  event_ref: `ev:${player_id}`, player_id, start_ms: 1000, end_ms: 20000, ended: "pull_ended", count: 2, known: "tick", totals: [], ...o,
}); // prettier-ignore
const meeting = (o: Partial<Meeting>): Meeting => ({
  event_ref: "ev:meet", t_ms: 5000, right: true, total: 4, players: [1, 2], counts: [1, 3], ...o,
}); // prettier-ignore
const wave = (holds: Hold[], met: Meeting[] = []): Wave => ({
  mechanic_id: "toxins", name: "Toxins", ability_id: 9, total: 4, start_ms: 1000, limit_ms: 30000, holds, merges: met,
});

const prepare = (ids: number[], w: Wave) => merges.prepare(makeSource(ids, { merges: [w] }));
const near = { 1: { x: 100, y: 100 }, 2: { x: 110, y: 100 } };
const apart = { 1: { x: 100, y: 100 }, 2: { x: 300, y: 300 } };
/** The dash in force where the badge of `text` was ringed: the one set before its stroke. */
function dashOf(calls: string[], text: string) {
  const at = calls.findIndex((c) => c.startsWith(`fillText(${text},`));
  return calls.slice(0, at).reverse().filter((c) => c.startsWith("setLineDash"))[1];
}

describe("a merge badge", () => {
  it("is a worked-out count, then the total the log gave from that moment on", () => {
    const h = hold(1, { count: 2, totals: [{ t_ms: 6000, total: 5 }] });
    expect(badgeOf(h, 5999)).toEqual({ number: 2, logged: false, sure: false });
    expect(badgeOf(h, 6000)).toEqual({ number: 5, logged: true, sure: true });
  });
  it("is solid for the one count a debuff can start with, and unknown without one", () => {
    expect(badgeOf(hold(1, { count: 1, known: "only" }), 2000)).toMatchObject({ logged: false, sure: true });
    expect(badgeOf(hold(1, { count: null, known: null }), 2000)).toMatchObject({ number: null, sure: false });
  });
});

describe("merges", () => {
  it("draws nothing for a pull without one", () => {
    expect(merges.prepare(makeSource([1], {}))).toBeNull();
  });

  it("puts a number on whoever holds it, dashed when worked out, filled when logged", () => {
    const data = prepare([1, 2, 3], wave([hold(1), hold(2, { totals: [{ t_ms: 3000, total: 5 }] }), hold(3, { count: null, known: null })]));
    const d = drawAt(data, 4000, { ...apart, 3: { x: 500, y: 100 } });
    expect(d.texts.slice(0, 3).sort()).toEqual(["2", "5", "?"]);
    expect(dashOf(d.calls, "2")).toBe("setLineDash(3.5,2.5)");
    expect(dashOf(d.calls, "5")).toBe("setLineDash()");
    // Before the total was logged, the second still has a worked-out 2.
    expect(drawAt(data, 2000, apart).texts.filter((t) => t === "2")).toHaveLength(2);
  });

  it("has a badge only while the debuff is held", () => {
    const data = prepare([1], wave([hold(1, { end_ms: 4000 })]));
    expect(drawAt(data, 999, near).texts).toEqual([]);
    expect(drawAt(data, 1000, near).texts).toContain("2");
    expect(drawAt(data, 4000, near).texts).not.toContain("2");
  });

  it("keeps every badge clear of the others among 20 players stacked on the floor", () => {
    const ids = Array.from({ length: 20 }, (_, i) => i + 1);
    const at = Object.fromEntries(ids.map((id) => [id, { x: 300 + ((id - 1) % 5) * 12, y: 300 + Math.floor((id - 1) / 5) * 12 }]));
    const d = drawAt(prepare(ids, wave(ids.map((id) => hold(id)))), 2000, at);
    expect(d.solids).toHaveLength(20);
    const overlapping = d.solids.filter((a, i) =>
      d.solids.some((b, j) => j > i && Math.hypot(a.x + a.w / 2 - b.x - b.w / 2, a.y + a.h / 2 - b.y - b.h / 2) < (a.w + b.w) / 2 - 1),
    );
    expect(overlapping).toEqual([]);
  });

  it("flashes a right merge and words it by what each had", () => {
    const data = prepare([1, 2], wave([hold(1, { end_ms: 5000, ended: "merged" }), hold(2, { end_ms: 5000, ended: "merged" })], [meeting({})]));
    expect(drawAt(data, 4999, near).said).toEqual([]);
    const d = drawAt(data, 5100, near);
    expect(d.said).toEqual(["Merged: 1 + 3"]);
    expect(d.labels[0]).toMatchObject({ tone: "ok" });
    expect(d.calls.some((c) => c.startsWith("lineTo(110,100)"))).toBe(true);
    expect(drawAt(data, 7000, near).said).toEqual([]);
  });

  it("says only the total of a right merge with a count not known", () => {
    const data = prepare([1, 2], wave([hold(1)], [meeting({ counts: [null, 3] })]));
    expect(drawAt(data, 5100, near).said).toEqual(["Merged to 4"]);
  });

  it("says what a wrong one made, on both of them", () => {
    const made = [{ t_ms: 5000, total: 5 }];
    const data = prepare([1, 2], wave([hold(1, { totals: made }), hold(2, { totals: made })], [meeting({ right: false, total: 5, counts: [2, 3] })]));
    const d = drawAt(data, 5100, apart);
    expect(d.said).toEqual(["Merged to 5", "Merged to 5"]);
    expect(d.labels.map((l) => l.tone)).toEqual(["bad", "bad"]);
    expect(d.texts.filter((t) => t === "5")).toHaveLength(2);
    expect(drawAt(data, 5100, near).said).toEqual(["Merged to 5"]); // side by side, one label covers both
  });

  it("draws no line between more than two, which nothing pairs", () => {
    const data = prepare([1, 2, 3], wave([hold(1)], [meeting({ players: [1, 2, 3], counts: [1, 3, 2] })]));
    const d = drawAt(data, 5100, { ...near, 3: { x: 105, y: 110 } });
    expect(d.calls.some((c) => c.startsWith("lineTo"))).toBe(false);
    expect(d.said).toEqual(["Merged to 4"]);
  });

  it("counts in the box only what had happened", () => {
    const data = prepare(
      [1, 2, 3],
      wave([hold(1, { end_ms: 5000 }), hold(2, { end_ms: 5000 }), hold(3)], [meeting({}), meeting({ event_ref: "ev:later", t_ms: 9000, right: false, total: 5 })]),
    );
    expect(drawAt(data, 2000).texts).toEqual(["Toxins: 29.0 s left", "0 merged to 4", "0 wrong", "3 still held"]);
    expect(drawAt(data, 6000).texts).toEqual(["Toxins: 25.0 s left", "1 merged to 4", "0 wrong", "1 still held"]);
    expect(drawAt(data, 9500).texts).toContain("1 wrong");
    expect(drawAt(data, 23001).texts).toEqual([]); // gone once the last debuff is
  });

  it("keeps the rings still with reduced motion", () => {
    const data = prepare([1, 2], wave([hold(1)], [meeting({})]));
    const radii = (ms: number) =>
      drawAt(data, ms, near, { reducedMotion: true }).calls.filter((c) => c.startsWith("arc(100,100,18,"));
    expect(radii(5100)).toHaveLength(1);
    expect(radii(5600)).toHaveLength(1);
  });
});
