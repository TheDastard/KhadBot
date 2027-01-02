import { describe, expect, it } from "vitest";

import { describeDistance, describePlaced, placeSelection } from "./floor/draw-selection";
import { buildMoments, type PullTimelineData } from "./moments/marks";
import { buildRefIndex, eventSelection, momentOf, resolveSelection, spotsVisibleAt } from "./selection";

const place = (x: number, y: number, uimap_id = 1) => ({ x, y, uimap_id, sample_age_ms: 0 });

const MECH = "ev:X:1:mech:prey";
const timeline = {
  ref: "ev:X:1:pull",
  pull_key: "X:1",
  duration_ms: 120_000,
  cutoff_ms: null,
  phases: [],
  damage_taken_per_s: [],
  healing_per_s: [],
  mechanics: [
    {
      ref: MECH,
      mechanic_id: "prey",
      name: "Circling Prey",
      cluster: 1,
      t_ms: 10_000,
      end_ms: 10_500,
      hits: 3,
      failures: 1,
      failed_players: ["Rhosyn"],
      blame_state: "alive",
      place: place(1, 1),
      failed_hits: [
        {
          event_ref: "ev:X:1:event:40",
          t_ms: 10_200,
          target: "Gisla",
          player: "Rhosyn",
          place: place(4, 4),
          distance_yd: 2.4,
          blamed_place: place(6, 4),
        },
      ],
    },
    {
      ref: MECH,
      mechanic_id: "prey",
      name: "Circling Prey",
      cluster: 2,
      t_ms: 40_000,
      end_ms: 40_000,
      hits: 1,
      failures: 0,
      failed_players: [],
      blame_state: null,
      place: null,
    },
  ],
  failures: [
    { t_ms: 55_000, mechanic_id: "bolt", player: null, target: null, ref: "ev:X:1:mech:bolt", failure: 1, event_ref: "ev:X:1:event:55", place: place(30, 30) },
    { t_ms: 70_000, mechanic_id: "bolt", player: null, target: null, ref: "ev:X:1:mech:bolt", failure: 2, event_ref: "ev:X:1:event:70", place: place(31, 30) },
    { t_ms: 60_000, mechanic_id: "curse", player: "Ann", target: "Ann", ref: "ev:X:1:mech:curse", failure: 1, event_ref: "ev:X:1:event:60", place: null },
  ],
  deaths: [
    { t_ms: 80_000, name: "Quill", after_cutoff: false, ref: "ev:X:1:death:1", personals_ready: [], place: place(7, 8) },
    { t_ms: 90_000, name: "Bo", after_cutoff: false, ref: "ev:X:1:death:2", personals_ready: [], place: null },
  ],
  cooldowns: [
    {
      t_ms: 5_000,
      spell_id: 1,
      spell: "Rallying Cry",
      category: "defensive",
      caster: "Brannoc",
      ref: "ev:X:1:cd:1:1",
      target: "raid",
      role: null,
      end_ms: null,
      recipient: null,
    },
  ],
  windows: [],
  burns: [],
  dispels: [
    {
      event_ref: "ev:X:1:event:77",
      t_ms: 66_000,
      aura_id: 2,
      aura: "Stone Venom",
      applied_ms: null,
      player: "Kestrel",
      dispeller: "Ceyla",
      spell_id: 3,
      spell: "Purify",
    },
  ],
} as unknown as PullTimelineData;

const index = buildRefIndex(timeline, (id) => `name:${id}`);
const view = { toScreen: (x: number, y: number): [number, number] => [x * 10, y * 10] };

describe("resolveSelection: every placed kind opens at its spot", () => {
  it("a cluster: its first hit, its failed hit and the player charged", () => {
    const s = resolveSelection(index, MECH, 1, null)!;
    expect(s).toMatchObject({ kind: "cluster", tMs: 10_000, cluster: 1, label: "Circling Prey" });
    expect(s.spots.map((p) => [p.role, p.place.x, p.place.y])).toEqual([
      ["hit", 1, 1],
      ["failed", 4, 4],
      ["blamed", 6, 4],
    ]);
    expect(s.involved.sort()).toEqual(["Gisla", "Rhosyn"]);
  });

  it("a failed hit, by its event ref", () => {
    const s = resolveSelection(index, "ev:X:1:event:40", null, null)!;
    expect(s).toMatchObject({ kind: "failed-hit", tMs: 10_200 });
    expect(s.spots.map((p) => p.role)).toEqual(["failed", "blamed"]);
  });

  it("a death, at the player's sample, and one without a sample has a time but no spot", () => {
    expect(resolveSelection(index, "ev:X:1:death:1", null, null)).toMatchObject({
      kind: "death",
      tMs: 80_000,
      spots: [{ role: "death", place: place(7, 8), label: "Quill" }],
      involved: ["Quill"],
    });
    expect(resolveSelection(index, "ev:X:1:death:2", null, null)).toMatchObject({ tMs: 90_000, spots: [] });
  });

  it("an enemy cast failure, at the caster: the one at the playhead, else the earliest", () => {
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, 70_200)).toMatchObject({ kind: "cast", tMs: 70_000 });
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, 10_000)).toMatchObject({ kind: "cast", tMs: 55_000 });
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, null)!.spots[0]!.place).toEqual(place(30, 30));
  });

  it("an enemy cast failure named by its failure outside clusters (`?f`), wherever the playhead is", () => {
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, 10_000, 2)).toMatchObject({ kind: "cast", tMs: 70_000, failure: 2 });
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, 70_000, 1)).toMatchObject({ tMs: 55_000, failure: 1 });
    // A number the mechanic doesn't have falls back to the playhead.
    expect(resolveSelection(index, "ev:X:1:mech:bolt", null, 70_000, 9)).toMatchObject({ tMs: 70_000 });
  });

  it("a mechanic's ref without a cluster is its earliest record", () => {
    expect(resolveSelection(index, MECH, null, null)).toMatchObject({ cluster: 1, tMs: 10_000 });
    expect(resolveSelection(index, MECH, 2, null)).toMatchObject({ cluster: 2, tMs: 40_000, spots: [] });
  });

  it("records without a place jump in time only", () => {
    expect(resolveSelection(index, "ev:X:1:mech:curse", null, null)).toMatchObject({ kind: "failure", tMs: 60_000, spots: [] });
    expect(resolveSelection(index, "ev:X:1:cd:1:1", null, null)).toMatchObject({ kind: "cooldown", tMs: 5_000, spots: [], involved: ["Brannoc"] });
    expect(resolveSelection(index, "ev:X:1:event:77", null, null)).toMatchObject({ kind: "dispel", tMs: 66_000, involved: ["Kestrel", "Ceyla"] });
  });

  it("is null for no ref or one the timeline doesn't hold; an event's evidence gives a time", () => {
    expect(resolveSelection(index, null, null, null)).toBeNull();
    expect(resolveSelection(index, "ev:X:1:event:5", null, null)).toBeNull();
    expect(eventSelection({ ref: "ev:X:1:event:5", t_ms: 33_000, type: "damage", ability: "Swirl", target: "Ann", source: "Boss" })).toMatchObject({
      kind: "event",
      tMs: 33_000,
      label: "Swirl",
      spots: [],
    });
  });
});

describe("placeSelection", () => {
  it("draws the record's distance, not the drawn line's length", () => {
    const s = resolveSelection(index, MECH, 1, null)!;
    const placed = placeSelection(s, 10_000, 1, view, true)!;
    // The line from (4,4) to (6,4) is 2 yd long; the rule measured 2.4 yd, and that is what is written.
    expect(placed.line).toEqual({ x1: 40, y1: 40, x2: 60, y2: 40 });
    expect(describeDistance(placed)).toBe(`${timeline.mechanics[0]!.failed_hits![0]!.distance_yd!.toFixed(1)} yd`);
    expect(JSON.parse(describePlaced(placed))).toEqual([
      { role: "hit", x: 10, y: 10 },
      { role: "failed", x: 40, y: 40 },
      { role: "blamed", x: 60, y: 40 },
    ]);
  });

  it("leaves out the distance with the judged layer off, other floors, and moments out of reach", () => {
    const s = resolveSelection(index, MECH, 1, null)!;
    expect(placeSelection(s, 10_000, 1, view, false)!.distance).toBeNull();
    expect(placeSelection(s, 10_000, 2, view, true)).toBeNull();
    expect(placeSelection(s, 20_000, 1, view, true)).toBeNull();
    expect(spotsVisibleAt(s, 9_000)).toBe(true);
    expect(spotsVisibleAt(s, 8_999)).toBe(false);
    expect(spotsVisibleAt(s, 15_000)).toBe(true);
    expect(placeSelection(null, 0, 1, view, true)).toBeNull();
  });
});

describe("momentOf", () => {
  const moments = buildMoments(timeline, [{ id: "f1", claim: "Prey is missed", refs: [MECH] }]);

  it("is the record's own row, not a finding citing it", () => {
    const s = resolveSelection(index, MECH, 1, null);
    expect(momentOf(moments, MECH, 1, s, null)?.kind).toBe("failure");
  });

  it("keeps the row picked while it names the selected ref", () => {
    const finding = moments.find((m) => m.kind === "finding")!;
    expect(momentOf(moments, MECH, null, null, finding)).toBe(finding);
    expect(momentOf(moments, "ev:X:1:death:1", null, null, finding)?.kind).toBe("death");
  });

  it("picks the cast at the selection's moment", () => {
    const s = resolveSelection(index, "ev:X:1:mech:bolt", null, 70_000);
    expect(momentOf(moments, "ev:X:1:mech:bolt", null, s, null)?.tMs).toBe(70_000);
    expect(momentOf(moments, null, null, s, null)).toBeNull();
  });

  it("picks the cast its failure outside clusters names", () => {
    const s = resolveSelection(index, "ev:X:1:mech:bolt", null, null, 2);
    expect(momentOf(moments, "ev:X:1:mech:bolt", null, s, null, 2)).toMatchObject({ tMs: 70_000, failure: 2 });
    const first = moments.find((m) => m.ref === "ev:X:1:mech:bolt" && m.failure === 1)!;
    // A picked row of the other cast no longer names the selection.
    expect(momentOf(moments, "ev:X:1:mech:bolt", null, s, first, 2)?.tMs).toBe(70_000);
  });
});
