import { describe, expect, it } from "vitest";

import { death, pullDeaths } from "@/components/deaths/fixtures";
import type { DeathData } from "@/components/deaths/queries";
import type { PullMechanicsData } from "@/components/mechanics/queries";
import type { StoryData } from "@/components/summary/queries";

import { chosenKeyMoment, keyMoments, MOST_KEY_MOMENTS, stepKeyMoment } from "./key-moments";
import type { PullTimelineData } from "./marks";

type Reason = "killed" | "raid" | "job" | "repeat" | null;

const say = (refs: string[], ...times: number[]) => ({
  parts: [{ text: "Said.", kind: "text" }, ...times.map((t_ms) => ({ text: "then", kind: "time", t_ms }))],
  refs,
});
const step = (t_ms: number, group: string, subject: { kind: string; id?: string }, refs: string[], ...times: number[]) => ({
  t_ms,
  group,
  subject: { id: null, ...subject },
  sentences: [say(refs, ...times)],
});
const story = (...steps: ReturnType<typeof step>[]) => ({ steps, changes: [], sure: true }) as unknown as StoryData;

const time = (n: number, t_ms: number, reason: Reason, over = {}) => ({
  n,
  ref: `ev:A:1:event:${t_ms}`,
  t_ms,
  end_ms: t_ms + 1000,
  after_wipe: false,
  outcome: "failed",
  players: [{ actor_id: 1, failures: 1, failures_after_wipe: 0, reason }],
  ...over,
});
const mechanics = (byId: Record<string, ReturnType<typeof time>[]>, after = 0) =>
  ({
    counts: { after_wipe: after },
    mechanics: Object.entries(byId).map(([mechanic_id, occurrences]) => ({ mechanic_id, name: mechanic_id, occurrences })),
  }) as unknown as PullMechanicsData;

const timeline = (over = {}) => ({ mechanics: [], failures: [], windows: [], deaths: [], ...over }) as unknown as PullTimelineData;
const ids = (k: ReturnType<typeof keyMoments>) => k.moments.map((m) => m.id);
const ref = (n: number) => `ev:A:1:death:${n}`;
/** Deaths far enough apart, or to other killers, never fold. */
const lone = (n: number, over: Partial<DeathData> = {}) => death(n, over);

describe("keyMoments", () => {
  it("is the steps, the deaths and the failures that stand out, in time order", () => {
    const got = keyMoments({
      timeline: timeline(),
      story: story(step(15_000, "before", { kind: "window", id: "imbibe" }, ["ev:A:1:win:imbibe:2"])),
      deaths: pullDeaths([lone(1), lone(2)]),
      mechanics: mechanics({ waves: [time(1, 12_000, "repeat"), time(2, 13_000, null)] }),
    });
    expect(ids(got)).toEqual([`death:${ref(1)}`, "failure:waves:1", "step:1", `death:${ref(2)}`]);
    expect(got.left).toEqual({ deaths: 0, failures: 0 });
  });

  it("leaves out what came after the pull was decided, and counts it", () => {
    const got = keyMoments({
      timeline: timeline(),
      deaths: pullDeaths([lone(1), lone(2, { verdict: null, group: "after" })]),
      mechanics: mechanics({ waves: [time(1, 30_000, null, { after_wipe: true })] }, 4),
    });
    expect(ids(got)).toEqual([`death:${ref(1)}`]);
    expect(got.after).toEqual({ deaths: 1, failures: 4 });
  });

  it("keeps every step when more than twelve qualify, and counts the rest by page", () => {
    const steps = [1, 2, 3, 4, 5].map((n) => step(n * 1000, "followed", { kind: "deaths" }, [ref(1), ref(2)]));
    const got = keyMoments({
      timeline: timeline(),
      story: story(...steps),
      // The steps tell of deaths 1 and 2; no step tells of the third.
      deaths: pullDeaths([lone(1), lone(2), lone(3)]),
      mechanics: mechanics({
        often: [1, 2, 3, 4, 5, 6].map((n) => time(n, n * 10_000, "repeat")),
        deadly: [time(1, 5_000, "killed"), time(2, 25_000, "raid")],
      }),
    });
    expect(got.moments).toHaveLength(MOST_KEY_MOMENTS);
    expect(got.moments.filter((m) => m.kind === "step")).toHaveLength(5);
    expect(ids(got)).toEqual(expect.arrayContaining([`death:${ref(3)}`, "failure:deadly:1", "failure:deadly:2", `death:${ref(1)}`]));
    expect(got.left).toEqual({ deaths: 0, failures: 4 });
  });

  it("gives each mechanic a place before any gets its second", () => {
    const got = keyMoments({
      timeline: timeline(),
      deaths: pullDeaths([]),
      mechanics: mechanics({
        first: Array.from({ length: 12 }, (_, i) => time(i + 1, i * 2000, "repeat")),
        second: [time(1, 99_000, "repeat")],
      }),
    });
    expect(ids(got)).toContain("failure:second:1");
    expect(got.left.failures).toBe(1);
  });

  it("folds deaths by the served limit, and says a step's own death once", () => {
    const got = keyMoments({
      timeline: timeline(),
      story: story(step(50_000, "before", { kind: "deaths" }, [ref(5)])),
      deaths: pullDeaths([lone(1), lone(2, { t_ms: 11_000 }), lone(3, { t_ms: 12_000 }), lone(5)]),
    });
    expect(got.moments.map((m) => (m.kind === "failure" ? [] : m.deaths.map((d) => d.ref)))).toEqual([[ref(1), ref(2)], [ref(3)], [ref(5)]]);
    expect(got.moments[2]!.kind).toBe("step");
  });

  it("doesn't repeat the failure the cause's step tells of", () => {
    const cause = step(20_500, "cause", { kind: "mechanic", id: "malignance" }, ["ev:A:1:event:9"], 20_500);
    const got = keyMoments({
      timeline: timeline(),
      story: story(cause),
      mechanics: mechanics({ malignance: [time(1, 20_000, "killed"), time(2, 60_000, "raid")], other: [time(1, 20_000, "raid")] }),
    });
    expect(ids(got)).toEqual(["failure:other:1", "step:1", "failure:malignance:2"]);
  });

  it("places a failure and a cause at the timeline's own record, for its spot on the floor", () => {
    const mech = "ev:A:1:mech:bolt";
    const got = keyMoments({
      timeline: timeline({
        mechanics: [
          { mechanic_id: "waves", ref: "ev:A:1:mech:waves", cluster: 3, t_ms: 5_000, failures: 0 },
          { mechanic_id: "waves", ref: "ev:A:1:mech:waves", cluster: 4, t_ms: 5_400, failures: 2 },
        ],
        failures: [
          { mechanic_id: "bolt", ref: mech, failure: 1, t_ms: 8_000, event_ref: "ev:A:1:event:80" },
          { mechanic_id: "bolt", ref: mech, failure: 2, t_ms: 30_000, event_ref: "ev:A:1:event:300" },
        ],
      }),
      story: story(step(30_000, "cause", { kind: "mechanic", id: "bolt" }, ["ev:A:1:event:300"], 30_000)),
      mechanics: mechanics({ waves: [time(1, 5_000, "repeat")], bolt: [time(1, 7_200, "raid")], lost: [time(1, 9_000, "raid")] }),
    });
    expect(got.moments.map(({ tMs, ref: r, cluster, failure }) => [tMs, r, cluster ?? failure])).toEqual([
      [5_400, "ev:A:1:mech:waves", 4],
      [8_000, mech, 1],
      [9_000, "ev:A:1:event:9000", undefined],
      [30_000, mech, 2],
    ]);
  });
});

describe("the chosen key moment", () => {
  const { moments } = keyMoments({
    timeline: timeline(),
    story: story(
      step(30_000, "end", { kind: "deaths" }, [ref(1), ref(3)]),
      step(40_000, "closest", { kind: "moment" }, []),
    ),
    deaths: pullDeaths([lone(1), lone(2, { t_ms: 10_100 }), lone(3)]),
  });
  const at = (r: string | null) => ({ ref: r, cluster: null, failure: null });
  const [folded, end, third, noRecord] = moments;

  it("is the row pressed while its record is selected, and else the one with that record", () => {
    expect(moments.map((m) => m.id)).toEqual([`death:${ref(1)}`, "step:1", `death:${ref(3)}`, "step:2"]);
    expect(chosenKeyMoment(moments, at(ref(3)), 30_000, end!)).toBe(end);
    expect(chosenKeyMoment(moments, at(ref(3)), 30_000, third!)).toBe(third);
    expect(chosenKeyMoment(moments, at(ref(1)), 10_000, end!)).toBe(folded);
    expect(chosenKeyMoment(moments, at("ev:A:1:pull"), null, end!)).toBeNull();
  });

  it("finds a death folded into a row, and a step with no record only when it was pressed", () => {
    expect(chosenKeyMoment(moments, at(ref(2)), 10_100, null)).toBe(folded);
    expect(chosenKeyMoment(moments, at(null), null, null)).toBeNull();
    expect(chosenKeyMoment(moments, at(null), null, noRecord!)).toBe(noRecord);
  });

  it("steps through moments that share a time, and by time from anywhere else", () => {
    expect(stepKeyMoment(moments, end!, 30_000, 1)).toBe(third);
    expect(stepKeyMoment(moments, third!, 30_000, -1)).toBe(end);
    expect(stepKeyMoment(moments, noRecord!, 40_000, 1)).toBeNull();
    expect(stepKeyMoment(moments, folded!, 35_000, 1)).toBe(noRecord);
    expect(stepKeyMoment(moments, null, 0, 1)).toBe(folded);
  });
});
