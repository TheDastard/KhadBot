import { describe, expect, it } from "vitest";

import { makeView } from "../floor-geometry";

import { drops, prepareDrops } from "./drops";
import { arcs, render, source } from "./testing/extras.testing";
import { layerNotes } from "./index";
import type { SceneData } from "./layer";

const drop = (o: Partial<SceneData["drops"][number]> = {}) =>
  ({ event_ref: "d1", t_ms: 1000, player_id: 1, ability_id: 7, mechanic_id: "m", by: "expiry", at: { x: 20, y: 80, uimap_id: 1 }, ...o }) as SceneData["drops"][number];
const mechanics = { debuffs: { 7: { then: { effect: "drop", label: "Drops cyst", mark: "Cyst" } } } } as unknown as SceneData["mechanics"];
const src = source({ drops: [drop()], mechanics });

describe("dropped debuffs", () => {
  it("marks the spot from the moment of the drop, with what was left and by whom", () => {
    expect(render(drops, src, 999).calls).toEqual([]);
    const { calls, texts, view } = render(drops, src, 1000);
    const [x, y] = view.toScreen(20, 80);
    expect(arcs(calls).map((a) => a.slice(0, 2))).toEqual([[x, y]]);
    expect(texts).toEqual(["Cyst: U1"]);
    expect(render(drops, src, 21_000).calls).toEqual([]);
  });
  it("says where, never how big: the mark is one size at any scale", () => {
    const wide = makeView({ minX: 0, maxX: 400, minY: 0, maxY: 400 }, 400, 400);
    const radius = (view?: typeof wide) => arcs(render(drops, src, 1000, view ? { view } : {}).calls).map((a) => a[2]);
    expect(radius(wide)).toEqual(radius());
  });
  it("dims the drop of a player the lens dims", () => {
    expect(render(drops, src, 1000).calls).toContain("globalAlpha=1");
    expect(render(drops, src, 1000, { keeps: new Set(["2"]) }).calls).toContain("globalAlpha=0.2");
  });
  it("draws nothing for a drop whose place isn't known", () => {
    expect(prepareDrops(source({ drops: [drop({ at: null })], mechanics }))).toBeNull();
  });
  it("greys its switch out with why when the pull has none", () => {
    expect(layerNotes(source().scene, [drops])).toEqual({ drops: "None in this pull" });
  });
});
