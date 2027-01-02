import { describe, expect, it } from "vitest";

import { arcs, npcRef, render, source, unit, UNITS } from "./testing/extras.testing";
import { layerNotes } from "./index";
import type { SceneData } from "./layer";
import { shields } from "./shields";

type Row = SceneData["shields"][number];
const row = (ability_id: number, o: Partial<Row> = {}) =>
  ({ event_ref: `s${ability_id}${o.unit?.actor_id ?? 9}`, unit: npcRef(9), ability_id, mechanic_id: "m", start_ms: 1000, end_ms: 9000, ended_by_death: false, ...o }) as Row;
const mechanics = {
  enemy_buffs: {
    1: { name: "Ward", kind: "shield", label: "Ward" },
    2: { name: "Fury", kind: "enrage", label: "Fury" },
    3: { name: "Stone", kind: "immunity", label: "Stone" },
    4: { name: "Dominance", kind: null, label: null },
  },
} as unknown as SceneData["mechanics"];
const draw = (rows: Row[], ms = 4000, units = UNITS) => render(shields, source({ shields: rows, mechanics }, { units }), ms);

describe("shields and enrages", () => {
  it("rings the unit while the buff holds, with its label and time up", () => {
    expect(draw([row(1)], 999).calls).toEqual([]);
    const { calls, texts, view } = draw([row(1)]);
    expect(arcs(calls)[0]!.slice(0, 2)).toEqual(view.toScreen(60, 70));
    expect(texts).toEqual(["Ward: Up 3.0 s"]);
    expect(draw([row(4)]).texts).toEqual(["Dominance: Up 3.0 s"]);
  });
  it("tells the kinds apart by shape, not only colour", () => {
    const shape = (ability: number) =>
      draw([row(ability)]).calls.filter((c) => /^(arc|lineTo|fill|stroke)\(/.test(c)).map((c) => c.split("(")[0]).join(); // prettier-ignore
    expect(new Set([1, 2, 3, 4].map(shape)).size).toBe(4);
  });
  it("names a pack's buff once with a count, without times", () => {
    const units = [...UNITS, unit("9:2", 62, 70, { npc: true })];
    const rows = [row(2), row(2, { unit: npcRef(9, 2), event_ref: "other" })];
    expect(draw(rows, 4000, units).texts).toEqual(["2× Fury"]);
  });
  it("nests the rings of two buffs on one unit", () => {
    const radii = arcs(draw([row(4), row(2, { end_ms: 9000 }), row(1)]).calls).map((a) => a[2]!);
    expect(new Set(radii).size).toBeGreaterThan(2);
  });
  it("says how long a shield held, unless the unit died with it or the buff is no shield", () => {
    expect(draw([row(1)], 9000).texts).toEqual(["Ward: Ended, 8.0 s"]);
    expect(draw([row(2)], 9000).texts).toEqual([]);
    // The death is logged just after the removal: the end is not announced even before it.
    const units = [...UNITS.slice(0, 3), unit("9", 60, 70, { npc: true, diedMs: 9100 })];
    expect(draw([row(1, { ended_by_death: true })], 9050, units).texts).toEqual([]);
    expect(draw([row(1, { end_ms: null, ended_by_death: null })], 99_000).texts).toEqual(["Ward: Up 98.0 s"]);
  });
  it("announces nothing on a unit that has died since", () => {
    const units = [...UNITS.slice(0, 3), unit("9", 60, 70, { npc: true, diedMs: 10_000 })];
    expect(draw([row(1)], 9500, units).texts).toEqual(["Ward: Ended, 8.0 s"]);
    expect(draw([row(1)], 10_500, units).texts).toEqual([]);
  });
  it("greys its switch out with why when the pull has none or never loaded them", () => {
    expect(layerNotes(source().scene, [shields])).toEqual({ shields: "None in this pull" });
    const gap = { gaps: [{ section: "shields" as const, reason: "not_recorded" as const, partial: false }] };
    expect(layerNotes(source(gap).scene, [shields])).toEqual({ shields: "Not recorded for this pull" });
  });
});
