import { describe, expect, it } from "vitest";

import { parsePullPath } from "@/lib/pull-route";

import { timelineModel } from "./marker-build";
import type { TimelineModel } from "./markers";
import type { PullTimelineData } from "./queries";
import { parseVisit, presetForRecord, visitParams, visitSearch, visitView } from "./visit";

const parse = (search: string) => parseVisit(new URLSearchParams(search));

describe("the address", () => {
  it("names a preset and the tab the reader came from", () => {
    expect(parse("preset=survival&from=throughput&t=1-2")).toEqual({ preset: "survival", from: "throughput" });
    expect(parse("preset=damage")).toEqual({ preset: "damage", from: null });
  });

  it("is no visit without a preset that has a name, and has no way back to a tab that doesn't exist or is Replay", () => {
    for (const search of ["", "from=deaths", "preset=", "preset=custom", "preset=Survival", "preset=toString"]) {
      expect(parse(search), search).toBeNull();
    }
    for (const from of ["replay", "nowhere", ""]) expect(parse(`preset=survival&from=${from}`)?.from, from).toBeNull();
  });

  it("round-trips, follows another preset and ends without touching the rest", () => {
    const link = new URLSearchParams({ t: "1-900", ref: "r", ...visitParams({ preset: "survival", from: "deaths" }) });
    expect(parseVisit(link)).toEqual({ preset: "survival", from: "deaths" });
    expect(visitSearch(link, "damage")).toBe("t=1-900&ref=r&preset=damage&from=deaths");
    expect(visitSearch(link, null)).toBe("t=1-900&ref=r");
    expect(visitParams({ preset: "mechanics", from: null })).toEqual({ preset: "mechanics" });
    expect(parsePullPath("/r/A/p/1/replay")?.tab).toBe("replay");
  });
});

describe("the preset for a record", () => {
  const model = (group: string) =>
    ({ ordered: [{ id: "x", ref: "r", tMs: 0, lane: "cooldown", group }] }) as unknown as TimelineModel;

  it("is the first that draws the record's channel", () => {
    const of = Object.fromEntries(
      ["raid", "external", "rez", "band", "buff", "offensive", "utility", "personal"].map((g) => [g, presetForRecord(model(g), "r")]),
    );
    expect(of).toEqual({
      raid: "survival",
      external: "survival",
      rez: "survival",
      band: "damage",
      buff: "damage",
      offensive: "damage",
      utility: "everything",
      personal: "survival",
    });
    const lane = (name: string) =>
      presetForRecord({ ordered: [{ id: "x", ref: "r", tMs: 0, lane: name }] } as unknown as TimelineModel, "r");
    expect([lane("mechanic"), lane("death"), lane("dispel"), lane("window"), lane("burn")]).toEqual([
      "mechanics",
      "survival",
      "mechanics",
      "survival",
      "damage",
    ]);
  });

  it("is Survival for what has no marker", () => {
    expect(presetForRecord({ ordered: [] }, "ev:A:1:event:4")).toBe("survival");
    expect(presetForRecord({ ordered: [] }, null)).toBe("survival");
  });
});

describe("the view a link opens on", () => {
  it("is 40 s with the window in its middle, held inside the pull", () => {
    const at = (startMs: number, endMs: number, durationMs = 400_000) => visitView({ startMs, endMs }, durationMs);
    expect(at(195_000, 205_000)).toEqual({ zoom: 10, startMs: 180_000 });
    expect(at(0, 10_000).startMs).toBe(0);
    expect(at(395_000, 400_000).startMs).toBe(360_000);
    expect(at(5_000, 15_000, 30_000)).toEqual({ zoom: 1, startMs: 0 });
  });
});

it("a response's model is built once", () => {
  const data = {
    duration_ms: 1000, deaths: [], mechanics: [], cooldowns: [], windows: [], burns: [], failures: [], dispels: [],
    damage_taken_per_s: [], tank_holds: [], taunts: [], healing_per_s: [], phases: [], cutoff_ms: null,
  } as unknown as PullTimelineData;
  expect(timelineModel(data)).toBe(timelineModel(data));
  expect(timelineModel({ ...data })).not.toBe(timelineModel(data));
});
