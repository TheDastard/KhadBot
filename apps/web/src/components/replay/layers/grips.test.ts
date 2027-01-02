import { describe, expect, it } from "vitest";

import { grips } from "./grips";
import type { SceneData } from "./layer";
import { frameAt, radii, source, walker } from "./testing/utility-test-frame";

type Grip = SceneData["grips"][number];

// The gripped player flies from (100, 0) to (200, 0) and walks on; the priest and an add stand.
const player = walker("2", "player", [[100, 0], [100, 0], [100, 0], [100, 0], [100, 0], [100, 0], [150, 0], [200, 0], [230, 0]]);
const priest = walker("1", "player", Array.from({ length: 30 }, () => [200, 40] as const));
const add = walker("9:1", "npc", Array.from({ length: 30 }, () => [300, 300] as const));
const spot = (x: number, y = 0) => ({ x, y, uimap_id: 1 });
const grip = (o: Partial<Grip> = {}): Grip => ({
  event_ref: "ev:1", t_ms: 1000, ability_id: 5, by: 1, target: { actor_id: 2, instance: null }, from_spot: spot(100),
  to_spot: spot(200), distance_yd: 100, landed_ms: 1400, ...o,
}); // prettier-ignore
const draw = (row: Grip, ms: number, reducedMotion = false) =>
  frameAt(grips, source({ grips: [row] }, [player, priest, add]), ms, { reducedMotion });
const arrowTips = (calls: readonly string[]) => calls.filter((c) => c.startsWith("moveTo(")).map((c) => c.slice(7, -1));

describe("a gripped player", () => {
  it("gets an arrow that follows their marker until they land, then the yards", () => {
    const flying = draw(grip(), 1250);
    expect(draw(grip(), 1399).texts).toEqual(["Gripped: S5, P1"]); // nothing of the landing before its time
    expect(flying.count("closePath")).toBe(1);
    expect(flying.texts).toEqual(["Gripped: S5, P1"]);
    expect(arrowTips(flying.calls)).toContain("152.5,0"); // ten short of where they are at 1250, not of the landing
    const landed = draw(grip(), 1500);
    expect(arrowTips(landed.calls)).toContain("190,0");
    expect(landed.texts).toEqual(["Gripped: S5, P1, 100 yd"]);
  });
  it("gets words only under 5 yards", () => {
    const short = draw(grip({ to_spot: spot(104), distance_yd: 4.6 }), 4000);
    expect(short.count("closePath")).toBe(0);
    expect(radii(short.calls)).toEqual([]);
    expect(short.texts).toEqual(["Gripped: S5, P1, 4 yd"]);
  });
  it("with an open end gets no arrow, only words at the one who cast it", () => {
    const open = draw(grip({ from_spot: null, to_spot: null, distance_yd: null, landed_ms: null }), 2000);
    expect(open.count("closePath") + open.count("arc(")).toBe(0);
    expect(open.labels).toMatchObject([{ what: "Grip: S5, P2", x: 200, y: 40 }]);
  });
  it("is gone after a few seconds and never shows early", () => {
    for (const ms of [999, 4500]) expect(draw(grip(), ms).calls).toEqual([]);
  });
});

describe("a gripped add", () => {
  const onAdd = grip({ target: { actor_id: 9, instance: 1 }, from_spot: null, to_spot: null, distance_yd: null, landed_ms: null });

  it("gets a line from whoever gripped it", () => {
    const d = draw(onAdd, 2000);
    expect(d.calls).toContain("lineTo(300,300)");
    expect(d.count("closePath")).toBe(0);
    expect(d.labels).toMatchObject([{ what: "Grip: S5, N9", x: 200, y: 40 }]);
  });
  it("is named only when the log places neither it then nor where it stood", () => {
    const unplaced = draw({ ...onAdd, target: { actor_id: 30, instance: 1 } }, 2000);
    expect(unplaced.count("lineTo")).toBe(0);
    expect(unplaced.texts).toEqual(["Grip: S5, N30"]);
  });
});

describe("a spell that pulls others", () => {
  const around = grip({ target: null, from_spot: null, to_spot: spot(10, 10), distance_yd: null, landed_ms: null });

  it("pulses where it pulls to, still when motion is off", () => {
    expect(draw(around, 1100).labels).toMatchObject([{ what: "Grip: S5, P1", x: 10, y: 10 }]);
    expect(radii(draw(around, 3000).calls)[0]).toBeGreaterThan(radii(draw(around, 1100).calls)[0]!);
    expect(radii(draw(around, 3000, true).calls)).toEqual(radii(draw(around, 1100, true).calls));
  });
  it("draws nothing on the floor without a place to pull to", () => {
    const nowhere = draw({ ...around, to_spot: null }, 2000);
    expect(nowhere.count("arc(")).toBe(0);
    expect(nowhere.texts).toEqual(["Grip: S5"]);
  });
});
