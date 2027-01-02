import { describe, expect, it } from "vitest";

import { buildTimeline } from "./marker-build";
import { R, lanes } from "./marker-fixtures.testing";
import { activeAt, castsForWindow, linkedIds, personalPlayersFor, stepIndex, windowOfDeath } from "./marker-links";

describe("personalPlayersFor", () => {
  const model = buildTimeline(lanes());

  it("shows the selected death's player, or a selected personal's caster", () => {
    expect(personalPlayersFor(model, null, false)).toEqual([]);
    expect(personalPlayersFor(model, `${R}:death:1`, false)).toEqual(["Tank"]);
    expect(personalPlayersFor(model, `${R}:cd:871:1`, false)).toEqual(["Tank"]);
    expect(personalPlayersFor(model, `${R}:cd:97462:1`, false)).toEqual([]);
  });

  it("shows everyone with a personal when asked", () => {
    expect(personalPlayersFor(model, null, true)).toEqual(["Mage", "Tank"]);
  });
});

describe("selection links", () => {
  const model = buildTimeline(lanes());
  const id = (spell: string) => model.cooldowns.find((c) => c.spell === spell)!.id;
  const [w1, w2] = model.windows;

  it("knows when a cast was active", () => {
    const rally = model.lanes["raid-defensives"].marks[0]!;
    expect(activeAt(rally, 45_000)).toBe(true);
    expect(activeAt(rally, 55_000)).toBe(true);
    expect(activeAt(rally, 55_001)).toBe(false);
    expect(activeAt(model.lanes["raid-defensives"].marks[1]!, 48_000)).toBe(true);
    expect(activeAt(model.lanes["raid-defensives"].marks[1]!, 48_001)).toBe(false);
  });

  it("links a window to the casts active at its first hit and the raid defensives the payload lists", () => {
    expect(castsForWindow(model, w1!).map((c) => c.spell)).toEqual(["Rallying Cry"]);
    const linked = linkedIds(model, w1!.ref)!;
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(true);
    expect(linked.has(id("Power Word: Barrier"))).toBe(false);
    // Tank died 4 s after the first hit.
    expect(linked.has(`${R}:death:1`)).toBe(true);
    expect(linked.has(`${R}:death:2`)).toBe(false);
    expect(linked.has(w2!.id)).toBe(false);
  });

  it("links a death to the casts on that player, their personals and the window it fell in", () => {
    expect(windowOfDeath(model.windows, model.deaths[0]!)?.id).toBe(w1!.id);
    expect(windowOfDeath(model.windows, model.deaths[1]!)?.id).toBe(w2!.id);
    const linked = linkedIds(model, `${R}:death:1`)!;
    expect(linked.has(id("Ironbark"))).toBe(true);
    expect(linked.has(id("Rebirth"))).toBe(true);
    expect(linked.has(id("Shield Wall"))).toBe(true);
    expect(linked.has(id("Ice Block"))).toBe(false);
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(false);
  });

  it("links a cast to the windows its effect covered", () => {
    const linked = linkedIds(model, id("Rallying Cry"))!;
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(w2!.id)).toBe(false);
    expect(linkedIds(model, id("Power Word: Barrier"))!.has(w1!.id)).toBe(false);
  });

  it("links nothing for no selection, a mechanic or an unknown ref", () => {
    expect(linkedIds(model, null)).toBeNull();
    expect(linkedIds(model, `${R}:mech:quiet`)).toBeNull();
    expect(linkedIds(model, "nope")).toBeNull();
  });

});

describe("stepIndex", () => {
  it("steps without wrapping", () => {
    expect(stepIndex(5, 2, "ArrowRight")).toBe(3);
    expect(stepIndex(5, 4, "ArrowRight")).toBe(4);
    expect(stepIndex(5, 0, "ArrowLeft")).toBe(0);
    expect(stepIndex(5, 2, "ArrowUp")).toBe(1);
  });

  it("jumps to the ends and starts from an end when nothing is focused", () => {
    expect(stepIndex(5, 2, "Home")).toBe(0);
    expect(stepIndex(5, 2, "End")).toBe(4);
    expect(stepIndex(5, -1, "ArrowRight")).toBe(0);
    expect(stepIndex(5, -1, "ArrowLeft")).toBe(4);
    expect(stepIndex(0, -1, "ArrowRight")).toBe(-1);
  });
});
