import { describe, expect, it } from "vitest";

import { arcs, render, source, words } from "./testing/extras.testing";
import { layerNotes } from "./index";
import type { SceneData } from "./layer";
import { countsAt, lethal, prepareLethal } from "./lethal";

type Row = SceneData["lethal"][number];
const row = (stacks: number, o: Partial<Row> = {}) =>
  ({ event_ref: `l${stacks}${o.player_id ?? 1}`, player_id: 1, ability_id: 7, stacks, limit: 10, outcome: "kills", verified: true, start_ms: 1000, end_ms: 5000, ...o }) as Row;
const burst = (player_id: number, t_ms = 6000) =>
  ({ event_ref: `b${player_id}`, player_id, t_ms, stacks: 10 }) as SceneData["stack_bursts"][number];
const draw = (rows: Row[], ms = 2000) => render(lethal, source({ lethal: rows }), ms);

describe("stack limits", () => {
  it("shows the count from its row, and what the next stack does one short of the limit", () => {
    expect(draw([row(9)], 999).calls).toEqual([]);
    expect(words(draw([row(8)]).calls)).toEqual(["8"]);
    expect(draw([row(8)]).texts).toEqual([]);
    expect(draw([row(9)]).texts).toEqual(["Next stack kills"]);
  });
  it("never calls a burst lethal", () => {
    const drawn = draw([row(9, { outcome: "bursts" })]);
    expect(drawn.texts).toEqual(["Next stack bursts"]);
    expect(drawn.labels[0]!.tone).toBe("warn");
    expect(drawn.calls).not.toContain("strokeStyle=bad");
  });
  it("foretells nothing at the limit or past it", () => {
    expect(draw([row(10)]).texts).toEqual([]);
    expect(words(draw([row(10)]).calls)).toEqual(["10"]);
  });
  it("grows the number, and dashes the ring of a limit nobody has checked", () => {
    const radius = (n: number) => arcs(draw([row(n)]).calls).at(-1)![2]!;
    expect(radius(9)).toBeGreaterThan(radius(8));
    expect(draw([row(9)]).calls.join()).not.toContain("setLineDash(6,5)");
    expect(draw([row(9, { verified: false })]).calls.join()).toContain("setLineDash(6,5)");
  });
  it("shows the debuff closest to its limit when a player has two", () => {
    const data = prepareLethal(source({ lethal: [row(9), row(5, { limit: 7, event_ref: "x" })] }))!;
    expect(countsAt(data, 2000).map((c) => c.stacks)).toEqual([9]);
  });
  it("pulses each player who burst, and nobody else", () => {
    const src = source({ stack_bursts: [burst(1), burst(2)] });
    expect(render(lethal, src, 5999).calls).toEqual([]);
    const { calls, texts, view } = render(lethal, src, 6000);
    const centres = new Set(arcs(calls).map((a) => `${a[0]},${a[1]}`));
    expect(centres).toEqual(new Set([view.toScreen(40, 40).join(), view.toScreen(60, 40).join()]));
    expect(texts).toEqual(["Burst: 10 stacks", "Burst: 10 stacks"]);
    expect(render(lethal, src, 7500).calls).toEqual([]);
  });
  it("holds the pulse still when motion is reduced", () => {
    const src = source({ stack_bursts: [burst(1)] });
    const radii = (ms: number) => arcs(render(lethal, src, ms, { reducedMotion: true }).calls).map((a) => a[2]);
    expect(radii(6000)).toEqual([22]);
    expect(radii(7000)).toEqual([22]);
  });
  it("greys its switch out with why when the pull has neither rows", () => {
    expect(layerNotes(source().scene, [lethal])).toEqual({ lethal: "None in this pull" });
    expect(layerNotes(source({ stack_bursts: [burst(1)] }).scene, [lethal])).toEqual({});
    expect(prepareLethal(source())).toBeNull();
  });
});
