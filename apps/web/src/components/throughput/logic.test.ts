import { describe, expect, it } from "vitest";

import { answer, bigHit, pulse, R } from "./fixtures";
import { BAR_IS_THE_BUFF, BIG_HITS_SHOWN, bigHitGroups, laneNotes, lowest, peaksOf, sameSet, sameWindowPull, uncoveredCount, windowGroups, windowsTitle } from "./logic";

const numbers = (ws: readonly { occurrence: number }[]) => ws.map((w) => w.occurrence);

describe("the windows", () => {
  it("puts one that killed first, then those without enough up, and folds the covered and what came after the wipe", () => {
    const groups = windowGroups(answer.windows);
    expect([numbers(groups.first), numbers(groups.covered), numbers(groups.afterWipe)]).toEqual([[3, 2], [1], [4]]);
  });

  it("is named for the one window a boss has", () => {
    expect(windowsTitle(answer.windows)).toBe("Each Pulse");
    expect(windowsTitle([pulse(1), pulse(2, { name: "Rage" })])).toBe("Each damage window");
  });

  it("counts those without enough up before the wipe for the tab", () => {
    const windows = [{ t_ms: 1, covered: false }, { t_ms: 2, covered: true }, { t_ms: 9, covered: false }];
    expect(uncoveredCount({ windows, cutoff_ms: 5 })).toBe(1);
    expect(uncoveredCount({ windows, cutoff_ms: null })).toBe(2);
    expect(uncoveredCount(undefined)).toBe(0);
  });
});

describe("a burn window beside another pull's", () => {
  const set = (occurrence: number, unfinished: "split" | null = null) =>
    ({ burn_id: "adds", occurrence, unfinished }) as Parameters<typeof sameSet>[2];

  it("takes the same number, and none once a split set on either pull has shifted the numbers", () => {
    const whole = [set(1), set(2), set(3)];
    const halved = [set(1, "split"), set(2, "split"), set(3)];
    expect(sameSet(whole, whole, set(3))).toBe(whole[2]);
    expect(sameSet(halved, whole, halved[2]!)).toBeUndefined();
    expect(sameSet(whole, halved, set(3))).toBeUndefined();
    expect(sameSet(whole, [set(1), set(2), set(3, "split")], set(2))?.occurrence).toBe(2);
  });
});

describe("big hits", () => {
  const hits = Array.from({ length: BIG_HITS_SHOWN + 2 }, (_, i) => bigHit(i * 10_000, i % 2 ? 100 + i : 50 + i));

  it("lists the biggest in time order, folds the rest and marks them all, biggest first", () => {
    const { shown, folded } = bigHitGroups(hits);
    expect(shown).toHaveLength(BIG_HITS_SHOWN);
    expect(folded.map((h) => h.damage)).toEqual([50, 52]);
    expect(shown.map((h) => h.t_ms)).toEqual([...shown.map((h) => h.t_ms)].sort((a, b) => a - b));
    expect(peaksOf(hits)[0]).toEqual({ tMs: 70_000, label: "at 70000" });
  });
});

describe("laneNotes", () => {
  it("gives each cast its words, all it met, whose buff it joined and what the bar is", () => {
    const notes = laneNotes(answer);
    expect(notes[`${R}:cd:1:1`]).toEqual({
      text: "up for #1",
      up: true,
      more: ["Up for Pulse #1", "Bea cast it too. The log joins their buffs, so a window in the shared part counts for both.", BAR_IS_THE_BUFF],
    });
    expect(notes[`${R}:cd:1:2`]).toMatchObject({ text: "1.4 s into #2", up: false });
    // No bar without an end, and a cast between windows is a fact with nothing added.
    expect(notes[`${R}:cd:1:3`]).toEqual({ text: "between windows", up: false, more: ["Between windows"] });
    expect(laneNotes(undefined)).toEqual({});
  });

  it("says on one window's page what a cast was to that window", () => {
    expect(laneNotes(answer, `${R}:win:pulse:3`)[`${R}:cd:1:2`]!.text).toBe("ended 0.9 s before Pulse #3");
    expect(laneNotes(answer, `${R}:win:pulse:1`)[`${R}:cd:1:2`]!.text).toBe("1.4 s into #2");
  });
});

describe("one window's page", () => {
  it("lists the lowest five read in the second, and nobody dead before it or not read in it", () => {
    const p = (n: number, over = {}) => ({ actor_id: n, name: `P${n}`, pct: n, t_ms: 1_500, ref: null, dead: false, ...over });
    const players = [p(0, { dead: true, t_ms: null }), p(1, { dead: true }), p(2), p(3, { t_ms: 400 }), p(4), p(5), p(6), p(7), p(8, { pct: null })];
    const lows = { kind: "lows" as const, pull_key: "A:1", t_from_ms: 1_000, t_to_ms: 2_000, players };
    expect(lowest(lows).map((x) => x.actor_id)).toEqual([1, 2, 4, 5, 6]);
    expect(lowest(undefined)).toEqual([]);
  });

  it("compares with the kill, else the best wipe, never with itself", () => {
    const pull = (fight: number, outcome: string, boss_pct: number) => ({ fight, outcome, boss_pct, cause: null });
    const night = [pull(1, "wipe", 60), pull(2, "wipe", 20), pull(3, "kill", 0)] as unknown as Parameters<typeof sameWindowPull>[0];
    expect([1, 2, 3].map((f) => sameWindowPull(night, f)?.fight)).toEqual([3, 3, 2]);
    expect(sameWindowPull(night.slice(0, 2), 2)).toBeNull();
  });
});
