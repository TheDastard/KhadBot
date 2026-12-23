import { describe, expect, it } from "vitest";

import { burnWindow, clusterWindow, timelineSpan } from "./spans";

describe("the span Open in timeline shows", () => {
  it("is a cluster's window, widened to 1 s about its middle when shorter", () => {
    expect(clusterWindow({ t_ms: 10_000, end_ms: 14_000 })).toEqual({ startMs: 10_000, endMs: 14_000 });
    expect(clusterWindow({ t_ms: 242_100, end_ms: 242_400 })).toEqual({ startMs: 241_750, endMs: 242_750 });
    expect(clusterWindow({ t_ms: 200, end_ms: 200 })).toEqual({ startMs: 0, endMs: 1_000 });
  });

  it("is a burn window's span, at most 30 s", () => {
    expect(burnWindow({ start_ms: 1_000, end_ms: 21_000 })).toEqual({ startMs: 1_000, endMs: 21_000 });
    expect(burnWindow({ start_ms: 1_000, end_ms: 61_000 })).toEqual({ startMs: 1_000, endMs: 31_000 });
  });

  it("is the record's own span at its own moment, else the 10 s around the moment", () => {
    const timeline = {
      mechanics: [
        { ref: "m", cluster: 1, t_ms: 20_000, end_ms: 24_000 },
        { ref: "m", cluster: 2, t_ms: 60_000, end_ms: 63_000 },
      ],
      burns: [{ ref: "b", start_ms: 40_000, end_ms: 52_000 }],
    } as unknown as Parameters<typeof timelineSpan>[2];
    const cluster = { ref: "m", cluster: 2, kind: "cluster", tMs: 60_000 } as const;
    expect(timelineSpan(60_000, cluster, timeline)).toEqual({ startMs: 60_000, endMs: 63_000 });
    expect(timelineSpan(60_500, cluster, timeline)).toEqual({ startMs: 55_500, endMs: 65_500 });
    expect(timelineSpan(40_000, { ref: "b", cluster: null, kind: "burn", tMs: 40_000 }, timeline)).toEqual({ startMs: 40_000, endMs: 52_000 });
    expect(timelineSpan(8_000, { ref: "d", cluster: null, kind: "death", tMs: 8_000 }, timeline)).toEqual({ startMs: 3_000, endMs: 13_000 });
    expect(timelineSpan(2_000, null, timeline)).toEqual({ startMs: 0, endMs: 10_000 });
  });
});
