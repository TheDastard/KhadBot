import { describe, expect, it } from "vitest";

import {
  chartSpan,
  cleanOnKill,
  markGroups,
  nightCount,
  otherPulls,
  playerFailures,
  quotedHealth,
  recordAt,
  refsOnlyAbove,
  stepParts,
} from "./logic";
import type { BossMechanicsData, HealthData, StoryData, StoryPart, StoryStep } from "./queries";

const step = (t_ms: number, group: StoryStep["group"], refs: string[] = [], parts: StoryPart[] = []): StoryStep => ({
  t_ms,
  group,
  subject: { kind: "moment", id: null },
  sentences: [{ parts, refs }],
});

describe("stepParts", () => {
  it("parts the steps after the cause, numbered through", () => {
    const parts = stepParts([step(1, "followed"), step(2, "cause"), step(3, "end")]);
    expect(parts.map((p) => [p.title, p.steps.map((s) => s.n)])).toEqual([
      ["What started it", [1, 2]],
      ["What followed", [3]],
    ]);
  });

  it("claims no start without a cause", () => {
    expect(stepParts([step(1, "before"), step(2, "end")]).map((p) => p.title)).toEqual([null]);
    expect(stepParts([])).toEqual([]);
  });
});

it("keeps the refs no step shows", () => {
  const story = {
    verdict: { parts: [], refs: ["a", "b"] },
    detail: [{ parts: [], refs: ["c"] }],
    steps: [step(1, "cause", ["b"])],
  } as unknown as StoryData;
  expect(refsOnlyAbove(story)).toEqual(["a", "c"]);
});

it("opens a time on the death it names, else on the sentence's only record", () => {
  const part: StoryPart = { text: "0:05.0", kind: "time", t_ms: 5000 };
  const deaths = [{ ref: "ev:A:1:death:2", t_ms: 5000 }];
  expect(recordAt(part, ["ev:A:1:death:1", "ev:A:1:death:2"], deaths)).toBe("ev:A:1:death:2");
  expect(recordAt({ ...part, t_ms: 1 }, ["ev:A:1:event:9"], deaths)).toBe("ev:A:1:event:9");
  expect(recordAt({ ...part, t_ms: 1 }, ["ev:A:1:event:9", "ev:A:1:event:10"], deaths)).toBeNull();
  expect(recordAt({ ...part, t_ms: 1 }, ["ev:A:1:pull"], deaths)).toBeNull();
});

type Pulls = Parameters<typeof otherPulls>[0];
const pull = (fight: number, boss_pct: number | null, over: object = {}) =>
  ({ fight, boss_pct, outcome: "wipe", cause: { basis: "cause" }, ...over }) as unknown as Pulls[number];

describe("otherPulls", () => {
  const reset = pull(3, 1, { cause: { basis: "short" } });
  const pulls = [pull(1, 40), pull(2, 20), reset, pull(4, 60), pull(5, 0, { outcome: "kill" })];

  it("skips a reset for last and best, and a kill for best", () => {
    const { last, best } = otherPulls(pulls, 4);
    expect([last?.fight, best?.fight]).toEqual([2, 2]);
  });

  it("has no last for the first pull, and can be the best itself", () => {
    expect(otherPulls(pulls, 1).last).toBeNull();
    expect(otherPulls(pulls, 2).best?.fight).toBe(2);
  });
});

const occurrence = (fight: number, outcome: string, players: { actor_id: number; failures: number }[] = []) => ({
  fight,
  outcome,
  players,
});
const night = {
  pulls: [
    { fight: 1, outcome: "wipe", state: "ready" },
    { fight: 2, outcome: "wipe", state: "stale" },
    { fight: 3, outcome: "kill", state: "ready" },
  ],
  mechanics: [
    { mechanic_id: "a", wipes_failed: 1, occurrences: [occurrence(3, "clean"), occurrence(1, "failed", [{ actor_id: 7, failures: 2 }])] },
    { mechanic_id: "b", wipes_failed: 1, occurrences: [occurrence(3, "failed")] },
    { mechanic_id: "c", wipes_failed: 0, occurrences: [occurrence(1, "failed", [{ actor_id: 7, failures: 0 }])] },
  ],
} as unknown as BossMechanicsData;

describe("over the night", () => {
  it("counts only the wipes worked out, and says how many aren't", () => {
    expect(nightCount(night, "a")).toEqual({ id: "a", wipes: 1, of: 1, uncounted: 1 });
    expect(nightCount(night, "c")).toBeNull();
    expect(nightCount(undefined, "a")).toBeNull();
  });

  it("lists what went wrong on a wipe and not on the kill", () => {
    expect(cleanOnKill(night, 3).map((m) => m.id)).toEqual(["a"]);
    // A pull the night data leaves out isn't a clean one.
    expect(cleanOnKill(night, 2)).toEqual([]);
  });

  it("counts a player's failures on one pull, or says it can't", () => {
    expect(playerFailures(night, 1, 7)).toBe(2);
    expect(playerFailures(night, 1, 8)).toBe(0);
    expect(playerFailures(night, 2, 7)).toBeNull();
    expect(playerFailures({ ...night, mechanics: [] }, 1, 7)).toBeNull();
  });
});

describe("the chart", () => {
  it("covers a wipe from before its first step to the end, a kill around its calls, else the whole pull", () => {
    expect(chartSpan([{ t_ms: 95_400 }, { t_ms: 90_000 }], 120_100, false)).toEqual({ startMs: 80_000, endMs: 120_100 });
    expect(chartSpan([{ t_ms: 60_000 }], 390_000, true)).toEqual({ startMs: 50_000, endMs: 70_000 });
    expect(chartSpan([{ t_ms: 4_000 }], 6_000, true)).toEqual({ startMs: 0, endMs: 6_000 });
    expect(chartSpan([], 6_000, true)).toEqual({ startMs: 0, endMs: 6_000 });
  });

  it("marks only a quoted health that is the line's own figure", () => {
    const health = { avg_pct: [100, 80, null], alive: [2, 2, 2], players: 2 } as unknown as HealthData;
    const part = (t_ms: number, value: number): StoryPart => ({ text: "", kind: "health", t_ms, value });
    expect(quotedHealth([step(0, "cause", [], [part(1000, 80), part(0, 55)])], health)).toEqual([{ second: 1, pct: 80 }]);
  });

  it("labels steps too close to tell apart together", () => {
    const steps = [1, 2, 3, 4].map((n) => ({ n, t_ms: [0, 100, 105, 110][n - 1]! }));
    expect(markGroups(steps, (ms) => ms).map((g) => g.label)).toEqual(["1", "2 to 4"]);
    expect(markGroups(steps.slice(0, 3), (ms) => ms).map((g) => g.label)).toEqual(["1", "2, 3"]);
  });
});
