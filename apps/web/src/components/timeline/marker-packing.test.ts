import { describe, expect, it } from "vitest";

import { buildTimeline } from "./marker-build";
import { R, type Cast, cast, sample, lanes } from "./marker-fixtures.testing";
import { hiddenMarkers, visibleMarkers, foldedDeaths } from "./marker-links";
import {
  assignDeathRows,
  HAIRLINE_PX,
  LABEL_GAP_PX,
  labelPx,
  MAX_CAST_ROWS,
  packByStart,
  spanExtent,
  spanText,
  fitLabels,
  MAX_DEATH_ROWS,
  offensiveDensity,
  packRows,
  zoomModel,
  foldWipe,
  MIN_WIPE_FOLD,
} from "./marker-packing";
import type { CooldownMark } from "./markers";
import { DEFAULT_ORDER } from "./channels";
import type { PullTimelineData } from "./queries";

describe("fitLabels", () => {
  const model = (casts: Cast[]) => buildTimeline({ ...sample(), duration_ms: 600_000, cooldowns: casts });

  it("drops the text of a cast whose label would reach the next cast in its row", () => {
    // At 600 px for 600 s a px is a second: a personal's spell name runs about a minute past its cast.
    const { personals } = model([
      cast({ t_ms: 100_000, spell_id: 1, spell: "Shield Wall", caster: "A", target: "personal" }),
      cast({ t_ms: 110_000, spell_id: 2, spell: "Last Stand", caster: "A", target: "personal" }),
      cast({ t_ms: 300_000, spell_id: 3, spell: "Shield Wall", caster: "A", target: "personal" }),
    ]);
    expect(personals.get("A")!.map((m) => m.showText)).toEqual([false, true, true]);
  });

  it("drops the text that would run past the pull's end", () => {
    const raid = model([
      cast({ t_ms: 100_000, spell_id: 1, caster: "Mekerakesh" }),
      cast({ t_ms: 595_000, spell_id: 2, caster: "Mekerakesh" }),
    ]).lanes["raid-defensives"].marks;
    expect(raid.map((m) => m.showText)).toEqual([true, false]);
  });

  it("judges each row on its own", () => {
    const marks = model([
      cast({ t_ms: 100_000, spell_id: 1, caster: "Novic" }),
      cast({ t_ms: 101_000, spell_id: 2, caster: "Verrydis" }),
    ]).lanes["raid-defensives"].marks;
    expect(marks.map((m) => m.row)).toEqual([0, 1]);
    fitLabels(marks, 600_000);
    expect(marks.map((m) => m.showText)).toEqual([true, true]);
  });
});

describe("packRows", () => {
  it("keeps items that don't overlap in one row", () => {
    expect(packRows([{ start: 0, end: 10 }, { start: 10, end: 20 }], 3)).toEqual([0, 0]);
  });

  it("puts an overlapping item in the first free row", () => {
    expect(
      packRows(
        [
          { start: 0, end: 50 },
          { start: 10, end: 20 },
          { start: 30, end: 40 },
          { start: 60, end: 70 },
        ],
        3,
      ),
    ).toEqual([0, 1, 1, 0]);
  });

  it("past the last row, uses the row whose last item ended first", () => {
    expect(
      packRows(
        [
          { start: 0, end: 100 },
          { start: 1, end: 50 },
          { start: 2, end: 60 },
        ],
        2,
      ),
    ).toEqual([0, 1, 1]);
  });
});

describe("assignDeathRows", () => {
  it("keeps deaths a marker's width apart in one row", () => {
    expect(assignDeathRows([0, 50, 100], 50, 5)).toEqual([0, 0, 0]);
  });

  it("stacks crowded deaths into the first free row", () => {
    expect(assignDeathRows([0, 10, 20, 60, 70], 50, 5)).toEqual([0, 1, 2, 0, 1]);
  });

  it("past the last row, puts a death in the row whose last death is oldest", () => {
    expect(assignDeathRows([0, 10, 20, 30], 50, 3)).toEqual([0, 1, 2, 0]);
    expect(assignDeathRows([], 50, 3)).toEqual([]);
  });
});

describe("offensiveDensity", () => {
  const mark = (tMs: number, endMs: number | null) =>
    ({ tMs, endMs: endMs ?? tMs, hasEnd: endMs !== null }) as CooldownMark;

  it("counts a cast in every slice its effect overlaps", () => {
    const d = offensiveDensity([mark(0, 25), mark(10, 15)], 100, 10);
    expect(d.binMs).toBe(10);
    expect(d.counts).toEqual([1, 2, 1, 0, 0, 0, 0, 0, 0, 0]);
    expect(d.peak).toBe(2);
    expect(d.peakMs).toBe(10);
  });

  it("counts a cast with no known end in its first slice only", () => {
    expect(offensiveDensity([mark(35, null)], 100, 10).counts).toEqual([0, 0, 0, 1, 0, 0, 0, 0, 0, 0]);
    expect(offensiveDensity([], 100, 10).peak).toBe(0);
  });
});

describe("zoomModel", () => {
  // A 10-minute pull: at the whole pull a pixel is 1 s, so two raid defensives 4 s apart touch; zoomed 20 times a
  // pixel is 50 ms, and the first one's icon and name end before the second starts.
  function crowded(): PullTimelineData {
    const data = lanes();
    return {
      ...data,
      duration_ms: 600_000,
      deaths: [
        { t_ms: 100_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
        { t_ms: 102_000, name: "Bbb", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
      ],
      cooldowns: [
        cast({ t_ms: 10_000, spell_id: 1, caster: "Aaa" }),
        cast({ t_ms: 14_000, spell_id: 2, caster: "Bbb" }),
        cast({ t_ms: 0, spell_id: 3, category: "offensive", target: "personal", end_ms: 20_000 }),
      ],
      windows: [],
      burns: [],
    };
  }

  it("returns the model itself at the whole pull", () => {
    const model = buildTimeline(crowded());
    expect(zoomModel(model, 600_000, 1)).toBe(model);
  });

  it("packs casts, labels and deaths again for the zoom, on copies", () => {
    const model = buildTimeline(crowded());
    expect(model.lanes["raid-defensives"].marks.map((c) => [c.row, c.showText])).toEqual([
      [0, true],
      [1, true],
    ]);
    expect(model.deathRows).toBe(2);

    const zoomed = zoomModel(model, 600_000, 20);
    expect(zoomed.lanes["raid-defensives"].marks.map((c) => [c.row, c.showText])).toEqual([
      [0, true],
      [0, true],
    ]);
    expect(zoomed.lanes["raid-defensives"].rows).toBe(1);
    expect(zoomed.deathRows).toBe(1);
    // The model given is unchanged, and the zoomed one's lists point at the same copies.
    expect(model.lanes["raid-defensives"].marks.map((c) => c.row)).toEqual([0, 1]);
    expect(zoomed.ordered.find((m) => m.id === zoomed.lanes["raid-defensives"].marks[1]!.id)).toBe(zoomed.lanes["raid-defensives"].marks[1]);
    expect(zoomed.cooldowns.find((m) => m.id === zoomed.lanes["raid-defensives"].marks[1]!.id)).toBe(zoomed.lanes["raid-defensives"].marks[1]);
  });

  it("slices the density strip finer when zoomed", () => {
    const model = buildTimeline(crowded());
    expect(model.density.counts).toHaveLength(120);
    expect(zoomModel(model, 600_000, 4).density.counts).toHaveLength(480);
  });
});

describe("packing on what a row draws", () => {
  it("hides what doesn't fit past the last row, instead of sharing a row", () => {
    const items = [
      { start: 0, end: 100 },
      { start: 1, end: 50 },
      { start: 2, end: 60 },
    ];
    expect(packRows(items, 2, "hide")).toEqual([0, 1, -1]);
    expect(packByStart([items[2]!, items[0]!, items[1]!], 2, "hide")).toEqual([-1, 0, 1]);
  });

  it("measures a span on its block or its label, whichever reaches further", () => {
    // A 600 s pull at 600 px: a pixel is a second.
    const inside = spanExtent(100_000, 200_000, "✓ 2", 600_000);
    expect(inside).toEqual({ side: "inside", start: 100_000, end: 200_000 });
    const after = spanExtent(100_000, 100_000, "✗ Pulse 1", 600_000);
    expect(after.side).toBe("after");
    // The hairline, the gap, then the label.
    expect(after.end).toBe(100_000 + (HAIRLINE_PX + LABEL_GAP_PX + labelPx("✗ Pulse 1")) * 1_000);
    // At the pull's end the label goes before the block.
    const before = spanExtent(590_000, 590_000, "✗ 3", 600_000);
    expect(before.side).toBe("before");
    expect(before.end).toBe(590_000 + HAIRLINE_PX * 1_000);
    expect(before.start).toBeLessThan(590_000);
    // Zoomed in, the same label fits inside.
    expect(spanExtent(100_000, 200_000, "✗ Pulse 1", 600_000, 4).side).toBe("inside");
  });
});

describe("window and burn spans", () => {
  type Win = PullTimelineData["windows"][number];
  const win = (over: Partial<Win> & Pick<Win, "t_ms" | "end_ms" | "occurrence">): Win => ({
    window_id: "pulse",
    name: "Pulse",
    covered: false,
    defensive_cooldowns_active: [],
    defensive_cooldowns_late: [],
    ready_unused: [],
    spent_before: [],
    ref: `${R}:win:pulse:${over.occurrence}`,
    ...over,
  });
  function spans(): PullTimelineData {
    return {
      ...sample(),
      duration_ms: 600_000,
      windows: [
        win({ t_ms: 100_000, end_ms: 100_000, occurrence: 1 }),
        win({ t_ms: 150_000, end_ms: 200_000, occurrence: 2, covered: true }),
        win({ t_ms: 590_000, end_ms: 590_000, occurrence: 3 }),
      ],
      burns: [
        { burn_id: "heart", name: "Venomous Heart", occurrence: 1, start_ms: 100_000, end_ms: 300_000, stakes: "critical", ref: `${R}:burn:heart:1`, offensives_used: [], held: [], spent_before: [] },
        { burn_id: "heart", name: "Venomous Heart", occurrence: 2, start_ms: 400_000, end_ms: 410_000, stakes: "critical", ref: `${R}:burn:heart:2`, offensives_used: [], held: [], spent_before: [] },
      ],
    };
  }

  it("spans each window exactly from its first hit to its last", () => {
    const model = buildTimeline(spans());
    expect(model.windows.map((w) => [w.tMs, w.endMs])).toEqual([
      [100_000, 100_000],
      [150_000, 200_000],
      [590_000, 590_000],
    ]);
    expect(model.windows[1]!.label).toBe("Pulse 2, 2:30.0 to 3:20.0, covered");
  });

  it("names a window on its first occurrence and numbers the rest", () => {
    const model = buildTimeline(spans());
    expect(model.windows.map((w) => w.text)).toEqual(["✗ Pulse 1", "✓ 2", "✗ 3"]);
    expect(model.burns.map((b) => spanText(b))).toEqual(["Venomous Heart 1 · none held", "2 · none held"]);
  });

  it("puts a label inside when it fits, after when it doesn't, and packs rows on the label", () => {
    const model = buildTimeline(spans());
    expect(model.windows.map((w) => w.labelSide)).toEqual(["after", "inside", "before"]);
    // The one-hit window's label runs past the second window's start, so the second takes another row.
    expect(model.windows.map((w) => w.row)).toEqual([0, 1, 0]);
    expect(model.windowRows).toBe(2);
    // Zoomed in, the label no longer reaches it: one row.
    const zoomed = zoomModel(model, 600_000, 10);
    expect(zoomed.windows.map((w) => w.row)).toEqual([0, 0, 0]);
    expect(zoomed.windowRows).toBe(1);
    expect(model.windows.map((w) => w.row)).toEqual([0, 1, 0]);
  });

  it("packs burn windows the same way", () => {
    const model = buildTimeline(spans());
    expect(model.burns.map((b) => [b.labelSide, b.row])).toEqual([
      ["inside", 0],
      ["after", 0],
    ]);
    expect(model.burnRows).toBe(1);
  });
});

describe("cast lane cap", () => {
  // Six raid defensives 3 s apart on a 10-minute pull: at the whole pull each one's icon and name cover about 40 s.
  function crowdedLane(): PullTimelineData {
    return {
      ...sample(),
      duration_ms: 600_000,
      cooldowns: Array.from({ length: 6 }, (_, i) => cast({ t_ms: 100_000 + i * 3_000, spell_id: 100 + i, caster: "A" })),
    };
  }

  it(`grows to ${MAX_CAST_ROWS} rows and hides the rest`, () => {
    const lane = buildTimeline(crowdedLane()).lanes["raid-defensives"];
    expect(lane.marks.map((m) => m.row)).toEqual([0, 1, 2, 3, -1, -1]);
    expect(lane.rows).toBe(MAX_CAST_ROWS);
    expect(lane.hidden).toBe(2);
  });

  it("leaves hidden casts out of the arrow keys' order and names them in the list", () => {
    const model = buildTimeline(crowdedLane());
    const view = visibleMarkers(model, { channels: ["raid-defensives"], offensiveByCaster: false, personalPlayers: [] });
    expect(view).toHaveLength(4);
    expect(hiddenMarkers(model, view).map((m) => m.spellId)).toEqual([104, 105]);
  });

  it("draws every cast again once zoomed in far enough", () => {
    const lane = zoomModel(buildTimeline(crowdedLane()), 600_000, 20).lanes["raid-defensives"];
    expect(lane.hidden).toBe(0);
    expect(lane.rows).toBe(1);
  });
});

describe("the folded wipe", () => {
  const night = (deaths: Array<[number, boolean]>) => {
    const data = sample();
    data.deaths = deaths.map(([t, after], i) => ({
      t_ms: t,
      name: `P${i}`,
      after_cutoff: after,
      ref: `${R}:death:${i + 1}`,
      personals_ready: [],
    }));
    return buildTimeline(data);
  };
  const view = { channels: DEFAULT_ORDER, offensiveByCaster: false, personalPlayers: [] as string[] };
  // Two deaths before the cutoff, then a wipe of twelve crowded together.
  const crowd = Array.from({ length: 12 }, (_, i): [number, boolean] => [90_000 + i * 10, true]);
  const wiped = night([[10_000, false], [40_000, false], ...crowd]);

  it("spans the deaths after the cutoff, unfolded until folded", () => {
    expect(wiped.wipe).toEqual({ startMs: 90_000, endMs: 90_110, count: 12, folded: false });
    expect(wiped.deathRows).toBe(MAX_DEATH_ROWS);
  });

  it("is none on a kill or with fewer than the fold's least", () => {
    expect(night([[10_000, false], [20_000, false]]).wipe).toBeNull();
    expect(night([[10_000, false], ...crowd.slice(0, MIN_WIPE_FOLD - 1)]).wipe).toBeNull();
    expect(foldWipe(night([[10_000, false]]), 100_000)).toEqual(night([[10_000, false]]));
  });

  it("folded, draws only the deaths before the cutoff and packs the lane for them alone", () => {
    const folded = foldWipe(wiped, 100_000);
    expect(folded.wipe?.folded).toBe(true);
    expect(folded.deathRows).toBe(1);
    expect(folded.deaths.map((d) => d.row)).toEqual([0, 0, ...crowd.map(() => -1)]);
    const drawn = visibleMarkers(folded, view).filter((m) => m.lane === "death");
    expect(drawn.map((m) => m.id)).toEqual([`${R}:death:1`, `${R}:death:2`]);
    expect(foldedDeaths(folded)).toHaveLength(12);
    // The unfolded model is left as it was, and folding twice changes nothing.
    expect(wiped.deaths.every((d) => d.row >= 0)).toBe(true);
    expect(foldWipe(folded, 100_000)).toBe(folded);
  });

  it("folds the same at any zoom", () => {
    const zoomed = foldWipe(zoomModel(wiped, 100_000, 8), 100_000, 8);
    expect(zoomed.deaths.filter((d) => d.row < 0)).toHaveLength(12);
    expect(zoomed.wipe?.folded).toBe(true);
  });
});
