import { describe, expect, it } from "vitest";

import { arcs, npcRef, render, source, unit, UNITS } from "./testing/extras.testing";
import { layerNotes } from "./index";
import type { SceneData } from "./layer";
import { prepareTanks, stackWords, tanks } from "./tanks";

const hold = (player_id: number, start_ms: number, end_ms: number, boss = 9, swapped_from: number | null = null) =>
  ({ event_ref: `h${boss}:${start_ms}`, boss: npcRef(boss), player_id, start_ms, end_ms, swapped_from }) as SceneData["holds"][number];
const mechanics = { debuffs: { 7: { tank_stacks: { label: "Fangs", limit: 1 } } } } as unknown as SceneData["mechanics"];
const debuffs = [
  { actor_id: 2, intervals: [{ ability_id: 7, mechanic_id: "m", start_ms: 1000, end_ms: 9000, stacks: [{ t_ms: 1000, n: 1 }, { t_ms: 3000, n: 2 }], reapplied_ms: 3000, outcome: "unknown" as const }] },
];

describe("tanks", () => {
  it("announces the swaps the holds name, and no other change of holder", () => {
    const data = prepareTanks(source({ holds: [hold(1, 0, 5000), hold(2, 5000, 9000, 9, 1), hold(1, 40_000, 50_000)] }))!;
    expect(data.swaps.map((s) => `${s.t} ${s.from} to ${s.to}`)).toEqual(["5000 U1 to U2"]);
  });
  it("marks whoever the boss is on, and words a swap without blame", () => {
    const src = source({ holds: [hold(1, 0, 5000), hold(2, 5000, 9000, 9, 1)] });
    const holder = (ms: number) => arcs(render(tanks, src, ms).calls)[0]!.slice(0, 2);
    const { view } = render(tanks, src, 100);
    expect(holder(100)).toEqual(view.toScreen(40, 40));
    expect(holder(8000)).toEqual(view.toScreen(60, 40));
    expect(render(tanks, src, 4999).texts).toEqual([]);
    expect(render(tanks, src, 5000).texts).toEqual(["Swap: U1 to U2"]);
    expect(render(tanks, src, 5000).labels[0]!.tone).toBe("ink");
    expect(render(tanks, src, 7500).texts).toEqual([]);
  });
  it("counts the file's tank stacks, and says when they are past the limit", () => {
    const src = source({ mechanics }, { debuffs });
    expect(render(tanks, src, 999).texts).toEqual([]);
    expect(render(tanks, src, 2000).labels.map((l) => [l.text, l.tone])).toEqual([["Fangs: 1 stack", "warn"]]);
    expect(render(tanks, src, 3000).labels.map((l) => [l.text, l.tone])).toEqual([["Fangs: 2 stacks, too many", "bad"]]);
    expect(stackWords("Fangs", 30, null)).toEqual({ detail: "30 stacks", over: false });
  });
  it("leaves a dead holder unmarked", () => {
    const units = [unit("1", 40, 40, { diedMs: 2000 }), ...UNITS.slice(1)];
    expect(arcs(render(tanks, source({ holds: [hold(1, 0, 5000)] }, { units }), 3000).calls)).toEqual([]);
  });
  it("draws a line from each boss to its tank only when there is more than one to tell apart", () => {
    const units = [...UNITS, unit("8", 80, 80, { npc: true })];
    const lines = (holds: SceneData["holds"]) =>
      render(tanks, source({ holds }, { units }), 100).calls.filter((c) => c.startsWith("moveTo(") && c !== "moveTo()").length;
    expect(lines([hold(1, 0, 5000), hold(2, 0, 5000, 8)]) - lines([hold(1, 0, 5000)])).toBeGreaterThan(1);
  });
  it("greys its switch out with why when the pull has none", () => {
    expect(layerNotes(source().scene, [tanks])).toEqual({ tanks: "None in this pull" });
    expect(prepareTanks(source())).toBeNull();
  });
});
