// apps/web/src/components/replay/layers/followed.test.ts

import { describe, expect, it } from "vitest";

import { followed, RECENT, recentRows, TARGET_MS, UNFINISHED_MS } from "./followed";
import type { PlayerCastsData } from "./layer";
import { drawAt, makeSource } from "./testing/test-frame";

type Cast = PlayerCastsData["casts"][number];

const cast = (t_ms: number, ability_id: number, o: Partial<Cast> = {}): Cast => ({
  event_ref: `ev:${t_ms}`, t_ms, ability_id, end_ms: null, ended: "instant", target: null, ...o,
}); // prettier-ignore
const to = (actor_id: number) => ({ actor_id, instance: null });

const casts: Cast[] = [
  cast(1000, 1, { ended: "finished", end_ms: 3000, target: to(2) }),
  cast(5000, 2, { target: to(2) }),
  cast(6000, 3, { ended: "not_finished", end_ms: 30_000 }),
];

const prepare = (rows: Cast[] | null) => {
  const source = makeSource([1, 2], {});
  return followed.prepare({
    ...source,
    followed: rows && ({ player_id: 1, casts: rows, unplaced_units: [], pull_key: "k", truncated: false } as PlayerCastsData),
  });
};
const at = { 1: { x: 100, y: 100 }, 2: { x: 300, y: 300 } };
const draw = (ms: number, rows: Cast[] = casts) => drawAt(prepare(rows), ms, at);
/** Whether a row of the box says exactly this; rows are given a widest width, which `texts` keeps. */
const listed = (calls: string[], words: string) => calls.some((c) => c.startsWith(`fillText(${words},`));
const has = (calls: string[], start: string) => calls.filter((c) => c.startsWith(start));

describe("the followed player", () => {
  it("draws nothing with nobody followed", () => {
    expect(prepare(null)).toBeNull();
  });

  it("fills a bar over the cast's own length, with the spell's name", () => {
    const d = draw(2000);
    expect(d.texts).toContain("Spell 1");
    expect(has(d.calls, "fillRect(").some((c) => c.endsWith(",40,6)"))).toBe(true); // half of 80
    expect(draw(3000).texts).not.toContain("Spell 1,"); // over
  });

  it("dashes the line to the target while a cast that finishes is cast, and draws it solid at the finish", () => {
    const early = draw(2000);
    expect(early.calls).toContain("lineTo(300,300)");
    expect(early.calls).toContain("setLineDash(6,5)");
    expect(early.texts.join()).not.toContain("P2");
    const done = draw(3100);
    expect(done.calls).toContain("lineTo(300,300)");
    expect(done.calls).not.toContain("setLineDash(6,5)");
    expect(listed(done.calls, "Spell 1, P2")).toBe(true);
    expect(draw(3000 + TARGET_MS).calls).not.toContain("lineTo(300,300)");
    expect(draw(999).calls).not.toContain("lineTo(300,300)");
  });

  it("draws no line for a cast that didn't finish", () => {
    const rows = [cast(6000, 3, { ended: "not_finished", end_ms: 7000, target: to(2) })];
    for (const ms of [6500, 7100]) expect(draw(ms, rows).calls).not.toContain("lineTo(300,300)");
  });

  it("dashes the bar of a cast with no ending, for a short while only", () => {
    const d = draw(6500);
    expect(d.texts).toContain("Spell 3, up 0.5 s");
    expect(d.calls).toContain("setLineDash(4,3)");
    expect(draw(6000 + UNFINISHED_MS).texts.join()).not.toContain("up ");
  });

  it("lists it, struck through, only once the log has how it went", () => {
    expect(listed(draw(29_000).calls, "Spell 3")).toBe(false);
    const d = draw(30_000);
    expect(listed(d.calls, "Spell 3")).toBe(true);
    expect(has(d.calls, "fillRect(").some((c) => c.endsWith(",1.5)"))).toBe(true);
  });

  it("has no bar for a dead player or one the floor doesn't show", () => {
    expect(drawAt(prepare(casts), 2000, { 1: { ...at[1], dead: true } }).texts).not.toContain("Spell 1");
    expect(drawAt(prepare(casts), 2000, {}).texts).not.toContain("Spell 1");
  });

  it("keeps the last five, newest first, counting one spell over and over once", () => {
    const rows = [1, 2, 3, 4, 5, 6, 6, 6].map((id, i) => ({ t: i * 10, words: `S${id}`, struck: false }));
    const out = recentRows(rows, 1000).map((r) => r.words);
    expect(out).toEqual(["3× S6", "S5", "S4", "S3", "S2"]);
    expect(out).toHaveLength(RECENT);
    expect(recentRows(rows, -1)).toEqual([]);
  });
});
