import { describe, expect, it } from "vitest";

import { dispels, FLASH_MS } from "./dispels";
import { debuff, dispel, made, on } from "./testing/marked-test-scene";
import { frameAt, radii } from "./testing/utility-test-frame";

const fear = debuff({ mechanic_id: "fear", dispellable: true, then: { effect: "scream", when: ["expiry", "dispel"], label: "Screams", mark: null } });
const debuffs = { "5": fear };
const draw = (from: ReturnType<typeof made>, ms: number, reducedMotion = false) => frameAt(dispels, from, ms, { reducedMotion });
const said = (from: ReturnType<typeof made>, ms: number) => draw(from, ms).texts;

describe("a debuff to dispel", () => {
  const taken = made({ debuffs, held: { 1: [on(5, 1000, 5700, "dispelled")] }, dispels: [dispel(5700, [[1, 5, 4700]])] });
  const ran = made({ debuffs, held: { 1: [on(5, 1000, 7000, "not_dispelled")] } });

  it("counts down like a marked one, never to when it was dispelled", () => {
    const [label] = draw(taken, 3300).labels;
    expect(label).toMatchObject({ what: "Screams", detail: { leftMs: 3700 }, tone: "bad", priority: 3 });
    expect(draw(taken, 3300).calls).toEqual(draw(ran, 3300).calls);
  });

  it("needs a dispel, when nothing says what it leads to", () => {
    const bare = made({ debuffs: { "5": { ...fear, then: null } }, held: { 1: [on(5, 1000, 7000)] } });
    expect(said(bare, 2000)).toEqual(["Needs dispel"]);
  });

  it("counts up without a length", () => {
    const open = made({ debuffs: { "5": { ...fear, lasts_ms: null, no_fixed_length: true } }, held: { 1: [on(5, 1000, 30_000)] } });
    expect(said(open, 4000)).toEqual(["Screams on dispel: Up 3.0 s"]);
  });

  it("is told as dispelled, by what and after how long, with a line from the dispeller", () => {
    const d = draw(taken, 5900);
    expect(d.labels).toMatchObject([{ what: "Dispelled: S77, 4.7 s", x: 100, tone: "ok" }]);
    expect(d.calls).toContain("moveTo(900,0)");
    expect(d.calls).toContain("lineTo(100,0)");
    expect(said(taken, 5700 + FLASH_MS)).toEqual([]);
  });

  it("says Not dispelled once it has gone, when the API says so", () => {
    expect(said(ran, 6999)).toEqual(["Screams"]);
    expect(said(ran, 7000)).toEqual(["Not dispelled"]);
    expect(said(ran, 8500)).toEqual([]);
  });

  it("says Ended early when something else removed it", () => {
    expect(said(made({ debuffs, held: { 1: [on(5, 1000, 3000, "early")] } }), 3100)).toEqual(["Ended early"]);
  });

  it("says neither of one its carrier's death ended, or that nothing explains", () => {
    for (const outcome of ["carrier_died", "unknown"] as const) {
      expect(said(made({ debuffs, held: { 1: [on(5, 1000, 7000, outcome)] } }), 7100)).toEqual([]);
    }
  });

  it("is told as dispelled without a time when the log doesn't show it going on", () => {
    expect(said(made({ debuffs, held: {}, dispels: [dispel(5700, [[1, 5]])] }), 5900)).toEqual(["Dispelled: S77"]);
  });

  it("keeps a crowd to rings", () => {
    const wave = made({ debuffs, held: Object.fromEntries([1, 2, 3, 4, 5, 6].map((i) => [i, [on(5, 1000, 7000, "not_dispelled")]])) });
    expect(draw(wave, 2000).labels).toEqual([]);
    expect(radii(draw(wave, 2000).calls)).toHaveLength(6);
    expect(said(wave, 7100)).toEqual([]);
  });
});

describe("a cleanse", () => {
  it("that is routine only flashes: no words and no line", () => {
    const d = draw(made({ debuffs, held: {}, dispels: [dispel(1000, [[2, 999]])] }), 1100);
    expect(d.labels).toEqual([]);
    expect(radii(d.calls)).toHaveLength(1);
    expect(d.count("moveTo")).toBe(0);
  });

  it("is a still ring when motion is off", () => {
    const from = made({ debuffs, held: {}, dispels: [dispel(1000, [[2, 999]])] });
    expect(radii(draw(from, 1100, true).calls)).toEqual(radii(draw(from, 2500, true).calls));
  });

  it("of three or more at once is one pulse from the dispeller, with the count", () => {
    const mass = made({ debuffs, held: {}, dispels: [dispel(1000, [[1, 999], [2, 999], [3, 5]])] });
    const d = draw(mass, 1100);
    expect(d.labels).toMatchObject([{ what: "Dispel: S77, 3 removed", x: 900 }]);
    expect(radii(d.calls)).toHaveLength(5); // two waves and three players
    expect(d.count("moveTo")).toBe(0);
  });

  it("by an unknown player draws no line", () => {
    const from = made({ debuffs, held: { 1: [on(5, 100, 1000, "dispelled")] }, dispels: [dispel(1000, [[1, 5, 900]], null)] });
    expect(draw(from, 1100).count("moveTo")).toBe(0);
    expect(said(from, 1100)).toEqual(["Dispelled: S77, 0.9 s"]);
  });

  it("has nothing for a pull with no dispels and nothing to dispel", () => {
    expect(draw(made({ debuffs: {}, held: {} }), 1000).prepared).toBeNull();
  });
});
