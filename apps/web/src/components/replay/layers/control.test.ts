import { describe, expect, it } from "vitest";

import { control } from "./control";
import type { SceneData } from "./layer";
import { frameAt, radii, source, walker } from "./testing/utility-test-frame";

type Held = SceneData["control"][number];
type EnemyHeld = SceneData["enemy_control"][number];

const stands = (x: number) => Array.from({ length: 100 }, () => [x, 0] as const);
const units = [walker("1", "player", stands(10)), walker("9:1", "npc", stands(20))];
const held = (o: Partial<Held> = {}): Held => ({
  event_ref: "ev:1", t_ms: 1000, ability_id: 5, player_id: 1, by: 2, effect: "stun", start_ms: 1000, end_ms: 4000, cast: 0, ...o,
}); // prettier-ignore
const onEnemy = (o: Partial<EnemyHeld> = {}): EnemyHeld => ({
  unit: { actor_id: 9, instance: 1 }, ability_id: 7, by: 1, effect: "root", start_ms: 1000, end_ms: null, cast: 1, ...o,
}); // prettier-ignore
const draw = (rows: Partial<SceneData>, ms: number, reducedMotion = false) =>
  frameAt(control, source(rows, units), ms, { reducedMotion });

describe("crowd control", () => {
  it("rings a held player and says what holds them, with no timer", () => {
    const d = draw({ control: [held()] }, 2000);
    expect(radii(d.calls)).toEqual([17]);
    expect(d.labels).toMatchObject([{ what: "Stunned: S5", x: 10, y: 0, tone: "cc" }]);
    expect(d.labels[0]!.detail).toBeUndefined();
    expect(d.calls).toContain("setLineDash(5,4)");
  });
  it("holds for exactly as long as the aura", () => {
    const at = (ms: number) => draw({ control: [held()] }, ms).labels.length;
    expect([999, 1000, 3999, 4000].map(at)).toEqual([0, 1, 1, 0]);
  });
  it("rings a held add, on until the pull's end without a removal, and names a spell of no known effect", () => {
    expect(draw({ enemy_control: [onEnemy()] }, 19_000).texts).toEqual(["Rooted: S7"]);
    expect(draw({ enemy_control: [onEnemy({ effect: null })] }, 2000).texts).toEqual(["S7"]);
  });
  it("draws one ring for a unit, naming the hardest hold", () => {
    const d = draw({ control: [held({ effect: "slow", ability_id: 8 }), held()] }, 2000);
    expect(d.texts).toEqual(["Stunned: S5"]);
  });
  it("turns its blocks, but not when motion is off", () => {
    const turns = (ms: number, still: boolean) => draw({ control: [held()] }, ms, still).calls.filter((c) => c.startsWith("rotate("));
    expect(turns(2000, false)[0]).not.toBe(turns(3000, false)[0]);
    expect(turns(2000, true)).toEqual(turns(3000, true));
  });
  it("has nothing for a pull with no crowd control", () => {
    expect(draw({}, 2000).prepared).toBeNull();
  });
});
