// apps/web/src/components/replay/layers/feed.test.ts

import { describe, expect, it } from "vitest";

import { PLACE_NOT_KNOWN } from "../wording";

import { entriesOf, feed, LINE_MS, linesAt, MAX_LINES } from "./feed";
import type { SceneData } from "./layer";
import { drawAt, makeSource } from "./testing/test-frame";

const to = (actor_id: number) => ({ actor_id, instance: null });
const use = (t_ms: number, ability_id: number, by: number, target: number | null = null, ref = `u${t_ms}`) => ({
  event_ref: ref, t_ms, ability_id, by, target: target === null ? null : to(target),
}); // prettier-ignore
const placed = (ref: string, t_ms: number, ability_id: number, place: string, spots: unknown[] = []) => ({
  event_ref: ref, t_ms, ability_id, by: 1, place, spots,
}); // prettier-ignore

const source = (scene: Record<string, unknown>) =>
  makeSource([1, 2, 3, 4, 5], {
    utility: [], placed: [], grips: [], dispels: [], control: [], enemy_control: [], ...scene,
  } as unknown as Partial<SceneData>); // prettier-ignore
const words = (scene: Record<string, unknown>, ms = 1000) => linesAt(entriesOf(source(scene)), ms).map((l) => l.words);

describe("the utility feed", () => {
  it("says who did what, and on whom", () => {
    expect(words({ utility: [use(100, 7, 2, 3), use(200, 8, 1)] })).toEqual(["P1: Spell 8", "P2: Spell 7, P3"]);
    expect(words({ grips: [{ event_ref: "g", t_ms: 0, ability_id: 9, by: 2, target: to(3) }] })).toEqual(["P2: Spell 9, P3"]);
  });

  it("has a line for every placed spell without a spot, saying when the place isn't known", () => {
    const rows = [
      placed("a", 100, 1, "unknown"),
      placed("b", 200, 2, "wide"),
      placed("c", 300, 3, "unknown"),
      placed("d", 400, 4, "known", [{}]),
    ];
    // One of them is also a utility cast: one line, not two.
    const lines = words({ placed: rows, utility: [use(100, 1, 1, null, "a")] });
    expect(lines).toEqual(["P1: Spell 4", `P1: Spell 3, ${PLACE_NOT_KNOWN}`, "P1: Spell 2", `P1: Spell 1, ${PLACE_NOT_KNOWN}`]);
  });

  it("says a dispel only when it took three or more", () => {
    const d = (n: number, t_ms: number) => ({ event_ref: `d${t_ms}`, t_ms, ability_id: 5, by: 1, removed: Array(n).fill({}) });
    expect(words({ dispels: [d(1, 0), d(4, 10)] })).toEqual(["P1: Spell 5, 4 removed"]);
  });

  it("counts who one cast of crowd control caught, as the log has them", () => {
    const hold = (start_ms: number, player_id: number, cast = 0) => ({ ability_id: 6, by: 1, player_id, start_ms, cast });
    const scene = { control: [hold(100, 2), hold(500, 3), hold(500, 3), hold(2000, 4, 1)] };
    expect(words(scene, 200)).toEqual(["P1: Spell 6, 1 caught"]);
    expect(words(scene, 2100)).toEqual(["P1: Spell 6, 1 caught", "P1: Spell 6, 2 caught"]);
  });

  it("leaves out crowd control on a boss and a placed spell's own aura", () => {
    const s = source({
      placed: [placed("a", 100, 1, "unknown")],
      enemy_control: [
        { ability_id: 6, by: 2, unit: to(9), start_ms: 0, cast: 0 },
        { ability_id: 1, by: 2, unit: to(8), start_ms: 0, cast: 1 },
      ],
    });
    const boss = new Map(s.units).set("9", { kind: "npc", boss: true } as never);
    expect(entriesOf({ ...s, units: boss }).map((e) => e.words)).toEqual([`P1: Spell 1, ${PLACE_NOT_KNOWN}`]);
  });

  it("keeps a line for 4.5 s, newest first, six at most, the same words once", () => {
    const entries = entriesOf(source({ utility: [1, 2, 3, 4, 5, 6, 7, 7].map((id, i) => use(i * 100, id, 1)) }));
    const lines = linesAt(entries, 1000);
    expect(lines).toHaveLength(MAX_LINES);
    expect(lines.map((l) => l.words).slice(0, 2)).toEqual(["P1: Spell 7", "P1: Spell 6"]);
    expect(linesAt(entries, LINE_MS - 1)).toHaveLength(MAX_LINES);
    expect(linesAt(entries, 700 + LINE_MS)).toEqual([]);
    expect(linesAt(entries, -1)).toEqual([]);
  });

  const six = () => feed.prepare(source({ utility: [1, 2, 3, 4, 5, 6].map((id) => use(id, id, 1)) }));

  it("stacks its lines up from the bottom left, the newest lowest, fewer on a small floor, nothing on the floor", () => {
    const d = drawAt(six(), 100);
    expect(d.solids.map((b) => [b.x, b.y])).toEqual([0, 1, 2, 3, 4, 5].map((i) => [10, 566 - 26 * i]));
    expect(d.texts[0]).toContain("P1: Spell 6");
    expect(d.labels).toEqual([]);
    expect(d.calls.filter((c) => c.startsWith("arc(") || c.startsWith("lineTo("))).toEqual([]);
    expect(drawAt(six(), 100, {}, { height: 160 }).solids).toHaveLength(3);
  });

  it("steps past what is already there, and stops at the top", () => {
    // Something over the second line's place, as the kick list is on a small floor.
    const free = (b: { y: number }) => b.y !== 540;
    expect(drawAt(six(), 100, {}, { free }).solids.map((b) => b.y).slice(0, 3)).toEqual([566, 514, 488]);
    expect(drawAt(six(), 100, {}, { free: (b) => b.y > 500 }).solids.map((b) => b.y)).toEqual([566, 540, 514]);
  });

  it("is null for a pull with nothing to say", () => {
    expect(feed.prepare(source({}))).toBeNull();
  });
});
