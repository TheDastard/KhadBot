import { describe, expect, it } from "vitest";

import { distanceLabel, failureGeometry } from "./failure-geometry";

const place = (x: number, y: number, uimap_id = 1, sample_age_ms = 0) => ({ x, y, uimap_id, sample_age_ms });

const hit = (over: Record<string, unknown>) => ({
  event_ref: "ev:X:1:event:10",
  t_ms: 10_000,
  target: "Gisla",
  player: "Gisla",
  place: place(10, 10),
  distance_yd: null,
  blamed_place: null,
  ...over,
});

describe("failureGeometry", () => {
  it("is null without a judged distance", () => {
    expect(failureGeometry({ failed_hits: [hit({})] })).toBeNull();
    expect(failureGeometry({ failed_hits: [] })).toBeNull();
    expect(failureGeometry({})).toBeNull();
  });

  it("joins the hit to the carrier charged under nearest_carrier blame and keeps the record's distance", () => {
    // The drawn line is 5 yd long; the label is the rule's 2.4, never the line's length.
    const g = failureGeometry({
      failed_hits: [
        hit({ player: "Rhosyn", distance_yd: 2.4, blamed_place: place(13, 14, 1, 300) }),
        hit({ event_ref: "ev:X:1:event:11", target: "Fenrik", player: "Rhosyn", place: place(20, 20) }),
      ],
    })!;
    expect(g.distanceYd).toBe(2.4);
    expect(distanceLabel(g.distanceYd)).toBe("2.4 yd");
    expect(g.line).toEqual({ from: place(10, 10), to: place(13, 14, 1, 300) });
    expect(g.labelAt).toMatchObject({ x: 11.5, y: 12, uimap_id: 1 });
    expect(g.blamed).toEqual({ place: place(13, 14, 1, 300), player: "Rhosyn" });
    expect(g.hits.map((h) => h.target)).toEqual(["Gisla", "Fenrik"]);
  });

  it("draws no line under a range rule, whose other end the record doesn't hold", () => {
    const g = failureGeometry({ failed_hits: [hit({ distance_yd: 3.1, blamed_place: place(9, 9, 1, 120) })] })!;
    expect(g.line).toBeNull();
    expect(g.labelAt).toEqual(place(9, 9, 1, 120));
    expect(g.distanceYd).toBe(3.1);
  });

  it("draws no line across floors, and has no label place when nothing is placed", () => {
    const across = failureGeometry({ failed_hits: [hit({ player: "Rhosyn", distance_yd: 2, blamed_place: place(1, 1, 2) })] })!;
    expect(across.line).toBeNull();
    const unplaced = failureGeometry({ failed_hits: [hit({ place: null, distance_yd: 4.5 })] })!;
    expect(unplaced.labelAt).toBeNull();
    expect(unplaced.hits).toEqual([]);
    expect(unplaced.distanceYd).toBe(4.5);
  });
});
