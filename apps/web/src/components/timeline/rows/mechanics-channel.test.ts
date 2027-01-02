import { describe, expect, it } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";

import { buildTimeline } from "../marker-build";
import {
  DISPEL_PAD,
  DISPEL_PITCH,
  H_MECH_LINE,
  H_MECH_ROW,
  H_MECH_SOURCE,
  H_MECH_STRIP,
  MAX_DISPEL_ROWS,
  TICK_MAX,
  TICK_MIN,
  dispelRowHeight,
  dispelText,
  layoutMechanics,
  median,
  mostLine,
  tickHeight,
} from "./mechanics-channel";
import type { PullTimelineData } from "../queries";

const R = "ev:T:1";
const ref = (id: string) => `${R}:mech:${id}`;

type Cluster = PullTimelineData["mechanics"][number];
function cluster(id: string, n: number, t: number, failed: string[], extra: Partial<Cluster> = {}): Cluster {
  return {
    mechanic_id: id,
    name: id.charAt(0).toUpperCase() + id.slice(1),
    cluster: n,
    t_ms: t,
    end_ms: t + 1_000,
    hits: Math.max(1, failed.length),
    failures: failed.length,
    failed_players: failed,
    blame_state: null,
    ref: ref(id),
    ...extra,
  };
}

/** Wave (5 failures), Froth (6, with one outside clusters), clean Bite, a dispel mechanic, two damage sources. */
function pull(): PullTimelineData {
  return {
    pull_key: "T:1",
    ref: `${R}:pull`,
    duration_ms: 100_000,
    cutoff_ms: null,
    phases: [],
    deaths: [],
    mechanics: [
      cluster("wave", 1, 10_000, ["Ann", "Bob", "Cid"]),
      cluster("wave", 2, 40_000, ["Ann", "Bob"]),
      cluster("wave", 3, 70_000, []),
      cluster("froth", 1, 20_000, ["Ann", "Bob", "Cid", "Dee", "Eve"]),
      cluster("bite", 1, 30_000, []),
      cluster("infection", 1, 50_000, [], { hits: 4 }),
      cluster("pulse", 1, 15_000, [], { hits: 20 }),
      cluster("burst", 1, 25_000, [], { hits: 5 }),
    ],
    cooldowns: [],
    windows: [],
    burns: [],
    failures: [
      { t_ms: 80_000, mechanic_id: "froth", player: "Eve", target: null, ref: ref("froth"), failure: 1, event_ref: "ev:A:1:event:80" },
      { t_ms: 90_000, mechanic_id: "fangs", player: null, target: "Tank", ref: ref("fangs"), failure: 1, event_ref: "ev:A:1:event:90" },
    ],
    dispels: [
      { event_ref: `${R}:event:101`, t_ms: 52_000, applied_ms: 50_000, aura_id: 77, aura: "Infection", player: "Ann", dispeller: "Hal", spell_id: 1, spell: "Purify" },
      { event_ref: `${R}:event:102`, t_ms: 55_000, applied_ms: 50_000, aura_id: 77, aura: "Infection", player: "Bob", dispeller: "Hal", spell_id: 1, spell: "Purify" },
      { event_ref: `${R}:event:103`, t_ms: 60_000, applied_ms: 50_000, aura_id: 77, aura: "Infection", player: "Cid", dispeller: "Ivy", spell_id: 2, spell: "Cleanse" },
      { event_ref: `${R}:event:104`, t_ms: 61_000, applied_ms: null, aura_id: 77, aura: "Infection", player: "Dee", dispeller: "Ivy", spell_id: 2, spell: "Cleanse" },
      { event_ref: `${R}:event:105`, t_ms: 62_000, applied_ms: 61_000, aura_id: 99, aura: "Other", player: "Eve", dispeller: "Ivy", spell_id: 2, spell: "Cleanse" },
    ],
    damage_taken_per_s: [],
    tank_holds: [], taunts: [], healing_per_s: [],
  };
}

const KINDS: Record<string, string> = {
  wave: "avoidable",
  froth: "avoidable",
  bite: "avoidable",
  infection: "dispel",
  pulse: "unavoidable",
  burst: "unavoidable",
  fangs: "debuff",
};
const facts = (id: string): MechanicFacts => ({
  id,
  name: id === "fangs" ? "Dripping Fangs" : id.charAt(0).toUpperCase() + id.slice(1),
  description: null,
  failureSummary: null,
  abilityIds: id === "infection" ? [77] : [],
  iconAbilityId: null,
  kind: KINDS[id] ?? null,
  severity: null,
});

const options = { open: true, sourcesOpen: false, durationMs: 100_000, bins: 100 };

describe("layoutMechanics, folded", () => {
  const model = buildTimeline(pull());
  const layout = layoutMechanics(model, facts, { ...options, open: false });

  it("is one strip, counting every failure", () => {
    expect(layout.height).toBe(H_MECH_STRIP);
    // Wave 5, Froth 5 + 1 outside clusters, Fangs 1 outside clusters.
    expect(layout.failures).toBe(12);
  });

  it("ticks each failing cluster and each failure outside clusters, in time order", () => {
    expect(layout.ticks.map((m) => [m.mechanicId, m.tMs])).toEqual([
      ["wave", 10_000],
      ["froth", 20_000],
      ["wave", 40_000],
      ["froth", 80_000],
      ["fangs", 90_000],
    ]);
  });

  it("draws the tick taller the more players failed, within its bounds", () => {
    const [wave1, froth1, wave2, loose] = layout.ticks;
    expect(tickHeight(wave2!)).toBeLessThan(tickHeight(wave1!));
    expect(tickHeight(wave1!)).toBeLessThan(tickHeight(froth1!));
    expect(tickHeight(loose!)).toBe(TICK_MIN);
    const many = { ...wave1!, failedPlayers: Array.from({ length: 30 }, (_, i) => `P${i}`) };
    expect(tickHeight(many)).toBe(TICK_MAX);
  });

  it("spreads every cluster's hits over the activity strip", () => {
    const total = layout.activity.counts.reduce((a, b) => a + b, 0);
    expect(total).toBeCloseTo(model.rows.reduce((s, r) => s + r.marks.reduce((x, m) => x + m.hits, 0), 0));
    expect(layout.activity.peak).toBeGreaterThan(0);
  });
});

describe("layoutMechanics, open", () => {
  const layout = layoutMechanics(buildTimeline(pull()), facts, options);

  it("puts the failing mechanics first, most failures first, under the strip", () => {
    expect(layout.failing.map((r) => [r.row.mechanicId, r.row.failures, r.top])).toEqual([
      ["froth", 6, H_MECH_STRIP],
      ["wave", 5, H_MECH_STRIP + H_MECH_ROW],
      ["fangs", 1, H_MECH_STRIP + 2 * H_MECH_ROW],
    ]);
  });

  it("names who failed most on each", () => {
    const [froth, wave, fangs] = layout.failing;
    expect(froth!.most).toBe("Eve 2, Ann 1, Bob 1");
    expect(wave!.most).toBe("Ann 2, Bob 2, Cid 1");
    // Charged to no one: no "Most" line.
    expect(fangs!.most).toBe("");
  });

  it("badges each failing cluster with its count, and places failures outside clusters at their time", () => {
    const [froth, wave, fangs] = layout.failing;
    expect(wave!.badges.map((m) => [m.tMs, m.failures])).toEqual([
      [10_000, 3],
      [40_000, 2],
    ]);
    expect(froth!.badges.map((m) => [m.tMs, m.loose])).toEqual([
      [20_000, null],
      [80_000, { player: "Eve", target: null }],
    ]);
    expect(fangs!.badges[0]!.loose).toEqual({ player: null, target: "Tank" });
    // A mechanic with only failures outside clusters is named from its ID in the marker (the label uses the facts).
    expect(fangs!.badges[0]!.label).toBe("Fangs, 1:30.0, 1 failure on Tank");
    expect(froth!.badges[1]!.label).toBe("Froth, 1:20.0, 1 failure by Eve");
  });

  it("draws a dispel mechanic's debuffs from landing to dispel, stacked, with the median wait", () => {
    expect(layout.dispel).toHaveLength(1);
    const d = layout.dispel[0]!;
    expect(d.row.mechanicId).toBe("infection");
    expect(d.top).toBe(H_MECH_STRIP + 3 * H_MECH_ROW);
    // Aura 99 belongs to no dispel mechanic.
    expect(d.lines.map((l) => [l.startMs, l.endMs, l.row])).toEqual([
      [50_000, 52_000, 0],
      [50_000, 55_000, 1],
      [50_000, 60_000, 2],
      [61_000, 61_000, 0],
    ]);
    // Waits of 2, 5 and 10 s; the dispel whose application wasn't found has none.
    expect(d.medianMs).toBe(5_000);
    expect(dispelText(d)).toBe("4 dispelled · median 5.0 s");
    expect(d.lines[0]!.text).toBe("Infection on Ann for 2.0 s, removed by Hal (Purify)");
    expect(d.height).toBe(dispelRowHeight(3));
  });

  it("names the mechanics with no failures on one line", () => {
    expect(layout.clean).toEqual({ top: layout.dispel[0]!.top + layout.dispel[0]!.height, names: ["Bite"] });
  });

  it("folds the damage sources by default, and lists them by hits when open", () => {
    expect(layout.sources!.top).toBe(layout.clean!.top + H_MECH_LINE);
    expect(layout.height).toBe(layout.sources!.top + H_MECH_LINE);
    const open = layoutMechanics(buildTimeline(pull()), facts, { ...options, sourcesOpen: true });
    expect(open.sources!.rows.map((s) => [s.row.mechanicId, s.hits])).toEqual([
      ["pulse", 20],
      ["burst", 5],
    ]);
    expect(open.height).toBe(layout.height + 2 * H_MECH_SOURCE);
  });

  it("without the facts, puts every mechanic without failures on the clean line", () => {
    const bare = layoutMechanics(buildTimeline(pull()), undefined, options);
    expect(bare.dispel).toEqual([]);
    expect(bare.sources).toBeNull();
    expect(bare.clean!.names).toEqual(["Bite", "Burst", "Infection", "Pulse"]);
  });
});

describe("helpers", () => {
  it("takes the median of odd and even lists, null of none", () => {
    expect(median([3, 1, 2])).toBe(2);
    expect(median([4, 1, 3, 2])).toBe(2.5);
    expect(median([])).toBeNull();
  });

  it("counts a player once per cluster in the Most line, at most three", () => {
    const model = buildTimeline(pull());
    const wave = model.rows.find((r) => r.mechanicId === "wave")!;
    expect(mostLine(wave, 1)).toBe("Ann 2");
  });

  it("gives a dispel row at least a mechanic row's height, and room for its sub-rows", () => {
    expect(dispelRowHeight(1)).toBe(H_MECH_ROW);
    expect(dispelRowHeight(MAX_DISPEL_ROWS + 4)).toBe((MAX_DISPEL_ROWS + 4) * DISPEL_PITCH + 2 * DISPEL_PAD);
  });
});
