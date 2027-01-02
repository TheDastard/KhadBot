// The Dispels channel's markers (marker-build.ts and its siblings): building, packing with tails, the cap, the arrow
// keys' order, the marker list and links.

import { describe, expect, it } from "vitest";

import { DEFAULT_ORDER } from "./channels";
import { buildTimeline, dispelText } from "./marker-build";
import { hiddenMarkers, linkedIds, visibleMarkers } from "./marker-links";
import { CAST_ICON_PX, dispelExtent, MAX_CAST_ROWS, msPerPx, zoomModel } from "./marker-packing";
import { channelOf } from "./markers";
import type { PullTimelineData } from "./queries";

const R = "ev:TEST:15";
type DispelIn = PullTimelineData["dispels"][number];

function dispel(over: Partial<DispelIn> & Pick<DispelIn, "t_ms">): DispelIn {
  return {
    event_ref: `${R}:event:${over.t_ms}`,
    applied_ms: over.t_ms - 2_000,
    aura_id: 9,
    aura: "Venom",
    player: "Aaa",
    dispeller: "Bbb",
    spell_id: 4987,
    spell: "Cleanse",
    ...over,
  };
}

function sample(dispels: DispelIn[]): PullTimelineData {
  return {
    pull_key: "TEST:15",
    ref: `${R}:pull`,
    duration_ms: 100_000,
    cutoff_ms: null,
    phases: [],
    deaths: [{ t_ms: 50_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }],
    mechanics: [],
    cooldowns: [],
    windows: [],
    burns: [],
    failures: [],
    dispels,
    damage_taken_per_s: [],
    tank_holds: [], taunts: [], healing_per_s: [],
  };
}

const view = { channels: DEFAULT_ORDER, offensiveByCaster: false, personalPlayers: [] };

describe("dispel markers", () => {
  it("builds each dispel with its tail back to the application, and names it", () => {
    const model = buildTimeline(sample([dispel({ t_ms: 40_000 }), dispel({ t_ms: 30_000, applied_ms: null })]));
    const [first, second] = model.dispels;
    expect(first!.tMs).toBe(30_000);
    expect(first!.appliedMs).toBeNull();
    expect(second!.appliedMs).toBe(38_000);
    expect(channelOf(second!)).toBe("dispels");
    expect(second!.ref).toBe(`${R}:event:40000`);
    expect(dispelText(second!)).toBe("Venom on Aaa for 2.0 s, removed by Bbb (Cleanse) · 0:40");
    expect(dispelText(first!)).toBe("Venom on Aaa, removed by Bbb (Cleanse) · 0:30");
    expect(second!.label).toBe("Dispel, Venom on Aaa for 2.0 s, removed by Bbb (Cleanse) · 0:40");
  });

  it("names unknown spells by ID and an unknown dispeller by its spell alone", () => {
    const [d] = buildTimeline(sample([dispel({ t_ms: 10_000, aura: null, spell: null, dispeller: null })])).dispels;
    expect(dispelText(d!)).toBe("Spell 9 on Aaa for 2.0 s, removed (Spell 4987) · 0:10");
  });

  it("drops a tail that would run forwards (an application after the dispel)", () => {
    const [d] = buildTimeline(sample([dispel({ t_ms: 10_000, applied_ms: 12_000 })])).dispels;
    expect(d!.appliedMs).toBeNull();
  });

  it("measures a dispel from its tail's start to its icon's end", () => {
    const [withTail, noTail] = buildTimeline(
      sample([dispel({ t_ms: 10_000 }), dispel({ t_ms: 60_000, applied_ms: null })]),
    ).dispels;
    const icon = CAST_ICON_PX * msPerPx(100_000);
    expect(dispelExtent(withTail!, 100_000)).toEqual({ start: 8_000, end: 10_000 + icon });
    expect(dispelExtent(noTail!, 100_000)).toEqual({ start: 60_000, end: 60_000 + icon });
  });

  it("packs a dispel whose tail overlaps an earlier one into the next row", () => {
    // The second debuff landed (41 s) before the first dispel's icon ended: another row. The third is clear of both.
    const model = buildTimeline(
      sample([dispel({ t_ms: 42_000 }), dispel({ t_ms: 43_000, applied_ms: 41_000 }), dispel({ t_ms: 70_000 })]),
    );
    expect(model.dispels.map((d) => d.row)).toEqual([0, 1, 0]);
    expect(model.dispelRows).toBe(2);
    expect(model.dispelHidden).toBe(0);
  });

  it(`grows to ${MAX_CAST_ROWS} rows, hides the rest from the keys and names them in the list`, () => {
    const crowd = Array.from({ length: MAX_CAST_ROWS + 2 }, (_, i) => dispel({ t_ms: 40_000 + i * 100, applied_ms: null, player: `P${i}` }));
    const model = buildTimeline(sample(crowd));
    expect(model.dispelRows).toBe(MAX_CAST_ROWS);
    expect(model.dispelHidden).toBe(2);
    const visible = visibleMarkers(model, view);
    expect(visible.filter((m) => m.lane === "dispel")).toHaveLength(MAX_CAST_ROWS);
    expect(hiddenMarkers(model, visible).map((m) => m.id)).toEqual(
      model.dispels.filter((d) => d.row < 0).map((d) => d.id),
    );
    // Zoomed in far enough, every dispel has room.
    const zoomed = zoomModel(model, 100_000, 100);
    expect(zoomed.dispelHidden).toBe(0);
    expect(model.dispelHidden).toBe(2); // the model given is never changed
    expect(zoomed.ordered.filter((m) => m.lane === "dispel")).toEqual(zoomed.dispels);
  });

  it("leaves dispels out of the keys' order while the channel is off", () => {
    const model = buildTimeline(sample([dispel({ t_ms: 40_000 })]));
    const off = visibleMarkers(model, { ...view, channels: DEFAULT_ORDER.filter((id) => id !== "dispels") });
    expect(off.some((m) => m.lane === "dispel")).toBe(false);
    expect(hiddenMarkers(model, off).map((m) => m.lane)).toEqual(["dispel"]);
  });

  it("links a death to the dispels from that player shortly before it", () => {
    const model = buildTimeline(
      sample([
        dispel({ t_ms: 45_000 }),
        dispel({ t_ms: 46_000, player: "Other" }),
        dispel({ t_ms: 20_000 }),
        dispel({ t_ms: 55_000 }),
      ]),
    );
    const ids = linkedIds(model, `${R}:death:1`)!;
    const linked = model.dispels.filter((d) => ids.has(d.id)).map((d) => `${d.player}@${d.tMs}`);
    expect(linked).toEqual(["Aaa@45000"]);
  });
});
