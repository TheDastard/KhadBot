import { describe, expect, it } from "vitest";

import { abbreviate, buildTimeline, castGroup, humanize } from "./marker-build";
import {
  activeAt,
  castsForWindow,
  hiddenMarkers,
  indexOfRef,
  linkedIds,
  personalPlayersFor,
  stepIndex,
  visibleMarkers,
  windowOfDeath,
  foldedDeaths,
} from "./marker-links";
import {
  bandText,
  assignDeathRows,
  castExtentEnd,
  castText,
  HAIRLINE_PX,
  LABEL_GAP_PX,
  labelPx,
  MAX_CAST_ROWS,
  packByStart,
  spanExtent,
  spanText,
  DEATH_GAP_FRACTION,
  fitLabels,
  MAX_DEATH_ROWS,
  offensiveDensity,
  packRows,
  zoomModel,
  foldWipe,
  MIN_WIPE_FOLD,
} from "./marker-packing";
import { channelOf, type Marker, type CooldownMark } from "./markers";
import { DEFAULT_ORDER, type ChannelId } from "./channels";
import type { PullTimelineData } from "./queries";

const R = "ev:TEST:15";

type Cast = PullTimelineData["cooldowns"][number];
let castN = 0;
/** A cast row with the fields a test doesn't care about filled in. */
function cast(over: Partial<Cast> & Pick<Cast, "t_ms" | "spell_id">): Cast {
  castN += 1;
  return {
    spell: `Spell ${over.spell_id}`,
    caster: "A",
    category: "defensive",
    target: "raid",
    role: null,
    end_ms: null,
    recipient: null,
    ref: `${R}:cd:${over.spell_id}:${castN}`,
    ...over,
  };
}

function sample(): PullTimelineData {
  return {
    pull_key: "TEST:15",
    ref: `${R}:pull`,
    duration_ms: 100_000,
    cutoff_ms: 80_000,
    phases: [{ id: "p1", name: "Stage One", start_ms: 0, end_ms: 100_000 }],
    deaths: [
      { t_ms: 50_000, name: "Kouw", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
      { t_ms: 20_000, name: "Mortamur", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
      { t_ms: 90_000, name: "Late", after_cutoff: true, ref: `${R}:death:3`, personals_ready: [] },
    ],
    mechanics: [
      { mechanic_id: "quiet", name: null, cluster: 1, t_ms: 20_000, end_ms: 21_000, hits: 9, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:quiet` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 1, t_ms: 20_000, end_ms: 25_000, hits: 3, failures: 2, failed_players: [], blame_state: "beyond_reach", ref: `${R}:mech:caustic_waves` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 2, t_ms: 60_000, end_ms: 61_000, hits: 3, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:caustic_waves` },
    ],
    cooldowns: [
      { t_ms: 30_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:1` },
      { t_ms: 31_000, spell_id: 29166, spell: "Innervate", caster: "B", category: "utility", target: "external", role: "mana", end_ms: null, recipient: "C", ref: `${R}:cd:29166:1` },
      { t_ms: 70_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:2` },
    ],
    windows: [{ t_ms: 50_000, end_ms: 50_000, window_id: "rots", name: "Rage of the Shackled", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:rots:1` }],
    burns: [],
    failures: [],
    dispels: [],
    damage_taken_per_s: [],
    tank_holds: [], taunts: [], healing_per_s: [],
  };
}

describe("buildTimeline", () => {
  const model = buildTimeline(sample());

  it("orders every marker by time, then lane, then id, across lanes", () => {
    expect(model.ordered.map((m) => `${m.tMs}:${m.lane}`)).toEqual([
      "20000:mechanic",
      "20000:mechanic",
      "20000:death",
      "30000:cooldown",
      "31000:cooldown",
      "50000:death",
      "50000:window",
      "60000:mechanic",
      "70000:cooldown",
      "90000:death",
    ]);
  });

  it("makes one row per mechanic, failures first, with names filled in", () => {
    expect(model.rows.map((r) => [r.name, r.failures, r.marks.length])).toEqual([
      ["Caustic Waves", 3, 2],
      ["Quiet", 0, 1],
    ]);
  });

  it("labels markers for screen readers", () => {
    const labels = model.ordered.map((m) => m.label);
    expect(labels).toContain("Death 2, Kouw, 0:50.0");
    expect(labels).toContain("Death 3, Late, 1:30.0, after cutoff");
    expect(labels).toContain("Caustic Waves, 0:20.0, 2 failures");
    expect(labels).toContain("Quiet, 0:20.0, no failures");
    expect(labels).toContain("Rage of the Shackled 1, 0:50.0, missed");
  });

  it("counts cooldown uses of a spell", () => {
    const amz = model.cooldowns.filter((c) => c.spellId === 51052);
    expect(amz.map((c) => [c.useN, c.useOf])).toEqual([
      [1, 2],
      [2, 2],
    ]);
  });

  it("carries each cluster's blame from the payload", () => {
    expect(model.rows[0]!.marks.map((m) => [m.clusterN, m.blameState])).toEqual([
      [1, "beyond_reach"],
      [2, null],
    ]);
  });

  it("gives clusters of one mechanic distinct ids but the same ref", () => {
    const marks = model.rows[0]!.marks;
    expect(new Set(marks.map((m) => m.id)).size).toBe(2);
    expect(new Set(marks.map((m) => m.ref)).size).toBe(1);
  });

  it("finds a ref's first marker", () => {
    expect(indexOfRef(model.ordered, `${R}:death:2`)).toBe(5);
    expect(indexOfRef(model.ordered, null)).toBe(-1);
    expect(indexOfRef(model.ordered, "nope")).toBe(-1);
  });
});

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

describe("buildTimeline death rows", () => {
  const deathsAt = (times: number[]) => {
    const data = sample();
    data.deaths = times.map((t, i) => ({ t_ms: t, name: `P${i}`, after_cutoff: false, ref: `${R}:death:${i + 1}`, personals_ready: [] }));
    return buildTimeline(data);
  };
  const gap = 100_000 * DEATH_GAP_FRACTION;

  it("uses one row when no deaths crowd", () => {
    const model = buildTimeline(sample());
    expect(model.deathRows).toBe(1);
    expect(model.deaths.map((d) => d.row)).toEqual([0, 0, 0]);
  });

  it("gives every death of a burst its own row, in time order, up to the cap", () => {
    const model = deathsAt([5_000, 5_000 + gap / 2, 5_000 + gap, 40_000]);
    expect(model.deaths.map((d) => [d.n, d.row])).toEqual([
      [1, 0],
      [2, 1],
      [3, 0],
      [4, 0],
    ]);
    expect(model.deathRows).toBe(2);
    const wipe = deathsAt(Array.from({ length: 12 }, (_, i) => 90_000 + i * 10));
    expect(wipe.deathRows).toBe(MAX_DEATH_ROWS);
    expect(Math.max(...wipe.deaths.map((d) => d.row))).toBe(MAX_DEATH_ROWS - 1);
  });
});

describe("castGroup", () => {
  it("sorts casts into lanes by category, target and role", () => {
    expect(castGroup({ category: "offensive", target: "raid", role: null })).toBe("band");
    expect(castGroup({ category: "offensive", target: "personal", role: null })).toBe("offensive");
    expect(castGroup({ category: "offensive", target: "external", role: null })).toBe("buff");
    expect(castGroup({ category: "defensive", target: "raid", role: null })).toBe("raid");
    expect(castGroup({ category: "defensive", target: "external", role: null })).toBe("external");
    expect(castGroup({ category: "defensive", target: "personal", role: null })).toBe("personal");
    expect(castGroup({ category: "utility", target: "external", role: "resurrect" })).toBe("rez");
    expect(castGroup({ category: "utility", target: "external", role: "mana" })).toBe("utility");
    expect(castGroup({ category: "utility", target: "enemies", role: "stun" })).toBe("utility");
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

/** A pull with a cast in every lane, two windows and two deaths. */
function lanes(): PullTimelineData {
  const data = sample();
  data.deaths = [
    { t_ms: 54_000, name: "Tank", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
    { t_ms: 90_000, name: "Mage", after_cutoff: true, ref: `${R}:death:2`, personals_ready: [] },
  ];
  data.windows = [
    { t_ms: 50_000, end_ms: 50_000, window_id: "pulse", name: "Pulse", occurrence: 1, covered: true, defensive_cooldowns_active: [97462], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:pulse:1` },
    { t_ms: 80_000, end_ms: 80_000, window_id: "pulse", name: "Pulse", occurrence: 2, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:pulse:2` },
  ];
  data.cooldowns = [
    cast({ t_ms: 2_000, spell_id: 2825, spell: "Bloodlust", caster: "Sham", category: "offensive", target: "raid", end_ms: 42_000, ref: `${R}:cd:2825:1` }),
    cast({ t_ms: 45_000, spell_id: 97462, spell: "Rallying Cry", caster: "War", end_ms: 55_000, ref: `${R}:cd:97462:1` }),
    cast({ t_ms: 48_000, spell_id: 62618, spell: "Power Word: Barrier", caster: "Pri", end_ms: null, ref: `${R}:cd:62618:1` }),
    cast({ t_ms: 52_000, spell_id: 102342, spell: "Ironbark", caster: "Dru", target: "external", recipient: "Tank", end_ms: 64_000, ref: `${R}:cd:102342:1` }),
    cast({ t_ms: 56_000, spell_id: 20484, spell: "Rebirth", caster: "Dru", category: "utility", target: "external", role: "resurrect", recipient: "Tank", ref: `${R}:cd:20484:1` }),
    cast({ t_ms: 10_000, spell_id: 1719, spell: "Recklessness", caster: "War", category: "offensive", target: "personal", end_ms: 22_000, ref: `${R}:cd:1719:1` }),
    cast({ t_ms: 40_000, spell_id: 871, spell: "Shield Wall", caster: "Tank", target: "personal", end_ms: 48_000, ref: `${R}:cd:871:1` }),
    cast({ t_ms: 60_000, spell_id: 45438, spell: "Ice Block", caster: "Mage", target: "personal", end_ms: 70_000, ref: `${R}:cd:45438:1` }),
    cast({ t_ms: 30_000, spell_id: 29166, spell: "Innervate", caster: "Dru", category: "utility", target: "external", role: "mana", recipient: "Pri", ref: `${R}:cd:29166:1` }),
  ];
  return data;
}

describe("buildTimeline cast lanes", () => {
  const model = buildTimeline(lanes());
  const spells = (marks: CooldownMark[]) => marks.map((m) => m.spell);

  it("puts each cast in its lane", () => {
    expect(spells(model.bands)).toEqual(["Bloodlust"]);
    expect(spells(model.lanes["raid-defensives"].marks)).toEqual(["Rallying Cry", "Power Word: Barrier"]);
    // Battle rezzes share the externals' lane: both are cast on another player.
    expect(spells(model.lanes.externals.marks)).toEqual(["Ironbark", "Rebirth"]);
    expect(spells(model.lanes["raid-buffs"].marks)).toEqual(["Bloodlust"]);
    expect(spells(model.lanes.utility.marks)).toEqual(["Innervate"]);
    expect(spells(model.offensive)).toEqual(["Recklessness"]);
    expect([...model.personals.keys()]).toEqual(["Mage", "Tank"]);
    expect(model.cooldowns.find((c) => c.spell === "Innervate")?.group).toBe("utility");
  });

  it("keeps every lust as its own band, and names how many a partial one reached", () => {
    const data = lanes();
    data.cooldowns.push(
      cast({ t_ms: 400_000, spell_id: 264667, spell: "Primal Rage", caster: "Hunt", category: "offensive", target: "raid", end_ms: 440_000, reached: 1, ref: `${R}:cd:264667:1` }),
    );
    data.duration_ms = 600_000;
    const bands = buildTimeline(data).bands;
    expect(bands.map((b) => [b.spell, b.reached, bandText(b)])).toEqual([
      ["Bloodlust", null, "Bloodlust"],
      ["Primal Rage", 1, "Primal Rage · 1 player"],
    ]);
    expect(bands[1]!.label).toBe("Primal Rage · 1 player, Hunt, 6:40.0 to 7:20.0");
  });

  it("puts an offensive cast on another player (Power Infusion) with the raid buffs, not the offensives", () => {
    const data = lanes();
    data.cooldowns = [
      ...data.cooldowns,
      cast({ t_ms: 20_000, spell_id: 10060, spell: "Power Infusion", caster: "Pri", category: "offensive", target: "external", recipient: "War", end_ms: 35_000 }),
    ];
    const m = buildTimeline(data);
    expect(spells(m.lanes["raid-buffs"].marks)).toEqual(["Bloodlust", "Power Infusion"]);
    expect(spells(m.offensive)).toEqual(["Recklessness"]);
    expect(channelOf(m.lanes["raid-buffs"].marks[1]!)).toBe("raid-buffs");
    expect(castText(m.lanes["raid-buffs"].marks[1]!)).toBe("Pri → War");
  });

  it("gives a cast with an end a tail, and one without none", () => {
    const [rally, barrier] = model.lanes["raid-defensives"].marks;
    expect([rally!.hasEnd, rally!.endMs]).toEqual([true, 55_000]);
    expect([barrier!.hasEnd, barrier!.endMs]).toEqual([false, 48_000]);
    expect(model.lanes.externals.marks[0]!.label).toBe("Ironbark, Dru on Tank, 0:52.0 to 1:04.0");
    expect(model.lanes.externals.marks[0]!.listText).toBe("Ironbark, Dru → Tank");
  });

  it("packs overlapping raid defensives into rows", () => {
    expect(model.lanes["raid-defensives"].marks.map((c) => c.row)).toEqual([0, 1]);
    expect(model.lanes["raid-defensives"].rows).toBe(2);
    expect(castExtentEnd(model.lanes["raid-defensives"].marks[0]!, 100_000)).toBeGreaterThan(55_000);
  });

  const casts = (ms: Marker[]) => ms.filter((m) => m.lane === "cooldown").map((m) => (m as CooldownMark).spell);
  const noUtility = DEFAULT_ORDER.filter((id) => id !== "utility");

  it("draws offensives and personals only when the view asks", () => {
    const folded = visibleMarkers(model, { channels: noUtility, offensiveByCaster: false, personalPlayers: [] });
    expect(casts(folded)).toEqual(["Bloodlust", "Rallying Cry", "Power Word: Barrier", "Ironbark", "Rebirth"]);
    expect(hiddenMarkers(model, folded).map((m) => m.spell)).toEqual([
      "Recklessness",
      "Innervate",
      "Shield Wall",
      "Ice Block",
    ]);
    const open = visibleMarkers(model, { channels: noUtility, offensiveByCaster: true, personalPlayers: ["Tank"] });
    expect(casts(open)).toContain("Recklessness");
    expect(casts(open)).toContain("Shield Wall");
    expect(casts(open)).not.toContain("Ice Block");
    expect(hiddenMarkers(model, open).map((m) => m.spell)).toEqual(["Innervate", "Ice Block"]);
  });

  it("draws only the markers of the channels turned on; personals follow the view, not the channels", () => {
    const view = visibleMarkers(model, { channels: ["deaths", "utility"], offensiveByCaster: true, personalPlayers: ["Mage"] });
    expect(view.map((m) => m.lane === "cooldown" ? m.spell : m.lane)).toEqual(["Innervate", "death", "Ice Block", "death"]);
    expect(hiddenMarkers(model, view).map((m) => m.spell)).toContain("Recklessness");
  });

  it("breaks time ties by the rows' order, top to bottom", () => {
    const data = sample();
    data.deaths = [{ t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }];
    const m = buildTimeline(data);
    const at20 = (channels: ChannelId[]) =>
      visibleMarkers(m, { channels, offensiveByCaster: false, personalPlayers: [] })
        .filter((x) => x.tMs === 20_000)
        .map((x) => x.lane);
    // The cluster without failures at 0:20 is muted activity, not a marker: only the failing one is drawn.
    expect(at20(["mechanics", "deaths"])).toEqual(["mechanic", "death"]);
    expect(at20(["deaths", "mechanics"])).toEqual(["death", "mechanic"]);
  });
});

describe("personalPlayersFor", () => {
  const model = buildTimeline(lanes());

  it("shows the selected death's player, or a selected personal's caster", () => {
    expect(personalPlayersFor(model, null, false)).toEqual([]);
    expect(personalPlayersFor(model, `${R}:death:1`, false)).toEqual(["Tank"]);
    expect(personalPlayersFor(model, `${R}:cd:871:1`, false)).toEqual(["Tank"]);
    expect(personalPlayersFor(model, `${R}:cd:97462:1`, false)).toEqual([]);
  });

  it("shows everyone with a personal when asked", () => {
    expect(personalPlayersFor(model, null, true)).toEqual(["Mage", "Tank"]);
  });
});

describe("selection links", () => {
  const model = buildTimeline(lanes());
  const id = (spell: string) => model.cooldowns.find((c) => c.spell === spell)!.id;
  const [w1, w2] = model.windows;

  it("knows when a cast was active", () => {
    const rally = model.lanes["raid-defensives"].marks[0]!;
    expect(activeAt(rally, 45_000)).toBe(true);
    expect(activeAt(rally, 55_000)).toBe(true);
    expect(activeAt(rally, 55_001)).toBe(false);
    expect(activeAt(model.lanes["raid-defensives"].marks[1]!, 48_000)).toBe(true);
    expect(activeAt(model.lanes["raid-defensives"].marks[1]!, 48_001)).toBe(false);
  });

  it("links a window to the casts active at its first hit and the raid defensives the payload lists", () => {
    expect(castsForWindow(model, w1!).map((c) => c.spell)).toEqual(["Rallying Cry"]);
    const linked = linkedIds(model, w1!.ref)!;
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(true);
    expect(linked.has(id("Power Word: Barrier"))).toBe(false);
    // Tank died 4 s after the first hit.
    expect(linked.has(`${R}:death:1`)).toBe(true);
    expect(linked.has(`${R}:death:2`)).toBe(false);
    expect(linked.has(w2!.id)).toBe(false);
  });

  it("links a death to the casts on that player, their personals and the window it fell in", () => {
    expect(windowOfDeath(model.windows, model.deaths[0]!)?.id).toBe(w1!.id);
    expect(windowOfDeath(model.windows, model.deaths[1]!)?.id).toBe(w2!.id);
    const linked = linkedIds(model, `${R}:death:1`)!;
    expect(linked.has(id("Ironbark"))).toBe(true);
    expect(linked.has(id("Rebirth"))).toBe(true);
    expect(linked.has(id("Shield Wall"))).toBe(true);
    expect(linked.has(id("Ice Block"))).toBe(false);
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(false);
  });

  it("links a cast to the windows its effect covered", () => {
    const linked = linkedIds(model, id("Rallying Cry"))!;
    expect(linked.has(w1!.id)).toBe(true);
    expect(linked.has(w2!.id)).toBe(false);
    expect(linkedIds(model, id("Power Word: Barrier"))!.has(w1!.id)).toBe(false);
  });

  it("links nothing for no selection, a mechanic or an unknown ref", () => {
    expect(linkedIds(model, null)).toBeNull();
    expect(linkedIds(model, `${R}:mech:quiet`)).toBeNull();
    expect(linkedIds(model, "nope")).toBeNull();
  });

});

/** `lanes()` with availability: a spent and a to-check cast before window 2, a personal ready at the Tank's death, and
 * a burn window with an offensive used in it, one held and one spent before it. */
function availability(): PullTimelineData {
  const data = lanes();
  data.windows[1] = {
    ...data.windows[1]!,
    ready_unused: [
      { player: "War", spell_id: 97462, spell_name: "Rallying Cry", known_by: "cast" },
      { player: "Dru", spell_id: 102342, spell_name: "Ironbark", known_by: "talent" },
    ],
    spent_before: [
      { player: "Pri", spell_id: 62618, spell_name: "Power Word: Barrier", cast_ref: `${R}:cd:62618:1`, before_ms: 32_000, certainty: "exact" },
      { player: "War", spell_id: 97462, spell_name: "Rallying Cry", cast_ref: `${R}:cd:97462:1`, before_ms: 35_000, certainty: "prompt" },
    ],
  };
  data.deaths[0] = { ...data.deaths[0]!, personals_ready: [{ spell_id: 871, spell_name: "Shield Wall", known_by: "baseline" }] };
  data.burns = [
    {
      burn_id: "heart",
      name: "Venomous Heart",
      occurrence: 1,
      start_ms: 15_000,
      end_ms: 35_000,
      stakes: "critical",
      ref: `${R}:burn:heart:1`,
      offensives_used: [{ player: "War", spell_id: 1719, spell_name: "Recklessness", cast_ref: `${R}:cd:1719:1`, t_ms: 10_000 }],
      held: [{ player: "Mage", spell_id: 365350, spell_name: "Arcane Surge", known_by: "cast" }],
      spent_before: [],
    },
  ];
  return data;
}

describe("buildTimeline availability", () => {
  const model = buildTimeline(availability());
  const id = (spell: string) => model.cooldowns.find((c) => c.spell === spell)!.id;
  const [, w2] = model.windows;
  const burn = model.burns[0]!;

  it("carries the window's ready and spent lists and says how many were ready", () => {
    expect(w2!.readyUnused.map((r) => r.spell_name)).toEqual(["Rallying Cry", "Ironbark"]);
    expect(w2!.spentBefore).toHaveLength(2);
    expect(w2!.label).toBe("Pulse 2, 1:20.0, missed, 2 ready");
    expect(model.windows[0]!.label).toBe("Pulse 1, 0:50.0, covered");
  });

  it("carries a death's personals ready", () => {
    const tank = model.deaths.find((d) => d.player === "Tank")!;
    expect(tank.personalsReady.map((r) => r.spell_name)).toEqual(["Shield Wall"]);
    expect(tank.label).toBe("Death 1, Tank, 0:54.0, 1 personal ready");
  });

  it("makes a burn mark per occurrence, in the arrow keys' order", () => {
    expect(burn).toMatchObject({ lane: "burn", name: "Venomous Heart", short: "VH", tMs: 15_000, endMs: 35_000 });
    expect(burn.stakes).toBe("critical");
    expect(burn.label).toBe("Venomous Heart 1, 0:15.0 to 0:35.0, critical, 1 held");
    expect(burn.listText).toBe("Venomous Heart 1, critical, 1 held");
    expect(model.ordered.map((m) => m.id)).toContain(burn.id);
    expect(visibleMarkers(model, { channels: DEFAULT_ORDER, offensiveByCaster: false, personalPlayers: [] })).toContain(burn);
  });

  it("names a burn window without a name by its ID, and says none were held", () => {
    const data = availability();
    data.burns[0] = { ...data.burns[0]!, name: null, held: [] };
    const b = buildTimeline(data).burns[0]!;
    expect(b.name).toBe("Heart");
    expect(b.label).toBe("Heart 1, 0:15.0 to 0:35.0, critical, none held");
  });

  it("counts holds through an optimal window as questions", () => {
    const data = availability();
    data.burns[0] = { ...data.burns[0]!, stakes: "optimal" };
    const b = buildTimeline(data).burns[0]!;
    expect(b.label).toBe("Venomous Heart 1, 0:15.0 to 0:35.0, optimal, 1 to check");
  });

  it("links a window to the casts that left a cooldown down at it", () => {
    const linked = linkedIds(model, w2!.ref)!;
    expect(linked.has(id("Power Word: Barrier"))).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(true);
  });

  it("links a burn window to the offensives used in it, and a cast to the burn windows it was used in", () => {
    const linked = linkedIds(model, burn.ref)!;
    expect(linked.has(burn.id)).toBe(true);
    expect(linked.has(id("Recklessness"))).toBe(true);
    expect(linked.has(id("Rallying Cry"))).toBe(false);
    expect(linkedIds(model, id("Recklessness"))!.has(burn.id)).toBe(true);
    expect(linkedIds(model, id("Power Word: Barrier"))!.has(w2!.id)).toBe(true);
  });
});

describe("stepIndex", () => {
  it("steps without wrapping", () => {
    expect(stepIndex(5, 2, "ArrowRight")).toBe(3);
    expect(stepIndex(5, 4, "ArrowRight")).toBe(4);
    expect(stepIndex(5, 0, "ArrowLeft")).toBe(0);
    expect(stepIndex(5, 2, "ArrowUp")).toBe(1);
  });

  it("jumps to the ends and starts from an end when nothing is focused", () => {
    expect(stepIndex(5, 2, "Home")).toBe(0);
    expect(stepIndex(5, 2, "End")).toBe(4);
    expect(stepIndex(5, -1, "ArrowRight")).toBe(0);
    expect(stepIndex(5, -1, "ArrowLeft")).toBe(4);
    expect(stepIndex(0, -1, "ArrowRight")).toBe(-1);
  });
});

describe("names", () => {
  it("humanizes ids and abbreviates windows", () => {
    expect(humanize("caustic_waves")).toBe("Caustic waves");
    expect(abbreviate("Rage of the Shackled")).toBe("RotS");
    expect(abbreviate("Soak")).toBe("Soak");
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
