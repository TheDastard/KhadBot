import { describe, expect, it } from "vitest";

import { placePeaks } from "./slice-peaks";

const px = (ms: number) => ms / 100;
const sides = (...times: number[]) => placePeaks(times.map((tMs) => ({ tMs, label: "5:00 · 4.1M/s" })), px, 700).map((p) => p.side);

describe("placePeaks", () => {
  it("puts a label before its dot, after it at the start, and leaves it out where it has no room", () => {
    expect(sides(30_000)).toEqual(["before"]);
    expect(sides(2_000)).toEqual(["after"]);
    // The biggest keeps its place; one just before it goes the other way, one between two dots has none.
    expect(sides(30_000, 31_000)).toEqual(["before", "after"]);
    expect(sides(30_000, 31_000, 30_500)).toEqual(["before", "after", null]);
    // The cutoff's label stands before it.
    expect(placePeaks([{ tMs: 30_000, label: "5:00" }], px, 700, () => [250, 298]).map((p) => p.side)).toEqual(["after"]);
  });
});
