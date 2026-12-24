import { describe, expect, it } from "vitest";

import type { EventRow } from "@/components/events/event-rows";

import { death, pullDeaths } from "./fixtures";
import { countsLine, deathGroups, diedWith, foldDeaths, graphMarks, killingHit, sharedReason, verdictCounts } from "./logic";

const titles = (deaths: Parameters<typeof deathGroups>[0]) => deathGroups(deaths).map((g) => [g.title, g.deaths.length]);

describe("the list's groups", () => {
  it("puts every death without a verdict after the collapse, and keeps a judged one with the collapse", () => {
    const deaths = [
      death(1),
      death(2, { group: "collapse" }),
      death(3, { group: "after", verdict: "raid" }),
      death(4, { group: "after", verdict: null }),
    ];
    expect(titles(deaths)).toEqual([["Before the collapse", 1], ["The collapse", 2], ["After the collapse", 1]]);
  });

  it("names the first group for what follows it, and leaves empty groups out", () => {
    expect(titles([death(1)])).toEqual([["Deaths", 1]]);
    expect(titles([death(1), death(2, { group: "after", verdict: null })])).toEqual([
      ["Before the pull was decided", 1],
      ["After the pull was decided", 1],
    ]);
    expect(titles([])).toEqual([]);
  });
});

describe("folding", () => {
  const at = (n: number, t_ms: number, id = "waves") => death(n, { t_ms, killer: { kind: "mechanic", id } });

  it("folds deaths to one killer within the served limit of the first, past others between them", () => {
    const deaths = [at(1, 0), at(2, 500, "soak"), at(3, 1500), at(4, 1501)];
    expect(foldDeaths(deaths, 1500).map((r) => r.map((d) => d.t_ms))).toEqual([[0, 1500], [500], [1501]]);
    expect(diedWith(deaths, deaths[0]!, 1500).map((d) => d.ref)).toEqual([deaths[2]!.ref]);
  });

  it("never folds a death the log names no killer for", () => {
    const deaths = [death(1, { t_ms: 0, killer: null }), death(2, { t_ms: 0, killer: null })];
    expect(foldDeaths(deaths, 1500)).toHaveLength(2);
    expect(diedWith(deaths, deaths[0]!, 1500)).toEqual([]);
  });

  it("counts verdicts in the rule's order and shares a reason only word for word", () => {
    const deaths = [death(1, { verdict: "none" }), death(2), death(3)];
    expect(countsLine(verdictCounts(deaths))).toBe("2 avoidable, 1 no clear answer");
    expect(sharedReason(deaths)).toBeNull();
    expect(sharedReason([deaths[0]!, { ...deaths[0]!, ref: "x" }])).toBe(deaths[0]!.reason);
    expect(pullDeaths(deaths).counts.not_judged).toBe(0);
  });
});

describe("the health graph's marks", () => {
  const row = (seq: number, t_ms: number, over: Partial<EventRow>): EventRow =>
    ({ ref: `ev:A:1:event:${seq}`, seq, t_ms, type: "damage", target: "P1", ability: "Bite", ability_id: 1, amount: 10, ...over }) as EventRow;
  const d = death(1, { t_ms: 20_000 });
  const rows = [
    row(1, 12_000, { amount: 50 }),
    row(2, 13_000, { amount: 90 }),
    row(3, 14_000, { ability: "Claw", ability_id: 2, amount: 5 }),
    row(4, 15_000, { type: "heal", ability: "Mend", ability_id: 3, amount: 40, source: "P2" }),
    row(5, 19_950, { ability: "Wave", ability_id: 4, amount: 300 }),
    row(6, 20_000, { ability: "Splash", ability_id: 5, amount: 1 }),
    row(7, 20_000, { type: "death", ability: "Wave", ability_id: 4, amount: null }),
  ];

  it("takes the killing blow from the ability the death row names", () => {
    expect(killingHit(rows, d, "P1")?.seq).toBe(5);
    expect(killingHit(rows.slice(0, 6), d, "P1")?.seq).toBe(6);
    expect(killingHit([], d, "P1")).toBeNull();
  });

  it("marks the last hits, each other ability's largest, the biggest heal, cooldowns on them and the death", () => {
    const presses = [
      { t_ms: 16_000, spell_id: 9, spell: "Wall", caster: "P1", recipient: null, ref: "a" },
      { t_ms: 17_000, spell_id: 8, spell: "Cocoon", caster: "P2", recipient: "P1", ref: "b" },
      { t_ms: 17_000, spell_id: 8, spell: "Cocoon", caster: "P1", recipient: "P2", ref: "c" },
      { t_ms: 5_000, spell_id: 9, spell: "Wall", caster: "P1", recipient: null, ref: "d" },
    ];
    const marks = graphMarks(rows, presses, d, "P1", 100);
    expect(marks.map((m) => `${m.kind}:${m.name}`)).toEqual([
      "hit:Bite", "hit:Claw", "heal:Mend", "press:Wall", "press:Cocoon", "hit:Wave", "hit:Splash", "death:Caustic Waves",
    ]);
    expect(marks.find((m) => m.name === "Cocoon")?.from).toBe("P2");
    expect(marks[0]?.amount).toBe(90);
  });
});
