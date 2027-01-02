import { describe, expect, it } from "vitest";

import type { SceneData } from "./layer";
import { soaks } from "./soaks";
import { drawAt, makeSource } from "./testing/test-frame";

type Soak = SceneData["soaks"][number];
type Hit = SceneData["vulnerable"][number];

const spot = (x: number, y: number) => ({ x, y, uimap_id: 1 });
const player = (id: number, x: number, y: number) => ({ event_ref: `ev:${id}:${x}`, player_id: id, at: spot(x, y), killed: false });
const landing = (t_ms: number, players: ReturnType<typeof player>[], o: { short?: boolean; over_soaked?: boolean } = {}) =>
  ({ t_ms, players, short: false, over_soaked: false, ...o });
const miss = (t_ms: number) => ({ event_ref: `ev:miss:${t_ms}`, t_ms });
const soak = (o: Partial<Soak>): Soak => ({
  event_ref: "ev:cast", mechanic_id: "orbs", name: "Orbs", shared: false, needed: null, max_players: null,
  start_ms: 0, end_ms: 3000, landings: [], missed: [], ...o,
}); // prettier-ignore
const hit = (o: Partial<Hit>): Hit => ({
  event_ref: "ev:hit", t_ms: 1000, player_id: 1, at: spot(100, 100), mechanic_id: "orbs", ability_id: 5,
  aura_ability_id: 7, stacks: 1, immune: false, killed: false, soak_ref: null, ...o,
}); // prettier-ignore

const layer = (list: Soak[], vulnerable: Hit[] = []) => soaks.prepare(makeSource([1, 2, 3], { soaks: list, vulnerable }));
const AT = { 1: { x: 100, y: 100 }, 2: { x: 120, y: 100 }, 3: { x: 300, y: 300 } };

describe("soaks", () => {
  it("draws nothing for a pull without soaks or vulnerable hits", () => {
    expect(layer([])).toBeNull();
  });

  const orbs = layer([soak({ landings: [landing(1000, [player(1, 100, 100)]), landing(3000, [player(2, 200, 200)])] })]);

  it("shows nothing before the log had it", () => {
    const d = drawAt(orbs, 999, AT);
    expect([d.said, d.texts, d.calls.filter((c) => c.startsWith("arc"))]).toEqual([[], [], []]);
  });

  it("ticks where each landed, names who took it for a moment, and counts them", () => {
    const d = drawAt(orbs, 1100, AT);
    expect(d.said).toEqual(["Soaked: P1"]);
    expect(d.calls.some((c) => c.startsWith("arc(100,100,7.5,"))).toBe(true);
    expect(d.calls.some((c) => c.startsWith("arc(200,200,"))).toBe(false); // not landed yet
    expect(d.texts).toEqual(["Orbs", "Soaked: 1"]);
    const later = drawAt(orbs, 2600, AT);
    expect(later.said).toEqual([]);
    expect(later.calls.some((c) => c.startsWith("arc(100,100,7.5,"))).toBe(true);
    expect(drawAt(orbs, 3000 + 5001, AT).calls).toEqual([]); // the box and ticks leave
  });

  it("counts the missed on the mechanic as they are recorded, with no place on the floor", () => {
    const missed = layer([soak({ landings: [landing(1000, [player(1, 100, 100)])], missed: [miss(2000), miss(2500)] })]);
    expect(drawAt(missed, 1500, AT).texts).toEqual(["Orbs", "Soaked: 1"]);
    expect(drawAt(missed, 2200, AT).texts).toEqual(["Orbs", "Soaked: 1", "Missed: 1"]);
    const d = drawAt(missed, 2600, AT);
    expect(d.texts).toEqual(["Orbs", "Soaked: 1", "Missed: 2"]);
    expect(d.calls.filter((c) => c.startsWith("arc(")).every((c) => c.startsWith("arc(100,100,"))).toBe(true);
  });

  it("says how many were in a shared hit that wanted more or fewer", () => {
    const short = layer([soak({ name: "Cut", shared: true, needed: 5, landings: [landing(1000, [player(1, 100, 100), player(2, 120, 100)], { short: true })] })]);
    const d = drawAt(short, 1100, AT);
    expect(d.said).toEqual(["2 in, 5 needed"]);
    expect(d.labels[0]).toMatchObject({ tone: "bad" });
    expect(d.texts).toContain("Short: 1");
    const over = layer([soak({ shared: true, max_players: 1, landings: [landing(1000, [player(1, 100, 100), player(2, 120, 100)], { over_soaked: true })] })]);
    expect(drawAt(over, 1100, AT).said).toEqual(["2 in, 1 needed"]);
    expect(drawAt(over, 1100, AT).texts).toContain("Too many: 1");
  });

  it("ticks a shared hit at the middle of those in it, dashed, being worked out", () => {
    const group = layer([soak({ shared: true, landings: [landing(1000, [player(1, 100, 100), player(2, 120, 100)])] })]);
    const d = drawAt(group, 2600, AT);
    const at = d.calls.findIndex((c) => c.startsWith("arc(110,100,7.5,"));
    expect(at).toBeGreaterThan(-1);
    expect(d.calls.slice(at).find((c) => c.startsWith("setLineDash"))).toBe("setLineDash(6,5)");
    expect(d.texts).toEqual([]); // one clean shared hit says it on the floor: no box
    expect(drawAt(group, 1100, AT).said).toEqual(["Strike 1: 2 in"]);
  });

  it("circles a small group, and leaves a large one its rings and count", () => {
    const of = (n: number) => {
      const ids = Array.from({ length: n }, (_, i) => i + 1);
      const at = Object.fromEntries(ids.map((id) => [id, { x: 100 + 10 * id, y: 100 + 5 * id }]));
      const players = ids.map((id) => player(id, at[id]!.x, at[id]!.y));
      const prepared = soaks.prepare(makeSource(ids, { soaks: [soak({ shared: true, needed: 5, landings: [landing(1000, players)] })] }));
      return drawAt(prepared, 1100, at);
    };
    // Every circle that isn't a player's ring (13 px) or the tick (7.5 px).
    const circles = (calls: string[]) => calls.filter((c) => c.startsWith("arc(") && !/,(13|7\.5),/.test(c));
    expect(circles(of(6).calls)).not.toEqual([]);
    const large = of(7);
    expect(circles(large.calls)).toEqual([]);
    expect(large.calls.filter((c) => c.startsWith("arc(") && c.split(",")[2] === "13")).toHaveLength(7);
    expect(large.said).toEqual(["7 in, 5 needed"]);
    expect(large.labels[0]!.y).toBe(105); // the topmost of the group
  });

  it("names the one player of a shared hit that only one should take", () => {
    const lone = layer([soak({ shared: true, max_players: 1, landings: [landing(1000, [player(1, 100, 100)])] })]);
    expect(drawAt(lone, 1100, AT).said).toEqual(["Soaked: P1"]);
  });

  it("marks a hit while vulnerable by the debuff's name, and says died only once it did", () => {
    const vulnerable = layer([], [hit({ killed: true })]);
    expect(drawAt(vulnerable, 999, AT).said).toEqual([]);
    expect(drawAt(vulnerable, 1200, AT).said).toEqual(["Hit with Spell 7"]);
    expect(drawAt(vulnerable, 1600, { 1: { x: 100, y: 100, dead: true } }).said).toEqual(["Hit with Spell 7: Died"]);
    expect(drawAt(vulnerable, 4600, AT).said).toEqual([]);
  });

  it("leaves out a hit an immunity stopped", () => {
    expect(layer([], [hit({ immune: true })])).toBeNull();
  });

  it("boxes only the latest mechanic on a small floor", () => {
    const two = layer([
      soak({ name: "Orbs", landings: [landing(1000, [player(1, 100, 100)])] }),
      soak({ name: "Pools", event_ref: "ev:2", landings: [landing(1200, [player(2, 200, 200)])] }),
    ]);
    expect(drawAt(two, 1500, AT).texts).toEqual(["Orbs", "Soaked: 1", "Pools", "Soaked: 1"]);
    expect(drawAt(two, 1500, AT, { width: 446 }).texts).toEqual(["Pools", "Soaked: 1"]);
  });

  it("adds the hits on vulnerable players to the mechanic's box", () => {
    const list = [soak({ shared: true, landings: [landing(900, [player(1, 100, 100)])] })];
    const both = layer(list, [hit({ soak_ref: "ev:cast" })]);
    expect(drawAt(both, 1100, AT).texts).toEqual(["Orbs", "Strikes: 1", "Hit with Spell 7: 1"]);
  });

  it("counts a hit in the soak that lists it, not in an earlier cast's box still up", () => {
    const twice = layer(
      [
        soak({ event_ref: "ev:first", shared: true, landings: [landing(1000, [player(1, 100, 100)])] }),
        soak({ event_ref: "ev:second", shared: true, landings: [landing(5000, [player(1, 100, 100)])] }),
      ],
      [hit({ t_ms: 5000, soak_ref: "ev:second" })],
    );
    // The first cast's box would say something had it counted the hit: a lone clean strike alone has none.
    expect(drawAt(twice, 5500, AT).texts).toEqual(["Orbs", "Strikes: 1", "Hit with Spell 7: 1"]);
  });

  it("rings and names a hit that no landing lists, and counts it in no box", () => {
    const list = [soak({ landings: [landing(900, [player(2, 120, 100)])] })];
    const d = drawAt(layer(list, [hit({})]), 1100, AT);
    expect(d.said).toContain("Hit with Spell 7");
    expect(d.calls.some((c) => c.startsWith("arc(100,100,15,"))).toBe(true);
    expect(d.texts).toEqual(["Orbs", "Soaked: 1"]);
  });
});
