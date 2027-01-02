import { describe, expect, it } from "vitest";

import { H_PHASE, H_SERIES, H_TICKS } from "../rows/channel-layout";
import { buildTimeline } from "../marker-build";
import type { TimelineModel } from "../markers";
import type { PullTimelineData } from "../queries";
import { sliceHeight, sliceSpan, sliceView } from "./slice-layout";

const R = "ev:T:1";
const DURATION = 100_000;
const cast = (t_ms: number, spell_id: number, caster_role: "healer" | "damage"): PullTimelineData["cooldowns"][number] => ({
  t_ms, spell_id, spell: `Spell ${spell_id}`, caster: `P${spell_id}`, caster_role, category: "defensive", target: "raid",
  role: null, end_ms: null, recipient: null, ref: `${R}:cd:${spell_id}:${t_ms}`,
});
const data: PullTimelineData = {
  pull_key: "T:1", ref: `${R}:pull`, duration_ms: DURATION, cutoff_ms: null, phases: [],
  deaths: [{ t_ms: 45_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }],
  mechanics: [],
  cooldowns: [
    cast(10_000, 1, "healer"),
    cast(41_000, 2, "healer"),
    // Six within a second: more than the lane's four rows hold over the whole pull, room enough over ten seconds.
    ...[0, 1, 2, 3, 4, 5].map((i) => cast(42_000 + i * 170, 10 + i, "damage")),
  ],
  windows: [], burns: [], failures: [], dispels: [],
  damage_taken_per_s: Array.from({ length: 100 }, (_, i) => i), tank_holds: [], taunts: [], healing_per_s: Array.from({ length: 100 }, () => 5),
};
const ROWS = ["taken-vs-healing", "damage-windows", "healer-cooldowns", "raid-defensives"] as const;
const refs = (m: TimelineModel) => m.ordered.map((x) => x.tMs);

describe("sliceSpan", () => {
  it("is the whole pull without a span, and stays inside it", () => {
    expect(sliceSpan(DURATION)).toEqual({ startMs: 0, endMs: DURATION });
    expect(sliceSpan(DURATION, { startMs: -5_000, endMs: 20_000 })).toEqual({ startMs: 0, endMs: 20_000 });
    expect(sliceSpan(DURATION, { startMs: 95_000, endMs: 120_000 })).toEqual({ startMs: 95_000, endMs: DURATION });
    expect(sliceSpan(DURATION, { startMs: 150_000, endMs: 160_000 })).toEqual({ startMs: 0, endMs: DURATION });
  });
});

describe("sliceView", () => {
  const base = buildTimeline(data);

  it("draws the rows asked for, in order, leaving out one with nothing on this pull", () => {
    const { layout, zoom, model } = sliceView(base, DURATION, ROWS);
    expect(layout.rows.map((r) => r.id)).toEqual(["taken-vs-healing", "healer-cooldowns", "raid-defensives"]);
    expect(zoom).toBe(1);
    expect(model.healers).toHaveLength(2);
    expect(model.lanes["raid-defensives"].hidden).toBeGreaterThan(0);
  });

  it("over a span keeps only the markers that start in it, laid out for its own scale", () => {
    const { layout, zoom, model } = sliceView(base, DURATION, ROWS, { startMs: 40_000, endMs: 44_000 });
    expect(zoom).toBe(25);
    expect(refs(model).every((t) => t >= 40_000 && t <= 44_000)).toBe(true);
    expect(refs(model)).toHaveLength(7);
    expect(model.healers.map((l) => l.caster)).toEqual(["P2"]);
    expect(model.lanes["raid-defensives"].hidden).toBeLessThan(sliceView(base, DURATION, ROWS).model.lanes["raid-defensives"].hidden);
    expect(layout.rows.map((r) => r.id)).toContain("taken-vs-healing");
    // The pull's own model is untouched.
    expect(base.ordered).toHaveLength(9);
  });

  it("gives healers' casts back to Raid defensives when the slice has no lanes for them", () => {
    const { model } = sliceView(base, DURATION, ["raid-defensives"]);
    expect(model.healers).toEqual([]);
    expect(model.lanes["raid-defensives"].marks).toHaveLength(8);
  });

  it("with noted lanes, folds none over a span no healer cast in, and still knows the pull's healers", () => {
    const lanes = { notes: {}, focus: null };
    const { model, others, healersKnown } = sliceView(base, DURATION, ROWS, { startMs: 42_000, endMs: 44_000 }, lanes);
    expect([model.healers.length, others, healersKnown]).toEqual([6, [], true]);
    const none = buildTimeline({ ...data, cooldowns: data.cooldowns.map((c) => ({ ...c, caster_role: null })) });
    expect(sliceView(none, DURATION, ROWS, undefined, lanes).healersKnown).toBe(false);
  });

  it("with noted lanes, leaves what was ready at a window to the page", () => {
    const ready = [{ player: "P1", spell_id: 9, spell: "Spell 9" }] as unknown as PullTimelineData["windows"][number]["ready_unused"];
    const hit = { t_ms: 20_000, end_ms: 20_000, window_id: "w", name: "Pulse", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: ready, spent_before: [], ref: `${R}:win:w:1` };
    const pull = buildTimeline({ ...data, windows: [hit] });
    const [own] = sliceView(pull, DURATION, ROWS).model.windows;
    expect([own!.suffix, own!.label, own!.readyUnused.length]).toEqual(["· 1 ready", "Pulse 1, 0:20.0, missed, 1 ready", 1]);
    const { model } = sliceView(pull, DURATION, ROWS, undefined, { notes: {}, focus: null });
    const [said] = model.windows;
    expect([said!.suffix, said!.label, said!.readyUnused]).toEqual(["", "Pulse 1, 0:20.0, missed", []]);
    expect(model.ordered).toContain(said);
  });
});

describe("sliceHeight", () => {
  it("is the chart's own once it is known, and near it before", () => {
    const view = sliceView(buildTimeline(data), DURATION, ROWS);
    expect(sliceHeight(ROWS, view)).toBe(view.layout.total);
    expect(sliceHeight(["taken-vs-healing"], null)).toBe(H_PHASE + H_SERIES + H_TICKS);
    expect(sliceHeight(ROWS, null)).toBeGreaterThan(sliceHeight(["taken-vs-healing"], null));
  });
});
