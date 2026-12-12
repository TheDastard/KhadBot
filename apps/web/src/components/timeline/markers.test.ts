import { describe, expect, it } from "vitest";

import {
  abbreviate,
  activeAt,
  assignDeathRows,
  buildTimeline,
  canonicalRef,
  castExtentEnd,
  castGroup,
  castsForWindow,
  DEATH_GAP_FRACTION,
  hiddenMarkers,
  MAX_DEATH_ROWS,
  humanize,
  indexOfRef,
  linkedIds,
  mergeEchoes,
  offensiveDensity,
  packRows,
  personalPlayersFor,
  stepIndex,
  visibleMarkers,
  windowOfDeath,
  type CooldownMark,
} from "./markers";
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
      { t_ms: 50_000, name: "Kouw", after_cutoff: false, ref: `${R}:death:2` },
      { t_ms: 20_000, name: "Mortamur", after_cutoff: false, ref: `${R}:death:1` },
      { t_ms: 90_000, name: "Late", after_cutoff: true, ref: `${R}:death:3` },
    ],
    mechanics: [
      { mechanic_id: "quiet", name: null, cluster: 1, t_ms: 20_000, end_ms: 21_000, hits: 9, failures: 0, ref: `${R}:mech:quiet` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 1, t_ms: 20_000, end_ms: 25_000, hits: 3, failures: 2, ref: `${R}:mech:caustic_waves` },
      { mechanic_id: "caustic_waves", name: "Caustic Waves", cluster: 2, t_ms: 60_000, end_ms: 61_000, hits: 3, failures: 1, ref: `${R}:mech:caustic_waves` },
    ],
    cooldowns: [
      { t_ms: 30_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:1` },
      { t_ms: 31_000, spell_id: 29166, spell: "Innervate", caster: "B", category: "utility", target: "external", role: "mana", end_ms: null, recipient: "C", ref: `${R}:cd:29166:1` },
      { t_ms: 70_000, spell_id: 51052, spell: "Anti-Magic Zone", caster: "A", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:51052:2` },
    ],
    windows: [{ t_ms: 50_000, window_id: "rots", name: "Rage of the Shackled", occurrence: 1, covered: false, defensive_cooldowns_active: [], ref: `${R}:win:rots:1` }],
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
    data.deaths = times.map((t, i) => ({ t_ms: t, name: `P${i}`, after_cutoff: false, ref: `${R}:death:${i + 1}` }));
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
    expect(castGroup({ category: "offensive", target: "external", role: null })).toBe("offensive");
    expect(castGroup({ category: "defensive", target: "raid", role: null })).toBe("raid");
    expect(castGroup({ category: "defensive", target: "external", role: null })).toBe("external");
    expect(castGroup({ category: "defensive", target: "personal", role: null })).toBe("personal");
    expect(castGroup({ category: "utility", target: "external", role: "resurrect" })).toBe("rez");
    expect(castGroup({ category: "utility", target: "external", role: "mana" })).toBe("utility");
    expect(castGroup({ category: "utility", target: "enemies", role: "stun" })).toBe("utility");
  });
});

describe("mergeEchoes", () => {
  it("merges a cast logged on the target and then the caster into one, keeping the recipient", () => {
    const onTarget = cast({ t_ms: 10_000, spell_id: 10060, caster: "Pri", category: "offensive", target: "external", recipient: "Mage", end_ms: 25_000 });
    const onCaster = cast({ t_ms: 10_015, spell_id: 10060, caster: "Pri", category: "offensive", target: "external", recipient: "Pri", end_ms: 25_015 });
    const { casts, aliases } = mergeEchoes([onTarget, onCaster]);
    expect(casts).toHaveLength(1);
    expect(casts[0]).toMatchObject({ ref: onTarget.ref, recipient: "Mage", end_ms: 25_015 });
    expect(aliases.get(onCaster.ref)).toBe(onTarget.ref);
  });

  it("takes the recipient from the echo when the first row named the caster", () => {
    const first = cast({ t_ms: 0, spell_id: 1, caster: "Pri", recipient: "Pri" });
    const second = cast({ t_ms: 20, spell_id: 1, caster: "Pri", recipient: "Mage" });
    expect(mergeEchoes([first, second]).casts[0]!.recipient).toBe("Mage");
  });

  it("keeps casts apart past the gap, by another caster, or of another spell", () => {
    const a = cast({ t_ms: 0, spell_id: 1, caster: "A" });
    const later = cast({ t_ms: 1_500, spell_id: 1, caster: "A" });
    const other = cast({ t_ms: 10, spell_id: 1, caster: "B" });
    const spell = cast({ t_ms: 20, spell_id: 2, caster: "A" });
    expect(mergeEchoes([a, other, spell, later]).casts).toHaveLength(4);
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
    { t_ms: 54_000, name: "Tank", after_cutoff: false, ref: `${R}:death:1` },
    { t_ms: 90_000, name: "Mage", after_cutoff: true, ref: `${R}:death:2` },
  ];
  data.windows = [
    { t_ms: 50_000, window_id: "pulse", name: "Pulse", occurrence: 1, covered: true, defensive_cooldowns_active: [97462], ref: `${R}:win:pulse:1` },
    { t_ms: 80_000, window_id: "pulse", name: "Pulse", occurrence: 2, covered: false, defensive_cooldowns_active: [], ref: `${R}:win:pulse:2` },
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
    expect(spells(model.raid)).toEqual(["Rallying Cry", "Power Word: Barrier"]);
    expect(spells(model.externals)).toEqual(["Ironbark"]);
    expect(spells(model.rez)).toEqual(["Rebirth"]);
    expect(spells(model.offensive)).toEqual(["Recklessness"]);
    expect([...model.personals.keys()]).toEqual(["Mage", "Tank"]);
    expect(model.cooldowns.find((c) => c.spell === "Innervate")?.group).toBe("utility");
  });

  it("gives a cast with an end a tail, and one without none", () => {
    const [rally, barrier] = model.raid;
    expect([rally!.hasEnd, rally!.endMs]).toEqual([true, 55_000]);
    expect([barrier!.hasEnd, barrier!.endMs]).toEqual([false, 48_000]);
    expect(model.externals[0]!.label).toBe("Ironbark, Dru on Tank, 0:52.0 to 1:04.0");
    expect(model.externals[0]!.listText).toBe("Ironbark, Dru → Tank");
  });

  it("packs overlapping raid defensives into rows", () => {
    expect(model.raid.map((c) => c.row)).toEqual([0, 1]);
    expect(model.raidRows).toBe(2);
    expect(castExtentEnd(model.raid[0]!, 100_000)).toBeGreaterThan(55_000);
  });

  it("draws offensives and personals only when the view asks", () => {
    const folded = visibleMarkers(model, { offensiveByCaster: false, personalPlayers: [] });
    const casts = (ms: typeof folded) => ms.filter((m) => m.lane === "cooldown").map((m) => (m as CooldownMark).spell);
    expect(casts(folded)).toEqual(["Bloodlust", "Rallying Cry", "Power Word: Barrier", "Ironbark", "Rebirth"]);
    expect(hiddenMarkers(model, folded).map((m) => m.spell)).toEqual([
      "Recklessness",
      "Innervate",
      "Shield Wall",
      "Ice Block",
    ]);
    const open = visibleMarkers(model, { offensiveByCaster: true, personalPlayers: ["Tank"] });
    expect(casts(open)).toContain("Recklessness");
    expect(casts(open)).toContain("Shield Wall");
    expect(casts(open)).not.toContain("Ice Block");
    expect(hiddenMarkers(model, open).map((m) => m.spell)).toEqual(["Innervate", "Ice Block"]);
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
    const rally = model.raid[0]!;
    expect(activeAt(rally, 45_000)).toBe(true);
    expect(activeAt(rally, 55_000)).toBe(true);
    expect(activeAt(rally, 55_001)).toBe(false);
    expect(activeAt(model.raid[1]!, 48_000)).toBe(true);
    expect(activeAt(model.raid[1]!, 48_001)).toBe(false);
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

  it("resolves an echo's ref to the merged cast's", () => {
    const data = lanes();
    data.cooldowns.push(
      cast({ t_ms: 70_000, spell_id: 10060, spell: "Power Infusion", caster: "Pri", category: "offensive", target: "external", recipient: "Mage", ref: `${R}:cd:10060:1` }),
      cast({ t_ms: 70_015, spell_id: 10060, spell: "Power Infusion", caster: "Pri", category: "offensive", target: "external", recipient: "Pri", ref: `${R}:cd:10060:2` }),
    );
    const merged = buildTimeline(data);
    expect(merged.offensive.filter((c) => c.spell === "Power Infusion")).toHaveLength(1);
    expect(canonicalRef(merged, `${R}:cd:10060:2`)).toBe(`${R}:cd:10060:1`);
    expect(canonicalRef(merged, `${R}:cd:871:1`)).toBe(`${R}:cd:871:1`);
    expect(linkedIds(merged, `${R}:cd:10060:2`)!.has(`${R}:cd:10060:1`)).toBe(true);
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
