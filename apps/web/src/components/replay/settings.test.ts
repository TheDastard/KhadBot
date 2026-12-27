import { describe, expect, it } from "vitest";

import { SCENE_LAYERS } from "./layers/index";
import { DEFAULT_LAYERS, layerGroups, parseLayers, type LayerId } from "./settings";

const ids = (built: (id: LayerId) => boolean) => layerGroups(built).map((g) => [g.label, g.layers.map((l) => l.id)]);

describe("layer switches", () => {
  it("loads a choice saved before the scene's layers existed, with their defaults", () => {
    const saved = '{"layers":{"trails":false,"names":true,"npcs":true,"hits":true,"casts":false,"judged":true,"findings":true}}';
    expect(parseLayers(saved)).toEqual({ ...DEFAULT_LAYERS, trails: false, names: true, casts: false });
    expect(parseLayers(saved)).toMatchObject({ frontals: true, lethal: true, feed: true, soaks: true, drops: false, shields: false });
  });
  it("lists a scene layer only once it draws something", () => {
    expect(ids(() => false)).toEqual([
      ["Recorded", ["trails", "names", "npcs", "hits", "casts"]],
      ["Judged", ["judged", "findings"]],
    ]);
    expect(ids((id) => id === "grips")).toContainEqual(["Utility", ["grips"]]);
  });
  it("has one switch, and one default, for every layer", () => {
    const all = layerGroups(() => true).flatMap((g) => g.layers.map((l) => l.id));
    expect([...all].sort()).toEqual(Object.keys(DEFAULT_LAYERS).sort());
    expect(new Set(SCENE_LAYERS.map((l) => l.id)).size).toBe(SCENE_LAYERS.length);
    for (const l of SCENE_LAYERS) expect(all).toContain(l.id);
  });
});
