import { describe, expect, it } from "vitest";

import { marked, marksOf } from "./marked";
import { debuff, dispel, DURATION_MS, made, on } from "./marked-test-scene";
import { frameAt, radii } from "./utility-test-frame";

const waves = { "5": debuff() };
const draw = (from: ReturnType<typeof made>, ms: number) => frameAt(marked, from, ms);
/** The countdown's sweep, as the share of a full turn the ring's arc covers. */
const sweep = (calls: readonly string[]) => {
  const [, , , from, to] = calls.findLast((c) => c.startsWith("arc("))!.slice(4, -1).split(",").map(Number);
  return Math.round(((to! - from!) / (Math.PI * 2)) * 100) / 100;
};
const words = (from: ReturnType<typeof made>, ms: number) =>
  draw(from, ms).labels.map((l) => [l.what, l.detail && typeof l.detail === "object" ? l.detail.leftMs : (l.detail ?? null)]);

describe("a marked player", () => {
  const one = made({ debuffs: waves, held: { 1: [on(5, 1000, 7000)] } });

  it("has a ring that runs down over the normal length, named for what comes next", () => {
    expect(words(one, 2500)).toEqual([["Waves", 4500]]);
    expect(sweep(draw(one, 2500).calls)).toBe(0.75);
    expect(radii(draw(one, 2500).calls)).toEqual([15]);
    expect(draw(one, 999).labels).toEqual([]);
  });

  it("never counts to the logged end: one removed early reads the same until it is gone", () => {
    const early = made({ debuffs: waves, held: { 1: [on(5, 1000, 3000)] } });
    expect(words(early, 2999)).toEqual(words(one, 2999));
    expect(draw(early, 2999).calls).toEqual(draw(one, 2999).calls);
  });

  it("breaks off as Ended early when it goes before its length", () => {
    const early = made({ debuffs: waves, held: { 1: [on(5, 1000, 3000)] } });
    expect(words(early, 3000)).toEqual([["Ended early", null]]);
    expect(draw(early, 3000).calls).toContain("setLineDash(6,5)");
    expect(draw(early, 4200).labels).toEqual([]);
    expect(words(one, 7000)).toEqual([]);
  });

  it("says nothing of one its carrier's death ended", () => {
    const dead = (at: number) => made({ debuffs: waves, held: { 1: [on(5, 1000, 3000)] }, deaths: { 1: [at] } });
    for (const at of [2850, 3000, 3150]) {
      expect(marksOf(dead(at))[0]!.ending).toBeNull();
      expect(draw(dead(at), 3300).labels).toEqual([]);
    }
  });

  it("says nothing of one dispelled, put straight back on, or still on at the pull's end", () => {
    const dispelled = made({ debuffs: waves, held: { 1: [on(5, 1000, 3000)] }, dispels: [dispel(3000, [[1, 5]])] });
    const again = made({ debuffs: waves, held: { 1: [on(5, 1000, 3000), on(5, 3000, 9000)] } });
    const cut = made({ debuffs: waves, held: { 1: [on(5, DURATION_MS - 2000, DURATION_MS)] } });
    expect([dispelled, again, cut].map((s) => marksOf(s)[0]!.ending)).toEqual([null, null, null]);
  });

  it("shows no number once it is past its length or has been reapplied", () => {
    const long = made({ debuffs: waves, held: { 1: [on(5, 1000, 12_000)] } });
    expect(words(long, 7300)).toEqual([["Waves", 0]]);
    expect(words(long, 7600)).toEqual([["Waves", null]]);
    expect(sweep(draw(long, 7600).calls)).toBe(1);
    const stacked = made({ debuffs: waves, held: { 1: [on(5, 1000, 9000, [[1000, 1], [3000, 2]])] } });
    expect(words(stacked, 2999)).toEqual([["Waves", 4001]]);
    expect(words(stacked, 3000)).toEqual([["Waves", null]]);
    expect(words(stacked, 8000)).toEqual([["Waves", null]]);
    expect(marksOf(stacked)[0]!.ending).toBeNull();
  });

  it("counts up with a full ring when there is no length, and says nothing when it goes", () => {
    const open = made({ debuffs: { "5": debuff({ lasts_ms: null, no_fixed_length: true }) }, held: { 1: [on(5, 1000, 9000)] } });
    expect(words(open, 5200)).toEqual([["Waves: Up 4.2 s", null]]);
    expect(sweep(draw(open, 5200).calls)).toBe(1);
    expect(draw(open, 9100).labels).toEqual([]);
  });

  it("draws the circle a sourced radius reaches", () => {
    const wide = made({
      debuffs: { "5": debuff({ radius: { yd: 40, source: "made up", verified: false } }) },
      held: { 1: [on(5, 1000, 7000)] },
    });
    expect(radii(draw(wide, 2000).calls)).toEqual([40, 15]);
  });

  it("is only ringed while more than five have the mechanic, and stays so", () => {
    const six = (n: number) =>
      made({ debuffs: waves, held: Object.fromEntries(Array.from({ length: n }, (_, i) => [i + 1, [on(5, 1000, i < 2 ? 3000 : 7000)]])) });
    expect(draw(six(5), 2000).labels).toHaveLength(5);
    expect(draw(six(6), 2000).labels).toEqual([]);
    expect(radii(draw(six(6), 2000).calls)).toHaveLength(6);
    expect(draw(six(6), 4000).labels).toEqual([]); // four left, and no words for the two that ended early
  });

  it("is named until the sixth lands, not before it did", () => {
    const later = made({
      debuffs: waves,
      held: Object.fromEntries(Array.from({ length: 6 }, (_, i) => [i + 1, [on(5, i < 5 ? 1000 : 2000, 7000)]])),
    });
    expect(draw(later, 1500).labels).toHaveLength(5);
    expect(draw(later, 2000).labels).toEqual([]);
  });

  it("nests a second ring on the same player", () => {
    const two = made({ debuffs: { "5": debuff(), "6": debuff({ mechanic_id: "other" }) }, held: { 1: [on(5, 1000, 7000), on(6, 1500, 7500)] } });
    expect(radii(draw(two, 2000).calls)).toEqual([15, 20]);
  });

  it("makes room for a ring round a boss's target, or one stack short of a limit", () => {
    const hold = { event_ref: "h", boss: { actor_id: 90, instance: 1 }, player_id: 1, start_ms: 1000, end_ms: 3000 };
    const stack = { event_ref: "l", player_id: 1, stacks: 8, limit: 9, outcome: "kills", verified: true, start_ms: 2000, end_ms: 4000 };
    const scene = { holds: [hold], lethal: [stack, { ...stack, event_ref: "far", stacks: 2, start_ms: 4000, end_ms: 6000 }] };
    const from = made({ debuffs: waves, held: { 1: [on(5, 1000, 7000)] }, scene: scene as Parameters<typeof made>[0]["scene"] });
    expect([1500, 2500, 3500, 5000].map((ms) => radii(draw(from, ms).calls)[0])).toEqual([17, 21, 21, 15]);
  });

  it("goes outside the crowd-control ring round its player", () => {
    const control = { player_id: 1, ability_id: 7, effect: "stun", start_ms: 2000, end_ms: null };
    const from = made({ debuffs: waves, held: { 1: [on(5, 1000, 7000)] }, scene: { control: [control] } as unknown as Parameters<typeof made>[0]["scene"] });
    expect([1500, 2500].map((ms) => radii(draw(from, ms).calls)[0])).toEqual([15, 23]);
  });

  it("leaves to other layers what they draw: stacks to a limit, tank stacks, merges and what is dispelled", () => {
    const debuffs = {
      "1": debuff({ stack_limit: { stacks: 9, outcome: "kills", burst_id: null, source: "made up", verified: false } }),
      "2": debuff({ tank_stacks: { label: "Fangs", limit: 1 } }),
      "3": debuff(),
      "4": debuff({ dispellable: true }),
      "6": debuff({ then: null }),
    };
    const from = made({
      debuffs,
      held: { 1: [1, 2, 3, 4, 6, 7].map((id) => on(id, 1000, 7000)) },
      scene: { merges: [{ ability_id: 3 }] as ReturnType<typeof made>["scene"]["merges"] },
    });
    expect(draw(from, 2000).prepared).toBeNull();
  });

  it("is not drawn on a dead player", () => {
    const dead = made({ debuffs: waves, held: { 1: [on(5, 1000, 7000)] }, deaths: { 1: [60_000] } });
    const gone = { ...dead, units: new Map([...dead.units].map(([k, u]) => [k, { ...u, deaths: [1500], track: { ...u.track, t_ms: [0], x: [100], y: [0], uimap_id: [1] } }])) };
    expect(draw(gone, 2000).labels).toEqual([]);
  });
});
