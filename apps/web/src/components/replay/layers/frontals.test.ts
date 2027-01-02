import { describe, expect, it } from "vitest";

import { frontals } from "./frontals";
import { paint, type Painted } from "./testing/painted-floor";
import { AFTER_FINISH_MS } from "./shared";

/** From the boss due south, at player 1 (heading pi: the positions' -X). */
const aim = (more: Record<string, unknown> = {}) => ({
  event_ref: "ev:f", cast_ref: "ev:a", caster: { actor_id: 9, instance: null }, ability_id: 100, known_by: "melee_target",
  player_id: 1, start_ms: 2000, preview_from_ms: 2500, settled_from_ms: 5000, end_ms: 5000, settled_heading: Math.PI,
  ...more,
}); // prettier-ignore
const facing = { known_by: "facing", player_id: null, preview_from_ms: null };
const CONE = { 100: { cone: { angle_deg: 90, range_yd: 30 } } };

const at = (rows: unknown[], ms: number, mechanics: Record<number, unknown> = CONE, more: Parameters<typeof paint>[3] = {}) =>
  paint(frontals, { aims: rows, mechanics: { frontals: mechanics } }, ms, more)!;

const cones = (p: Painted) => p.paints.filter((x) => x.op === "fill" && x.style === "bad");
const dashed = (p: Painted) => p.paints.filter((x) => x.dash.length > 0);

describe("a frontal", () => {
  it("that follows its target is dashed until the finish, then a solid cone for a moment", () => {
    expect(at([aim()], 2499).paints).toEqual([]);
    for (const ms of [2500, 4999]) {
      const p = at([aim()], ms);
      expect(cones(p)).toEqual([]);
      expect(dashed(p)).toEqual(p.paints);
      // The line to the player, and a ring around them that no caster's disc covers.
      expect(p.paints.map((x) => x.at)).toEqual([[[200, 200], [200, 280]], [[200, 280]]]); // prettier-ignore
    }
    const settled = at([aim()], 5000);
    expect(cones(settled)).toHaveLength(1);
    expect(dashed(settled)).toEqual([]);
    expect(at([aim()], 5000 + AFTER_FINISH_MS).paints).toEqual([]);
  });
  it("read from facing shows nothing before the finish", () => {
    expect(at([aim(facing)], 4999).paints).toEqual([]);
    expect(cones(at([aim(facing)], 5000))).toHaveLength(1);
  });
  it("that locks its direction is solid from the moment it locks", () => {
    const locked = aim({ preview_from_ms: null, settled_from_ms: 2000 });
    expect(at([locked], 1999).paints).toEqual([]);
    for (const ms of [2000, 4000, 5000]) expect(cones(at([locked], ms))).toHaveLength(1);
  });
  it("points its cone along the heading, as wide and far as the file says", () => {
    const [from, ...arc] = cones(at([aim()], 5000))[0]!.at;
    expect(from).toEqual([200, 200]);
    for (const [x, y] of arc) expect(Math.hypot(x! - 200, y! - 200)).toBeCloseTo(120);
    // Due south is down the screen; 45 degrees either side.
    const side = 120 * Math.SQRT1_2;
    expect(arc[0]![1]).toBeCloseTo(200 + side);
    expect(arc.at(-1)![1]).toBeCloseTo(200 + side);
    expect(arc[0]![0]! + arc.at(-1)![0]!).toBeCloseTo(400);
    expect(arc[arc.length >> 1]![1]).toBeCloseTo(320);
  });
  it("fades after the finish, unless motion is reduced", () => {
    const half = 5000 + AFTER_FINISH_MS / 2;
    const outline = (p: Painted) => p.paints.find((x) => x.op === "stroke")!.alpha;
    expect(outline(at([aim()], half))).toBeCloseTo(0.5);
    expect(outline(at([aim()], half, CONE, { reducedMotion: true }))).toBe(1);
  });
  it("without a cone is a line to where its player stood, or an arrow when only facing tells", () => {
    const line = at([aim()], 5000, {});
    expect(cones(line)).toEqual([]);
    expect(line.paints.map((x) => x.at)).toEqual([[[200, 200], [200, 280]]]); // prettier-ignore
    const arrow = at([aim(facing)], 5000, {});
    expect(arrow.paints).toHaveLength(3); // the shaft and two sides of its head
    expect(arrow.paints[0]!.at[1]![1]).toBeCloseTo(260);
  });
  it("with no cast time has no bar, so it is labelled with its spell", () => {
    expect(at([aim()], 5000).labels).toEqual([]);
    expect(at([aim({ cast_ref: null, ability_id: 300 })], 5000, {}).labels.map((l) => l.text)).toEqual(["Breath"]);
  });
  it("with no aim in the scene is not drawn, however its cone is authored", () => {
    expect(paint(frontals, { aims: [], mechanics: { frontals: CONE }, casts: [{ ability_id: 100 }] }, 5000)).toBeNull();
  });
});
