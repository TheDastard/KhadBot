import { describe, expect, it } from "vitest";

import { LABEL_PRIORITY, LabelPlacer, mergeLabels, overlaps, type Box, type LabelRequest, type PlaceOptions } from "./labels";

const W = 800;
const H = 500;
const options = (o: Partial<PlaceOptions> = {}): PlaceOptions => ({
  ms: 0, now: 0, width: W, height: H, measure: (t) => t.length * 6, solids: [], never: [], reducedMotion: false, ...o,
}); // prettier-ignore
const ask = (key: string, x: number, y: number, o: Partial<LabelRequest> = {}): LabelRequest => ({
  key, what: `Label ${key}`, x, y, gap: 12, tone: "ink", priority: LABEL_PRIORITY.now, ...o,
}); // prettier-ignore
const box = (x: number, y: number, r: number): Box => ({ x: x - r, y: y - r, w: 2 * r, h: 2 * r });
const middle = (b: Box) => [b.x + b.w / 2, b.y + b.h / 2];

/** The same crowd every run. */
function random(seed: number) {
  return () => (seed = (seed * 16807) % 2147483647) / 2147483647;
}

describe("merging", () => {
  const texts = (requests: LabelRequest[]) => new LabelPlacer().place(requests, options()).labels.map((l) => l.text);

  it("makes one label of the same words close together", () => {
    const launch = (key: string, x: number) => ask(key, x, 200, { what: "Launch" });
    expect(texts([launch("a", 100), launch("b", 120), launch("c", 140), launch("d", 110)])).toEqual(["4× Launch"]);
    expect(texts([launch("a", 100), launch("b", 300)])).toEqual(["Launch", "Launch"]);
  });
  it("keeps apart what says something else", () => {
    expect(texts([ask("a", 100, 200, { what: "Kicked" }), ask("b", 110, 200, { what: "Gripped" })])).toHaveLength(2);
    expect(texts([ask("a", 100, 200, { what: "Grip", detail: "A" }), ask("b", 110, 200, { what: "Grip", detail: "B" })])).toHaveLength(2);
  });
  it("shows the lowest of equal countdowns, and not one for different ones", () => {
    const drop = (key: string, leftMs: number) => ask(key, 100, 200, { what: "Drop", detail: { leftMs } });
    expect(texts([drop("a", 3680), drop("b", 3500)])).toEqual(["2× Drop: 3.5 s"]);
    expect(texts([drop("a", 3680), drop("b", 2000)])).toHaveLength(2);
  });
  it("parts them later than it joined them", () => {
    const pair = (gap: number) => [ask("a", 100, 200, { what: "Launch" }), ask("b", 100 + gap, 200, { what: "Launch" })];
    expect(mergeLabels(pair(55), new Map())).toHaveLength(2);
    expect(mergeLabels(pair(55), new Map([["b", "a"]]))).toHaveLength(1);
    expect(mergeLabels(pair(61), new Map([["b", "a"]]))).toHaveLength(2);
  });
});

describe("places", () => {
  it("puts a label over its point, and beside or below when that is taken", () => {
    const [home] = new LabelPlacer().place([ask("a", 400, 200)], options()).labels;
    expect(middle(home!.box)).toEqual([400, 180.5]);
    const [moved] = new LabelPlacer().place([ask("a", 400, 200)], options({ solids: [home!.box] })).labels;
    expect(middle(moved!.box)).toEqual([400, 219.5]);
  });
  it("keeps one whole at every edge, and shortens one wider than the floor", () => {
    for (const [x, y] of [[0, 0], [W, 0], [0, H], [W, H], [W / 2, 0]] as const) {
      const [l] = new LabelPlacer().place([ask("a", x, y, { what: "A rather long label" })], options()).labels;
      expect(l!.box.x).toBeGreaterThanOrEqual(0);
      expect(l!.box.y).toBeGreaterThanOrEqual(0);
      expect(l!.box.x + l!.box.w).toBeLessThanOrEqual(W);
      expect(l!.box.y + l!.box.h).toBeLessThanOrEqual(H);
    }
    const [narrow] = new LabelPlacer().place([ask("a", 30, 100, { what: "A rather long label" })], options({ width: 60 })).labels;
    expect(narrow!.text).toMatch(/…$/);
    expect(narrow!.box.w).toBeLessThanOrEqual(56);
  });
  it("drops the notice and keeps the warning when there is room for one", () => {
    // Everything is taken but one label's room above the point.
    const solids = [{ x: 0, y: 0, w: W, h: 172 }, { x: 0, y: 189, w: W, h: H }];
    const requests = [ask("a", 400, 200, { priority: LABEL_PRIORITY.note }), ask("b", 400, 200, { priority: LABEL_PRIORITY.act })];
    const { labels, dropped } = new LabelPlacer().place(requests, options({ solids, width: 60 }));
    expect(labels.map((l) => l.key)).toEqual(["b"]);
    expect(dropped).toBe(1);
  });
  it("draws a warning even with nowhere free, but never over the followed player", () => {
    const never = [box(400, 200, 15)];
    const everything = [{ x: 0, y: 0, w: W, h: H }];
    const { labels } = new LabelPlacer().place([ask("a", 400, 200, { priority: LABEL_PRIORITY.act }), ask("b", 400, 200)], options({ solids: everything, never }));
    expect(labels.map((l) => l.key)).toEqual(["a"]);
    expect(overlaps(labels[0]!.box, never[0]!)).toBe(false);
  });
});

describe("while playing", () => {
  const at = (placer: LabelPlacer, now: number, o: Partial<PlaceOptions> = {}) =>
    placer.place([ask("a", 400, 200)], options({ ms: now, now, ...o })).labels[0]!.box;
  const inTheWay = [{ x: 380, y: 170, w: 40, h: 20 }];

  it("stays where it went until home has been free a while, then slides back", () => {
    const placer = new LabelPlacer();
    const home = at(placer, 0);
    const away = at(placer, 400, { solids: inTheWay });
    expect(away.y).not.toBe(home.y);
    const settled = at(placer, 700, { solids: inTheWay });
    expect(at(placer, 716)).toEqual(settled);
    expect(at(placer, 1100)).toEqual(settled);
    at(placer, 1120); // home has been free for 400 ms: it leaves
    const between = at(placer, 1180).y;
    expect(between).toBeLessThan(settled.y);
    expect(between).toBeGreaterThan(home.y);
    expect(at(placer, 1300)).toEqual(home);
  });
  it("doesn't slide under reduced motion", () => {
    const placer = new LabelPlacer();
    at(placer, 0);
    const away = at(placer, 16, { solids: inTheWay, reducedMotion: true });
    expect(at(placer, 500, { solids: inTheWay, reducedMotion: true })).toEqual(away);
  });
  it("places everything afresh after a seek, so a moment looks the same however it was reached", () => {
    const fresh = at(new LabelPlacer(), 5000);
    const placer = new LabelPlacer();
    at(placer, 0, { solids: inTheWay });
    expect(at(placer, 5000)).toEqual(fresh);
    at(placer, 5016, { solids: inTheWay });
    expect(at(placer, 4000)).toEqual(fresh);
  });
});

describe("a crowd of 25 players", () => {
  /** Ten seconds of a raid stacked in the middle, with the followed player in it and most layers saying something. */
  function play(seed: number, check: (labels: ReturnType<LabelPlacer["place"]>["labels"], o: PlaceOptions, warnings: number) => void) {
    const next = random(seed);
    const people = Array.from({ length: 25 }, () => ({ x: 250 + next() * 300, y: next() * H, p: next() * 6 }));
    const placer = new LabelPlacer();
    for (let i = 0; i < 600; i++) {
      const now = i * 16.7;
      const spots = people.map((q) => ({ x: q.x + 60 * Math.sin(now / 900 + q.p), y: Math.min(H, Math.max(0, q.y + 40 * Math.cos(now / 700 + q.p))) }));
      const requests = spots.flatMap((s, k) => [
        ask(`w${k}`, s.x, s.y, { what: "Explodes", detail: { leftMs: 9000 - now + k * 400 }, priority: k % 6 ? LABEL_PRIORITY.note : LABEL_PRIORITY.act }),
        ...(k % 2 ? [ask(`n${k}`, s.x, s.y, { what: "Gripped", detail: `Spell ${k}`, side: "below" })] : []),
      ]);
      const o = options({ ms: now, now, solids: spots.slice(1).map((s) => box(s.x + 12, s.y - 11, 8)), never: [box(spots[0]!.x, spots[0]!.y, 15)] });
      check(placer.place(requests, o).labels, o, mergeLabels(requests.filter((r) => r.priority === LABEL_PRIORITY.act), new Map()).length);
    }
  }

  it.each([1, 2, 3, 4, 5])("cuts no label off, covers no other and not the followed player, and keeps every warning (%i)", (seed) => {
    const broken = { cut: 0, followed: 0, each: 0, warnings: 0 };
    play(seed, (labels, o, warnings) => {
      labels.forEach(({ box: b }, i) => {
        if (b.x < 0 || b.y < 0 || b.x + b.w > W || b.y + b.h > H) broken.cut += 1;
        if (overlaps(b, o.never[0]!)) broken.followed += 1;
        if (labels.some((l, k) => k < i && overlaps(l.box, b))) broken.each += 1;
      });
      if (labels.filter((l) => /^w(0|6|12|18|24)$/.test(l.key)).length < warnings) broken.warnings += 1;
    });
    expect(broken).toEqual({ cut: 0, followed: 0, each: 0, warnings: 0 });
  });
});
