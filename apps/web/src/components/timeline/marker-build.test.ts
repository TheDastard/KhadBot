import { describe, expect, it } from "vitest";

import { abbreviate, buildTimeline, castGroup, humanize } from "./marker-build";
import { R, cast, sample, lanes } from "./marker-fixtures.testing";
import { hiddenMarkers, indexOfRef, linkedIds, visibleMarkers } from "./marker-links";
import { bandText, castExtentEnd, castText, DEATH_GAP_FRACTION, MAX_DEATH_ROWS } from "./marker-packing";
import { channelOf, type Marker, type CooldownMark } from "./markers";
import { DEFAULT_ORDER, type ChannelId } from "./channels";
import type { PullTimelineData } from "./queries";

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

describe("names", () => {
  it("humanizes ids and abbreviates windows", () => {
    expect(humanize("caustic_waves")).toBe("Caustic waves");
    expect(abbreviate("Rage of the Shackled")).toBe("RotS");
    expect(abbreviate("Soak")).toBe("Soak");
  });
});
