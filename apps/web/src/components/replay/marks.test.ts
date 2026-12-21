import { describe, expect, it } from "vitest";

import {
  activeMarks,
  buildMarks,
  buildMoments,
  castRadius,
  currentMoment,
  momentMatches,
  stepMoment,
  unplacedHits,
  type PullTimelineData,
} from "./marks";

const place = (x: number, y: number) => ({ x, y, uimap_id: 1, sample_age_ms: 0 });

const timeline = {
  ref: "pull:X:1",
  pull_key: "X:1",
  duration_ms: 60_000,
  cutoff_ms: null,
  phases: [],
  cooldowns: [],
  windows: [],
  burns: [],
  dispels: [],
  damage_taken_per_s: [],
  healing_per_s: [],
  mechanics: [
    {
      ref: "mech:X:1:wave",
      mechanic_id: "wave",
      name: "Wave",
      cluster: 1,
      t_ms: 10_000,
      end_ms: 10_500,
      hits: 3,
      failures: 2,
      failed_players: ["Ann", "Bo"],
      blame_state: null,
      place: place(1, 1),
      failed_hits: [
        { event_ref: "e1", t_ms: 10_000, target: "Ann", player: "Ann", place: place(1, 1), distance_yd: 2.4, blamed_place: null },
        { event_ref: "e2", t_ms: 10_200, target: "Bo", player: "Bo", place: null, distance_yd: null, blamed_place: null },
      ],
    },
    {
      ref: "mech:X:1:wave",
      mechanic_id: "wave",
      name: "Wave",
      cluster: 2,
      t_ms: 30_000,
      end_ms: 30_000,
      hits: 1,
      failures: 0,
      failed_players: [],
      blame_state: null,
      place: null,
    },
  ],
  failures: [
    { ref: "mech:X:1:kick", mechanic_id: "kick", player: null, target: null, t_ms: 20_000, failure: 1, event_ref: "ev:X:1:event:20", place: place(5, 5) },
    { ref: "mech:X:1:stack", mechanic_id: "stack", player: "Cy", target: "Cy", t_ms: 25_000, failure: 1, event_ref: "ev:X:1:event:25", place: null },
  ],
  deaths: [{ ref: "death:X:1:1", name: "Bo", t_ms: 40_000, after_cutoff: false, personals_ready: [], place: place(2, 2) }],
} as unknown as PullTimelineData;

const names = (id: string) => ({ kick: "Kick Me", stack: "Stacks" })[id] ?? id;

describe("buildMarks", () => {
  const marks = buildMarks(timeline, names);
  it("marks each failed hit in red and drops the first hit it repeats", () => {
    expect(marks.map((m) => [m.kind, m.tMs])).toEqual([
      ["failure", 10_000],
      ["failure", 10_200],
      ["cast", 20_000],
      ["hit", 30_000],
      ["death", 40_000],
    ]);
    expect(marks[0]).toMatchObject({ ref: "mech:X:1:wave", cluster: 1, distanceYd: 2.4, target: "Ann" });
  });
  it("draws a ring only for placed failures, which are enemy casts", () => {
    expect(marks.find((m) => m.kind === "cast")).toMatchObject({ label: "Kick Me", place: place(5, 5), failure: 1 });
    expect(marks.some((m) => m.ref === "mech:X:1:stack")).toBe(false);
  });
});

describe("activeMarks", () => {
  const marks = buildMarks(timeline, names);
  const times = marks.map((m) => m.tMs);
  it("keeps a mark for its lifetime, fading", () => {
    expect(activeMarks(marks, times, 9_999)).toEqual([]);
    const at = activeMarks(marks, times, 11_500);
    expect(at.map((a) => a.mark.tMs)).toEqual([10_000, 10_200]);
    expect(at[0]!.opacity).toBeCloseTo(0.5);
    expect(activeMarks(marks, times, 13_000).map((a) => a.mark.tMs)).toEqual([10_200]);
    expect(activeMarks(marks, times, 13_200)).toEqual([]);
  });
  it("keeps a death for 4 s and a cast for 2.5 s", () => {
    expect(activeMarks(marks, times, 43_999).map((a) => a.mark.kind)).toEqual(["death"]);
    expect(activeMarks(marks, times, 22_499).map((a) => a.mark.kind)).toEqual(["cast"]);
    expect(activeMarks(marks, times, 22_500)).toEqual([]);
  });
  it("doesn't fade under reduced motion", () => {
    expect(activeMarks(marks, times, 11_500, true)[0]!.opacity).toBe(1);
  });
  it("counts the hits that couldn't be placed", () => {
    expect(unplacedHits(activeMarks(marks, times, 10_300))).toBe(1);
    expect(unplacedHits(activeMarks(marks, times, 30_000))).toBe(1);
    expect(unplacedHits(activeMarks(marks, times, 40_000))).toBe(0);
  });
  it("grows a cast ring unless motion is reduced", () => {
    expect(castRadius(0, 20)).toBe(20);
    expect(castRadius(1250, 20)).toBe(30);
    expect(castRadius(1250, 20, true)).toBe(20);
  });
});

describe("moments", () => {
  const moments = buildMoments(timeline, [{ id: "f1", claim: "Bo keeps dying", refs: ["nope", "death:X:1:1"] }], names);
  it("lists failures, enemy casts, deaths and findings in time order", () => {
    expect(moments.map((m) => [m.kind, m.tMs, m.title])).toEqual([
      ["failure", 10_000, "Wave"],
      ["cast", 20_000, "Kick Me"],
      ["failure", 25_000, "Stacks"],
      ["death", 40_000, "Bo"],
      ["finding", 40_000, "Bo keeps dying"],
    ]);
    expect(moments[0]!.sub).toBe("Ann, Bo · 2.4 yd");
  });
  it("filters, counting an enemy cast as a failure too", () => {
    expect(moments.filter((m) => momentMatches(m, "failures")).length).toBe(3);
    expect(moments.filter((m) => momentMatches(m, "casts")).length).toBe(1);
    expect(moments.filter((m) => momentMatches(m, "findings")).length).toBe(1);
  });
  it("steps to the next and previous moment", () => {
    expect(stepMoment(moments, 10_000, 1)?.tMs).toBe(20_000);
    expect(stepMoment(moments, 20_000, -1)?.tMs).toBe(10_000);
    expect(stepMoment(moments, 10_000, -1)).toBeNull();
    expect(stepMoment(moments, 40_000, 1)).toBeNull();
    expect(currentMoment(moments, 24_000)?.tMs).toBe(20_000);
    expect(currentMoment(moments, 5_000)).toBeNull();
  });
});
