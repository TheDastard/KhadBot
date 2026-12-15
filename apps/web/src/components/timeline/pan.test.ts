import { describe, expect, it } from "vitest";

import {
  gestureAt,
  isDrag,
  pointerToMs,
  scrollForStart,
  startCentredOn,
  stepView,
  visibleText,
  visibleWindow,
} from "./pan";

const D = 600_000; // a 10-minute pull
const VP = 1000; // the viewport, px

describe("pointerToMs", () => {
  const at = (clientX: number, zoom: number, scrollLeft = 0, viewportLeft = 0) =>
    pointerToMs(clientX, { viewportLeft, scrollLeft, viewportPx: VP, zoom }, D);

  it("maps the viewport across the whole pull at zoom 1", () => {
    expect(at(0, 1)).toBe(0);
    expect(at(500, 1)).toBe(300_000);
    expect(at(1000, 1)).toBe(D);
  });

  it("allows for the viewport's place on the page", () => {
    expect(at(260, 1, 0, 10)).toBe(150_000);
  });

  it("follows the zoom and the scroll", () => {
    // Zoom 4: the track is 4000 px, 150 ms a pixel.
    expect(at(500, 4)).toBe(75_000);
    expect(at(500, 4, 1000)).toBe(225_000);
    expect(at(0, 4, 3000)).toBe(450_000);
    // Zoom 60 (10 s across): 10 ms a pixel.
    expect(at(250, 60, 30_000)).toBe(302_500);
  });

  it("clamps to the pull and gives 0 without a width", () => {
    expect(at(-50, 2)).toBe(0);
    expect(at(5000, 2, 1000)).toBe(D);
    expect(pointerToMs(100, { viewportLeft: 0, scrollLeft: 0, viewportPx: 0, zoom: 1 }, D)).toBe(0);
  });
});

describe("the view and its scroll", () => {
  it("is the whole pull at zoom 1", () => {
    expect(visibleWindow(0, VP, 1, D)).toEqual({ startMs: 0, endMs: D });
  });

  it("is a zoom's share of the pull from the scroll offset", () => {
    expect(visibleWindow(0, VP, 4, D)).toEqual({ startMs: 0, endMs: 150_000 });
    expect(visibleWindow(1000, VP, 4, D)).toEqual({ startMs: 150_000, endMs: 300_000 });
    expect(visibleWindow(3000, VP, 4, D)).toEqual({ startMs: 450_000, endMs: D });
  });

  it("goes back to the scroll it came from, at every zoom", () => {
    for (const zoom of [1.25, 2, 4, 12.5, 60]) {
      for (const scroll of [0, 137, 999, VP * zoom - VP].filter((s) => s <= VP * zoom - VP)) {
        const v = visibleWindow(scroll, VP, zoom, D);
        expect(scrollForStart(v.startMs, VP, zoom, D)).toBeCloseTo(scroll, 6);
      }
    }
  });

  it("clamps a start the track can't scroll to", () => {
    expect(scrollForStart(-5_000, VP, 4, D)).toBe(0);
    expect(scrollForStart(D, VP, 4, D)).toBe(3000);
    expect(scrollForStart(300_000, VP, 1, D)).toBe(0);
  });

  it("centres a jump inside the pull", () => {
    expect(startCentredOn(300_000, 60_000, D)).toBe(270_000);
    expect(startCentredOn(10_000, 60_000, D)).toBe(0);
    expect(startCentredOn(D, 60_000, D)).toBe(540_000);
  });

  it("names the view", () => {
    expect(visibleText({ startMs: 100_000, endMs: 160_000 }, 477_000)).toBe("Visible: 1:40 to 2:40 of 7:57");
  });
});

describe("stepView", () => {
  const view = { startMs: 100_000, endMs: 160_000 };

  it("moves a tenth of the view on the arrows, a whole view on the page keys", () => {
    expect(stepView("ArrowRight", view, D)).toBe(106_000);
    expect(stepView("ArrowLeft", view, D)).toBe(94_000);
    expect(stepView("PageDown", view, D)).toBe(160_000);
    expect(stepView("PageUp", view, D)).toBe(40_000);
  });

  it("goes to the ends on Home and End and stays inside the pull", () => {
    expect(stepView("Home", view, D)).toBe(0);
    expect(stepView("End", view, D)).toBe(540_000);
    expect(stepView("PageUp", { startMs: 10_000, endMs: 70_000 }, D)).toBe(0);
    expect(stepView("PageDown", { startMs: 530_000, endMs: 590_000 }, D)).toBe(540_000);
  });

  it("ignores other keys", () => {
    expect(stepView("Enter", view, D)).toBeNull();
  });
});

describe("gestures", () => {
  const rulers = { top: 30, bottom: 300 };

  it("pans on the rows and brushes on the rulers", () => {
    expect(gestureAt(100, false, rulers)).toBe("pan");
    expect(gestureAt(10, false, rulers)).toBe("brush");
    expect(gestureAt(305, false, rulers)).toBe("brush");
  });

  it("brushes anywhere with Shift held", () => {
    expect(gestureAt(100, true, rulers)).toBe("brush");
  });

  it("is a drag only past a few pixels", () => {
    expect(isDrag(2, 2)).toBe(false);
    expect(isDrag(4, 0)).toBe(true);
    expect(isDrag(0, -5)).toBe(true);
  });
});
