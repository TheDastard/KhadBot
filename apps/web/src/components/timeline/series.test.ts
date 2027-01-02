import { describe, expect, it } from "vitest";

import {
  buildSeries,
  deficitPolygons,
  deficitSeconds,
  niceCeil,
  rateText,
  readoutAt,
  rollingMean,
  seriesHasData,
  seriesSummary,
  seriesTop,
  svgPoints,
} from "./series";
import { seriesReadout } from "./rows/channel-series";

describe("rollingMean", () => {
  it("averages five seconds centred on each, fewer at the edges", () => {
    expect(rollingMean([5, 5, 5, 5, 5, 5])).toEqual([5, 5, 5, 5, 5, 5]);
    const out = rollingMean([10, 0, 0, 0, 0, 0, 0]);
    // Second 0 sees seconds 0-2, second 1 sees 0-3, second 2 sees 0-4; second 3 is past the spike.
    expect(out.slice(0, 4)).toEqual([10 / 3, 10 / 4, 10 / 5, 0]);
    const end = rollingMean([0, 0, 0, 0, 0, 0, 10]);
    expect(end.slice(-3)).toEqual([10 / 5, 10 / 4, 10 / 3]);
  });

  it("handles empty and short arrays", () => {
    expect(rollingMean([])).toEqual([]);
    expect(rollingMean([7])).toEqual([7]);
    expect(rollingMean([2, 4])).toEqual([3, 3]);
  });
});

describe("y scale", () => {
  it("rounds the higher line's peak up to 1, 2, 2.5 or 5 times a power of ten", () => {
    expect(niceCeil(0)).toBe(1);
    expect(niceCeil(1)).toBe(1);
    expect(niceCeil(1.1)).toBe(2);
    expect(niceCeil(2.2)).toBe(2.5);
    expect(niceCeil(3)).toBe(5);
    expect(niceCeil(7_000)).toBe(10_000);
    expect(niceCeil(1_150_000)).toBe(2_000_000);
    expect(seriesTop([100, 900], [1_100, 0])).toBe(2_000);
    expect(seriesTop([], [])).toBe(1);
    expect(rateText(1_200_000)).toBe("1.2M/s");
  });

  it("maps values to px from the plot's top", () => {
    expect(svgPoints([[0.5, 0], [1.5, 50], [2.5, 100]], 100, 64)).toBe("0.5,64 1.5,32 2.5,0");
  });
});

describe("deficitPolygons", () => {
  it("draws nothing while healing keeps up", () => {
    expect(deficitPolygons([1, 2, 3], [3, 3, 3])).toEqual([]);
    expect(deficitPolygons([], [])).toEqual([]);
  });

  it("closes each run along both lines, with interpolated crossings", () => {
    // Taken crosses healing (10) halfway between seconds 0 and 1, and again halfway between seconds 2 and 3.
    const polys = deficitPolygons([0, 20, 20, 0], [10, 10, 10, 10]);
    expect(polys).toEqual([
      [
        [1, 10],
        [1.5, 20],
        [2.5, 20],
        [3, 10],
        [2.5, 10],
        [1.5, 10],
      ],
    ]);
  });

  it("starts and ends a run at the pull's edges", () => {
    const polys = deficitPolygons([20, 0, 20], [10, 10, 10]);
    expect(polys).toHaveLength(2);
    expect(polys[0]![0]).toEqual([0.5, 20]);
    expect(polys[0]!.at(-1)).toEqual([0.5, 10]);
    expect(polys[1]!.at(-1)).toEqual([2.5, 10]);
    expect(polys[1]![1]).toEqual([2.5, 20]);
  });

  it("counts the seconds in deficit", () => {
    expect(deficitSeconds([0, 20, 20, 0], [10, 10, 10, 10])).toBe(2);
    expect(deficitSeconds([5, 5], [5, 5])).toBe(0);
  });
});

describe("the series model", () => {
  const s = buildSeries([0, 0, 100, 0, 0, 0, 0, 0], [10, 10, 10, 10, 10, 10, 10, 10]);

  it("finds the peak, the deficit and whether there is anything to draw", () => {
    expect(s.peakS).toBe(0);
    expect(s.taken[0]).toBeCloseTo(100 / 3);
    expect(s.deficitS).toBe(5); // seconds 0 to 4 see the spike (20 or more) above 10
    expect(seriesHasData(s)).toBe(true);
    expect(seriesHasData(buildSeries([0, 0], [0, 0]))).toBe(false);
  });

  it("reads out both means at a second, nothing outside the pull", () => {
    expect(readoutAt(s, 2_400)).toEqual({ second: 2, taken: 20, healing: 10 });
    expect(readoutAt(s, -1)).toBeNull();
    expect(readoutAt(s, 8_000)).toBeNull();
    expect(seriesReadout(s, 7_000)).toMatchObject({ second: 7, peak: false, deficit: false });
    expect(seriesReadout(s, null)).toMatchObject({ second: 0, peak: true, deficit: true });
    expect(seriesReadout(buildSeries([0], [5]), undefined)).toBeNull();
  });

  it("sums the row up for screen readers", () => {
    expect(seriesSummary(s)).toBe(
      "Damage taken vs healing per second, 5 s average: damage taken peaks at 33/s at 0:00; above healing for 5 seconds",
    );
    expect(seriesSummary(buildSeries([0], [5]))).toBe("Damage taken vs healing per second, 5 s average: no damage taken");
  });
});
