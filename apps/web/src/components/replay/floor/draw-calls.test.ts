// apps/web/src/components/replay/floor/draw-calls.test.ts
//
// The canvas calls of what no layer test draws: the marks under the units, the markers and names of the units, and the
// selected moment.

import { describe, expect, it } from "vitest";

import { buildFrame, drawScene } from "./draw";
import { drawSelection, selectionBoxes, type PlacedSelection } from "./draw-selection";
import { makeView } from "../floor-geometry";
import { PALETTE, recorder, unit } from "../layers/testing/extras.testing";
import type { ActiveMark } from "../moments/marks";
import { DEFAULT_LAYERS } from "../settings";

const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400);

const mark = (kind: "cast" | "failure" | "death", x: number): ActiveMark => ({
  mark: { id: kind, kind, tMs: 0, place: { x, y: 20, uimap_id: 1, sample_age_ms: 0 }, ref: "r", label: "Bolt", distanceYd: 3 },
  ageMs: 0,
  opacity: 0.5,
});

describe("the floor's canvas calls", () => {
  it("draws the marks, and the units with their names", () => {
    const { calls, ctx } = recorder();
    const units = [
      unit("1", 40, 40),
      unit("2", 60, 40),
      unit("3", 50, 50, { diedMs: 0 }),
      { ...unit("7", 70, 70, { npc: true }), boss: true },
      unit("8", 70, 30, { npc: true }),
      unit("9", 30, 70, { npc: true }),
    ];
    drawScene(ctx, {
      view, floor: 1, frame: buildFrame(units, 1000, 1, view, true), marks: [mark("cast", 20), mark("failure", 30), mark("death", 40)],
      layers: { ...DEFAULT_LAYERS, hits: true, judged: true, casts: true, names: true }, followKey: "1", linkedKey: "2",
      reducedMotion: false, palette: PALETTE, hoverKey: "8",
      npcMarks: new Map([["8", { boss: false, number: 1, shape: "diamond", accent: "warn" }]]),
      npcPortraits: new Map([["9", { image: { naturalWidth: 20, naturalHeight: 10 } as HTMLImageElement }]]),
    }); // prettier-ignore
    expect(calls).toMatchSnapshot();
  });

  it("draws the selected moment", () => {
    const { calls, ctx } = recorder();
    const placed: PlacedSelection = {
      spots: [{ role: "blamed", label: "U1", sx: 100, sy: 100 }],
      line: { x1: 100, y1: 100, x2: 200, y2: 100 },
      distance: { text: "5.0 yd", sx: 150, sy: 100 },
    };
    drawSelection(ctx, placed, PALETTE);
    expect([selectionBoxes(ctx, placed), calls]).toMatchSnapshot();
  });
});
