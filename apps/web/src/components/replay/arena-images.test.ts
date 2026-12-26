import { describe, expect, it } from "vitest";

import { artWidthPx, missingArenas, type ArenaImage } from "./arena-images";

const image = (width: number, whole = false): ArenaImage => ({ image: { width } as HTMLCanvasElement, whole });
const a = { url: "a", widthPx: 2048 };
const b = { url: "b", widthPx: 2048 };

describe("artWidthPx", () => {
  // 100 x 100 yards shown on 400 px, under a background of 200 x 200 yards: 800 px at 1x.
  const shown = { minX: 0, maxX: 100, minY: 0, maxY: 100 };
  const art = { bounds: { min_x: -50, max_x: 150, min_y: -50, max_y: 150 } };

  it("is the background's width at a zoom in device pixels, rounded up to a step", () => {
    expect(artWidthPx(art, shown, 400, 400, 1, 4)).toBe(3584); // 3,200 px
    expect(artWidthPx(art, shown, 400, 400, 2, 4)).toBe(6656);
    expect(artWidthPx(art, shown, 400, 400, 1, 1)).toBe(1024); // the pop-up replay doesn't zoom
  });
  it("doesn't change with a few pixels of the window", () => {
    expect(artWidthPx(art, shown, 410, 410, 1, 4)).toBe(artWidthPx(art, shown, 400, 400, 1, 4));
  });
});

describe("missingArenas", () => {
  it("asks for each phase's background once", () => {
    expect(missingArenas([[a], [b], [a]], {}, new Map())).toEqual([a, b]);
    expect(missingArenas([[a], [b]], {}, new Map([["a", 2048]]))).toEqual([b]);
  });
  it("asks for the next best only when the best failed, and for nothing when all did", () => {
    expect(missingArenas([[a, b]], {}, new Map())).toEqual([a]);
    expect(missingArenas([[a, b]], { a: "failed" }, new Map([["a", 2048]]))).toEqual([b]);
    expect(missingArenas([[a]], { a: "failed" }, new Map())).toEqual([]);
  });
  it("asks again for a larger one, unless the whole file is here", () => {
    expect(missingArenas([[a]], { a: image(1024) }, new Map([["a", 1024]]))).toEqual([a]);
    expect(missingArenas([[a]], { a: image(1024, true) }, new Map([["a", 1024]]))).toEqual([]);
    expect(missingArenas([[a]], { a: image(4096) }, new Map())).toEqual([]);
  });
});
