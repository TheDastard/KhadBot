import { describe, expect, it } from "vitest";

import { clampPosition, EDGE_PX, fromOffsets, GAP_PX, parseOffsets, placeWindow, toOffsets, type Box, type PlaceInput } from "./placement";

const box = (left: number, top: number, width: number, height: number): Box => ({ left, top, right: left + width, bottom: top + height });
const cover = (a: Box, b: Box | null) =>
  b ? Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)) : 0;

const WIDTH = 448;
const MIN = 358;
const WANT = 474;
const SCREEN = { width: 1440, height: 900 };

const place = (over: Partial<PlaceInput>) => {
  const viewport = over.viewport ?? SCREEN;
  const input: PlaceInput = {
    opener: null,
    row: null,
    chart: null,
    width: WIDTH,
    min: MIN,
    want: WANT,
    viewport,
    top: EDGE_PX,
    home: { x: viewport.width - WIDTH - EDGE_PX, y: 73 },
    remembered: null,
    ...over,
  };
  const at = placeWindow(input);
  const height = Math.min(input.want, at.maxHeight);
  return { at, window: box(at.x, at.y, input.width, height), input };
};
const inside = (w: Box, v: { width: number; height: number }) => w.left >= 0 && w.top >= 0 && w.right <= v.width && w.bottom <= v.height;

describe("placeWindow", () => {
  it("opens at the right edge below the top bar with nothing to avoid", () => {
    expect(place({}).at).toEqual({ x: 976, y: 73, maxHeight: 811 });
  });

  it("clears any table row at 1440 x 900, wherever it is on the screen", () => {
    for (const [height, top] of [[40, 65], [55, 65], [63, 65], [80, EDGE_PX]] as const) {
      for (let y = -height + 1; y < 900; y += 7) {
        const row = box(285, y, 1110, height);
        const opener = box(324, y + 8, 60, 20);
        const { window, at } = place({ row, opener, top });
        expect(cover(window, row), `row ${height} px at ${y}`).toBe(0);
        expect(inside(window, SCREEN)).toBe(true);
        expect(at.maxHeight).toBeGreaterThanOrEqual(MIN);
      }
    }
  });

  it("takes the taller side of the row, and the height it has", () => {
    const high = place({ row: box(285, 200, 1110, 55) });
    expect([high.window.top, high.window.bottom - high.window.top]).toEqual([263, WANT]);
    const low = place({ row: box(285, 700, 1110, 55) });
    expect(low.window.bottom).toBeLessThanOrEqual(700 - GAP_PX);
    expect(low.window.bottom - low.window.top).toBe(WANT);
    // In the middle neither side has the full height: it is as tall as the side allows.
    const middle = place({ row: box(285, 420, 1110, 55) });
    expect(middle.at.maxHeight).toBeGreaterThanOrEqual(MIN);
    expect(middle.at.maxHeight).toBeLessThan(WANT);
  });

  it("goes beside a row that leaves room", () => {
    const row = box(285, 400, 543, 39);
    const { window } = place({ row });
    expect(cover(window, row)).toBe(0);
    expect(window.bottom - window.top).toBe(WANT);
  });

  it("clears the chart as well when it can, and else covers the least of it", () => {
    const short = box(268, 100, 1144, 300);
    const lane = box(268, 200, 1144, 30);
    const clear = place({ row: lane, chart: short });
    expect(cover(clear.window, short)).toBe(0);
    // A chart as tall as the screen: the row stays clear.
    const tall = box(268, 60, 1144, 800);
    const { window } = place({ row: lane, chart: tall });
    expect(cover(window, lane)).toBe(0);
    expect(cover(window, tall)).toBeGreaterThan(0);
  });

  it("never does worse than any other place on the screen", () => {
    let seed = 7;
    const rnd = (lo: number, hi: number) => {
      seed = (seed * 48271) % 2147483647;
      return Math.round(lo + (seed / 2147483647) * (hi - lo));
    };
    const viewports = [SCREEN, { width: 1024, height: 640 }, { width: 1280, height: 720 }, { width: 700, height: 500 }];
    for (let n = 0; n < 400; n++) {
      const viewport = viewports[n % viewports.length]!;
      const chart = n % 3 ? box(rnd(0, 300), rnd(-100, 500), rnd(300, 1140), rnd(100, 600)) : null;
      const row = chart
        ? box(chart.left, rnd(chart.top, chart.bottom - 20), chart.right - chart.left, 20)
        : box(rnd(0, 600), rnd(-20, viewport.height), rnd(100, 1100), rnd(20, 400));
      const opener = box(rnd(row.left, row.right - 40), row.top + 2, 40, 16);
      const { window: full, at, input } = place({ viewport, chart, row, opener, min: 240 });
      const height = Math.min(input.min, viewport.height - EDGE_PX * 2);
      const least = box(at.x, at.y, WIDTH, height);
      expect(inside(least, viewport)).toBe(true);
      let clearRow = false;
      let clearBoth = false;
      let clearOpener = false;
      for (let x = EDGE_PX; x <= viewport.width - EDGE_PX - WIDTH; x += 8) {
        for (let y = EDGE_PX; y <= viewport.height - EDGE_PX - height; y += 8) {
          const w = box(x - GAP_PX, y - GAP_PX, WIDTH + 2 * GAP_PX, height + 2 * GAP_PX);
          clearOpener ||= !cover(w, opener);
          clearRow ||= !cover(w, row);
          clearBoth ||= !cover(w, row) && !cover(w, chart);
        }
      }
      const said = JSON.stringify({ viewport, row, chart, opener, at });
      if (clearBoth) expect(cover(full, row) + cover(full, chart), said).toBe(0);
      else if (clearRow) expect(cover(full, row), said).toBe(0);
      else if (clearOpener) expect(cover(least, opener), said).toBe(0);
    }
  });

  describe("the reader's own place", () => {
    const remembered = toOffsets({ x: 300, y: 500 }, { width: WIDTH, height: 380 }, SCREEN);

    it("wins while it is clear, and gives way when it would cover the row, going back after", () => {
      expect(place({ remembered, want: 380, row: box(285, 200, 1110, 55) }).window).toMatchObject({ left: 300, top: 500 });
      const row = box(285, 600, 1110, 55);
      const moved = place({ remembered, want: 380, row });
      expect(cover(moved.window, row)).toBe(0);
      expect(moved.window.left).toBe(300);
      expect(place({ remembered, want: 380 }).window).toMatchObject({ left: 300, top: 500 });
    });

    it("comes back into view in a smaller window", () => {
      const corner = toOffsets({ x: 976, y: 410 }, { width: WIDTH, height: WANT }, SCREEN);
      const viewport = { width: 1024, height: 640 };
      const { window } = place({ remembered: corner, viewport });
      expect(inside(window, viewport)).toBe(true);
      expect(window.right).toBe(1024 - 16);
      expect(inside(place({ remembered: corner, viewport: { width: 420, height: 400 }, width: 388 }).window, { width: 420, height: 400 })).toBe(true);
    });
  });
});

describe("clampPosition", () => {
  it("keeps the window's least height inside the viewport and shrinks it before stopping it", () => {
    const vp = { width: 1024, height: 768 };
    expect(clampPosition({ x: 100, y: 100 }, 448, 240, vp)).toEqual({ x: 100, y: 100, maxHeight: 652 });
    expect(clampPosition({ x: -20, y: -5 }, 448, 240, vp)).toEqual({ x: 0, y: 0, maxHeight: 752 });
    expect(clampPosition({ x: 900, y: 900 }, 448, 240, vp)).toEqual({ x: 576, y: 528, maxHeight: 240 });
    expect(clampPosition({ x: 50, y: 10 }, 2000, 240, vp)).toMatchObject({ x: 0, y: 10 });
  });
});

describe("offsets", () => {
  it("holds the nearer corner and survives storage", () => {
    const o = toOffsets({ x: 900, y: 40 }, { width: 448, height: 400 }, SCREEN);
    expect(o).toEqual({ x: { edge: "right", px: 92 }, y: { edge: "top", px: 40 } });
    expect(parseOffsets(JSON.stringify(o))).toEqual(o);
    expect(fromOffsets(o, { width: 448, height: 400 }, { width: 1024, height: 640 })).toEqual({ x: 484, y: 40 });
    for (const bad of [null, "", "{", "null", '{"x":{"edge":"up","px":1}}', '{"x":{"edge":"left","px":"1"},"y":{"edge":"top","px":2}}']) {
      expect(parseOffsets(bad)).toBeNull();
    }
  });
});
