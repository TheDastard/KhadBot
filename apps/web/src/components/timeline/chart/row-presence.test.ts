import { describe, expect, it } from "vitest";

import type { ChannelRow } from "../rows/channel-layout";
import type { ChannelId } from "../channels";
import { leavingAfter, withLeaving } from "./row-presence";

const row = (id: ChannelId, top: number, height = 40): ChannelRow =>
  ({ id, kind: "deaths", top, height });

const a = row("mechanics", 30);
const b = row("deaths", 70);
const c = row("dispels", 110);

describe("leaving rows", () => {
  it("keeps a row that left, with the rows that followed it", () => {
    const left = leavingAfter([a, b, c], [a, { ...c, top: 70 }], [], false);
    expect(left).toEqual([{ row: b, next: ["dispels"] }]);
  });

  it("collapses a leaving row where the rows after it now start, or at the end", () => {
    const rows = [a, { ...c, top: 70 }];
    const drawn = withLeaving(rows, [{ row: b, next: ["dispels"] }], 110);
    expect(drawn.map((r) => [r.id, r.top, r.height, !!r.leaving])).toEqual([
      ["mechanics", 30, 40, false],
      ["deaths", 70, 0, true],
      ["dispels", 70, 40, false],
    ]);
    const last = withLeaving([a, { ...b }], [{ row: c, next: [] }], 110);
    expect(last.at(-1)).toMatchObject({ id: "dispels", top: 110, height: 0, leaving: true });
  });

  it("drops a row that comes back, and returns the same list when nothing changed", () => {
    const leaving = leavingAfter([a, b], [a], [], false);
    expect(leavingAfter([a], [a, b], leaving, false)).toEqual([]);
    expect(leavingAfter([a], [a], leaving, false)).toBe(leaving);
  });

  it("keeps nothing under reduced motion", () => {
    expect(leavingAfter([a, b, c], [a], [], true)).toEqual([]);
    const leaving = leavingAfter([a, b], [a], [], false);
    expect(leavingAfter([a], [a], leaving, true)).toEqual([]);
  });
});
