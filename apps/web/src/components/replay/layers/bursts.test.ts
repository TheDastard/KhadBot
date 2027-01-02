import { describe, expect, it } from "vitest";

import { bursts } from "./bursts";
import type { SceneData } from "./layer";
import { frameAt, radii, source, walker } from "./testing/utility-test-frame";

type Burst = SceneData["bursts"][number];

const boss = walker("9", "npc", Array.from({ length: 100 }, () => [100, 100] as const));
const player = walker("1", "player", Array.from({ length: 100 }, () => [130, 100] as const));
const burst = (o: Partial<Burst> = {}): Burst => ({
  event_ref: `ev:${o.t_ms ?? 1000}`, t_ms: 1000, ability_id: 5, mechanic_id: null, hit: [1], damage: 3_200_000, pulses: 1,
  until_ms: o.t_ms ?? 1000, source: "boss", sources: [{ actor_id: 9, instance: null }], at: null, ...o,
}); // prettier-ignore
const scene = (...rows: Burst[]) => source({ bursts: rows }, [boss, player]);
const draw = (rows: Burst[], ms: number, reducedMotion = false) => frameAt(bursts, scene(...rows), ms, { reducedMotion });

describe("raid bursts", () => {
  it("pulse out from the source and name the spell, the hits and the damage", () => {
    const early = draw([burst()], 1100);
    const later = draw([burst()], 1900);
    expect(early.labels).toMatchObject([{ what: "S5", detail: "1 hit, 3.2M", tone: "warn", x: 100, y: 100 }]);
    expect(Math.max(...radii(later.calls))).toBeGreaterThan(Math.max(...radii(early.calls)));
  });
  it("draw nothing before they happen or once they are over", () => {
    for (const ms of [999, 2700]) expect(draw([burst()], ms).calls).toEqual([]);
  });
  it("leave a burst with no known source alone, though the log places one", () => {
    const unknown = burst({ source: "unknown", sources: [], at: { x: 1, y: 1, uimap_id: 1 } });
    expect(frameAt(bursts, scene(unknown), 1100).prepared).toBeNull();
  });
  it("use the burst's own place for a source the positions don't have", () => {
    const gone = burst({ sources: [{ actor_id: 77, instance: 1 }], at: { x: 40, y: 50, uimap_id: 1 } });
    expect(draw([gone], 1100).labels).toMatchObject([{ x: 40, y: 50 }]);
    expect(draw([{ ...gone, at: null }], 1100).labels).toEqual([]);
  });
  it("name an add with the spell", () => {
    expect(draw([burst({ source: "add" })], 1100).texts).toEqual(["S5 (N9)"]);
  });
  it("flash a hit player as the wave reaches them", () => {
    const rings = (ms: number) => radii(draw([burst()], ms).calls).filter((r) => r === 13).length;
    expect([rings(1010), rings(1025), rings(1600)]).toEqual([0, 1, 0]);
  });
  it("pulse the beats of a steady one small and unnamed, each no earlier than it came", () => {
    const beats = burst({ pulses: 3, until_ms: 9000 });
    expect(draw([beats], 4999).calls).toEqual([]);
    const beat = draw([beats], 5100);
    expect(beat.texts).toEqual([]);
    expect(Math.max(...radii(beat.calls))).toBeLessThan(30);
  });
  it("keep a spell coming again from one source small for a while, then name it afresh", () => {
    const rows = [burst(), burst({ t_ms: 4000 }), burst({ t_ms: 7000 })];
    expect(draw(rows, 4100).texts).toEqual([]);
    expect(Math.max(...radii(draw(rows, 4100).calls))).toBeLessThan(30);
    expect(draw(rows, 7100).texts).toEqual(["S5"]);
  });
  it("write one name for a spell going off at several sources together, held until the last wave ends", () => {
    const other = burst({ t_ms: 2000, event_ref: "ev:2", sources: [{ actor_id: 1, instance: null }], source: "player" });
    const rows = [burst(), other];
    expect(draw(rows, 2100).texts).toEqual(["S5"]);
    expect(Math.max(...radii(draw(rows, 2100).calls))).toBeGreaterThan(100);
    expect(draw(rows, 3650).texts).toEqual(["S5"]);
    expect(draw(rows, 3750).texts).toEqual([]);
  });
  it("show still rings in place of the wave when motion is off", () => {
    const at = (ms: number) => radii(draw([burst()], ms, true).calls);
    expect(at(1100)).toEqual(at(2000));
    expect(at(1100)).toContain(22);
    const beat = (ms: number) => radii(draw([burst({ pulses: 2, until_ms: 5000 })], ms, true).calls);
    expect(beat(5050)).toEqual(beat(5700));
  });
});
