import { describe, expect, it } from "vitest";

import type { BossMechanicsData } from "@/components/summary/queries";

import { buildGrid, cellLabel, cellWord, MAX_COLUMNS, moveIn, NOT_READY, type BossMechanic } from "./grid-logic";

const pull = (fight: number, over = {}) => ({
  fight,
  ordinal: fight,
  label: `P${fight}`,
  outcome: "wipe",
  duration_ms: 120_000,
  decided_ms: 100_000,
  state: "ready",
  ...over,
});
const at = (fight: number, n: number, t_ms: number, outcome = "failed", over = {}) => ({
  fight,
  n,
  ref: `ev:A:${fight}:event:${n}`,
  t_ms,
  outcome,
  after_wipe: false,
  failures: outcome === "failed" ? 1 : 0,
  measured: null,
  started: null,
  hit: [],
  players: outcome === "failed" ? [{ actor_id: 1, failures: 1, failures_after_wipe: 0, measured: null, dist_yd: null }] : [],
  ...over,
});
const night = (pulls: object[], occurrences: object[], basis = "all") => {
  const mechanic = { mechanic_id: "m", basis, occurrences } as unknown as BossMechanic;
  const data = { pulls, mechanics: [mechanic] } as unknown as BossMechanicsData;
  return buildGrid(data, mechanic);
};
const marks = (g: ReturnType<typeof night>) => g.rows.map((r) => r.cells?.map((c) => c.mark) ?? r.pull.state);
const nameOf = (id: number) => ["", "Fay", "Gus", "Hal", "Ivy", "Jo", "Kim", "Lee", "Mo"][id]!;

describe("a mechanic the log can clear", () => {
  const grid = night(
    [pull(1), pull(2), pull(3), pull(4, { state: "pending" }), pull(5, { state: "stale" }), pull(6, { outcome: "kill" })],
    [
      at(1, 1, 10_000, "clean"),
      at(1, 2, 60_000),
      at(2, 1, 11_000),
      at(2, 2, 110_000, "failed", { after_wipe: true }),
      at(3, 1, 12_000, "unresolved"),
      at(4, 1, 10_000, "clean"),
      at(6, 1, 10_000, "clean"),
      at(6, 2, 61_000, "clean"),
    ],
  );

  it("has a column for each time it came up, and a dash where it didn't", () => {
    expect(grid.columns.map((c) => c.label)).toEqual(["1st", "2nd"]);
    expect(marks(grid)).toEqual([
      ["clean", "failed"],
      ["failed", "failed"],
      ["unresolved", "none"],
      "pending",
      "stale",
      ["clean", "clean"],
    ]);
  });

  it("gives a pull that isn't worked out no cells and words of its own", () => {
    expect(grid.rows[3]!.cells).toBeNull();
    expect(NOT_READY.pending).toBe("Not worked out yet");
    expect(NOT_READY.stale).toBe("Out of date");
  });

  it("counts the wipes that failed over those that settled it, without the kill or what came after the wipe", () => {
    expect(grid.foot).toEqual([
      { failed: 1, reached: 2 },
      { failed: 1, reached: 1 },
    ]);
    expect(grid.rows[1]!.cells![1]!.afterWipe).toBe(true);
  });

  it("names each cell by pull, time and what happened", () => {
    const say = (row: number, col: number) =>
      cellLabel(grid.rows[row]!.pull, grid.columns[col]!, grid.rows[row]!.cells![col]!, nameOf);
    expect(say(0, 0)).toBe("P1, 1st time, 0:10.0: clean");
    expect(say(0, 1)).toBe("P1, 2nd time, 1:00.0: failed, 1 failure: Fay");
    expect(say(1, 1)).toMatch(/not counted\)$/);
    expect(say(2, 0)).toBe("P3, 1st time, 0:12.0: the pull ended before it was settled");
    expect(say(2, 1)).toBe("P3, 2nd time: didn't come up");
  });
});

it("names a cast by how many finished, and caps a long list of names", () => {
  const players = [1, 2, 3, 4, 5, 6, 7, 8].map((id) => ({ actor_id: id, failures: id === 8 ? 2 : 1, failures_after_wipe: 0 }));
  const grid = night([pull(1)], [
    at(1, 1, 10_000, "failed", { started: 24, measured: 2, failures: 2, players: [] }),
    at(1, 2, 20_000, "failed", { failures: 9, players }),
  ]);
  const [cast, hits] = grid.rows[0]!.cells!;
  expect(cellLabel(grid.rows[0]!.pull, grid.columns[0]!, cast!, nameOf)).toBe("P1, 1st time, 0:10.0: failed, 2 finished of 24 casts");
  expect(cellWord(cast!)).toBe("finished");
  expect(cellLabel(grid.rows[0]!.pull, grid.columns[1]!, hits!, nameOf)).toContain("9 failures: Mo 2, Fay, Gus, Hal, Ivy, Jo and 2 more");
});

describe("a mechanic the log shows only when it is failed", () => {
  const grid = night([pull(1), pull(2, { duration_ms: 40_000, decided_ms: null })], [at(1, 1, 16_000), at(1, 2, 29_000)], "failures_only");

  it("has slices of the fight for columns, and never a clean cell", () => {
    expect(grid.sliceMs).toBe(15_000);
    expect(grid.columns.map((c) => c.label)).toEqual(["0:00", "0:15", "0:30", "0:45", "1:00", "1:15", "1:30", "1:45"]);
    expect(marks(grid)[0]).toEqual(["blank", "failed", "blank", "blank", "blank", "blank", "blank", "blank"]);
    expect(marks(grid).flat()).not.toContain("clean");
    expect(grid.rows[0]!.cells![1]!.failures).toBe(2);
  });

  it("tells a slice with nothing logged from one the pull never reached", () => {
    expect(marks(grid)[1]!.slice(0, 4)).toEqual(["blank", "blank", "blank", "none"]);
    expect(cellLabel(grid.rows[1]!.pull, grid.columns[3]!, grid.rows[1]!.cells![3]!, nameOf)).toBe("P2, 0:45 to 1:00: the pull had ended");
  });

  it("counts a wipe for the slices before it was decided", () => {
    expect(grid.foot.map((f) => f.reached)).toEqual([2, 2, 2, 1, 1, 1, 1, 0]);
  });
});

it("takes longer slices for a longer fight, and slices for more times than fit", () => {
  const long = night([pull(1, { duration_ms: 615_000 })], [at(1, 1, 1000)], "failures_only");
  expect(long.sliceMs).toBe(30_000);
  expect(long.columns.length).toBeLessThanOrEqual(MAX_COLUMNS);
  const many = night([pull(1)], Array.from({ length: 30 }, (_, i) => at(1, i + 1, i * 3000, "clean")));
  expect(many.sliceMs).toBe(15_000);
  expect(marks(many)[0]!.slice(0, 6)).toEqual(["clean", "clean", "clean", "clean", "clean", "clean"]);
});

describe("moving through the grid", () => {
  const grid = night([pull(1), pull(2, { state: "pending" }), pull(3)], [at(1, 1, 1000), at(1, 2, 2000), at(3, 1, 1000)]);
  it.each([
    [{ row: 0, col: 1 }, "ArrowRight", false, { row: 0, col: 2 }],
    [{ row: 0, col: 2 }, "ArrowRight", false, { row: 0, col: 2 }],
    [{ row: 0, col: 0 }, "ArrowLeft", false, { row: 0, col: 0 }],
    [{ row: 0, col: 2 }, "ArrowDown", false, { row: 1, col: 1 }],
    [{ row: 2, col: 2 }, "Home", false, { row: 2, col: 0 }],
    [{ row: 2, col: 2 }, "Home", true, { row: 0, col: 0 }],
    [{ row: 0, col: 0 }, "End", true, { row: 2, col: 2 }],
    [{ row: 1, col: 0 }, "End", false, { row: 1, col: 1 }],
  ])("from %j, %s (ctrl %s) goes to %j", (from, key, ctrl, to) => {
    expect(moveIn(grid, from, key, ctrl)).toEqual(to);
  });
  it("leaves other keys alone", () => expect(moveIn(grid, { row: 0, col: 0 }, "a", false)).toBeNull());
});

it("keeps a row for each pull of a night with nothing worked out", () => {
  const none = night([pull(1, { state: "stale" }), pull(2, { state: "pending" })], []);
  expect(none.columns).toHaveLength(1);
  expect(marks(none)).toEqual(["stale", "pending"]);
  expect(none.foot).toEqual([{ failed: 0, reached: 0 }]);
});
