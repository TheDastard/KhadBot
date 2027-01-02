import { describe, expect, it } from "vitest";

import { makeView } from "../floor-geometry";
import { overlaps, type Box } from "../labels";

import { npcRef, render, source, words } from "./testing/extras.testing";
import { layerNotes } from "./index";
import { kickNote, kickRowsAt, kicks, prepareKicks } from "./kicks";
import { defineLayer, type SceneData } from "./layer";

type Row = SceneData["kicks"][number];
type Kicker = Row["kickers"][number];

const kicker = (player_id: number | null, t_ms = 2000, event_ref = `k${player_id}`): Kicker => ({ event_ref, t_ms, player_id, ability_id: 6 });
/** A must-kick cast with a bar, as the scene serves it: from 1000 ms, gone off at 4000 ms. */
const row = (o: Partial<Row> = {}): Row => ({
  event_ref: "c1", caster: npcRef(9), ability_id: 5, must_kick: true, start_ms: 1000, end_ms: 4000, length_ms: 3000,
  outcome: "went_off", kickers: [], ...o,
}); // prettier-ignore
const stopped = row({ event_ref: "c2", end_ms: 2000, outcome: "kicked", kickers: [kicker(1)] });
/** A channel or an instant: a row with no bar, at the moment of its kick. */
const barless = (o: Partial<Row> = {}) =>
  row({ event_ref: "k1", start_ms: 2000, end_ms: 2000, length_ms: null, must_kick: false, outcome: "kicked", kickers: [kicker(1)], ...o });
/** The casts layer's own row of `stopped`, whose bar names player 1. */
const barCasts = [{ event_ref: "c2", kick: { t_ms: 2000, player_id: 1, ability_id: 6 } }] as SceneData["casts"];

const at = (kickRows: Row[], ms: number) =>
  kickRowsAt(prepareKicks(source({ kicks: kickRows }))!, ms, 8).map((r) => `${r.name} | ${kickNote(r, ms).text}`);
const head = (kickRows: Row[], ms: number) => words(render(kicks, source({ kicks: kickRows }), ms).calls).join(" ");

describe("the kick list", () => {
  it("runs a cast that must be kicked from its start, saying nothing of how it will end", () => {
    expect(at([stopped], 999)).toEqual([]);
    expect(at([stopped], 1500)).toEqual(["Spell 5 | 0.5 s"]);
    expect(at([stopped], 1999)).toEqual(["Spell 5 | 1.0 s"]);
    expect(at([stopped], 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at([stopped], 6999)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at([stopped], 7000)).toEqual([]);
  });
  it("lists any other cast only from the moment it was kicked", () => {
    const other = row({ ...stopped, must_kick: false });
    expect(at([other], 1999)).toEqual([]);
    expect(at([other], 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at([barless()], 1999)).toEqual([]);
    expect(at([barless()], 2000)).toEqual(["Spell 5 | Kicked: U1"]);
  });
  it("tells a cast that went off from one whose caster died, and drops one with no ending without a word", () => {
    expect(at([row()], 4000)).toEqual(["Spell 5 | Went off"]);
    expect(at([row({ outcome: "caster_died", end_ms: 2500 })], 2500)).toEqual(["Spell 5 | Caster died"]);
    const open = row({ outcome: "open", end_ms: null });
    expect(at([open], 5999)).toEqual(["Spell 5 | 5.0 s"]);
    expect(at([open], 6000)).toEqual([]);
    const limited = row({ outcome: "open", end_ms: 3000 });
    expect(at([limited], 2999)).toEqual(["Spell 5 | 2.0 s"]);
    expect(at([limited], 3000)).toEqual([]);
    expect(prepareKicks(source({ kicks: [open, limited] }))!.missed).toEqual([]);
  });
  it("names each kicker from their own interrupt, never before", () => {
    const two = row({ ...stopped, kickers: [kicker(1), kicker(2, 2080)] });
    expect(at([two], 1999)).toEqual(["Spell 5 | 1.0 s"]);
    expect(at([two], 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at([two], 2079)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at([two], 2080)).toEqual(["Spell 5 | Kicked: U1, U2"]);
    expect(head([two], 1999)).toContain("Kicks: 0 landed");
    expect(head([two], 2079)).toContain("Kicks: 1 landed");
    expect(head([two], 2080)).toContain("Kicks: 2 landed");
    const flashes = (ms: number) => render(kicks, source({ kicks: [two] }), ms).texts.filter((t) => t.startsWith("Kick: "));
    expect([1999, 2000, 2080].map((ms) => flashes(ms).length)).toEqual([0, 1, 2]);
  });
  it("counts an interrupt by nobody it knows, and names no one for it", () => {
    const unknown = barless({ kickers: [kicker(null)] });
    expect(at([unknown], 2000)).toEqual(["Spell 5 | Kicked"]);
    expect(prepareKicks(source({ kicks: [unknown] }))).toMatchObject({ landed: [2000], flashes: [] });
  });
  it("is newest first, numbers the casts of one spell, and keeps only as many as it is asked for", () => {
    const scene = [row(), row({ event_ref: "c3", start_ms: 1200, end_ms: 4200 })];
    expect(at(scene, 1500)).toEqual(["Spell 5 2 | 0.3 s", "Spell 5 | 0.5 s"]);
    expect(kickRowsAt(prepareKicks(source({ kicks: scene }))!, 1500, 1).map((r) => r.name)).toEqual(["Spell 5 2"]);
  });
  it("counts only what has happened", () => {
    const scene = [stopped, row({ event_ref: "c3", start_ms: 3000, end_ms: 6000 })];
    expect(head(scene, 1500)).toContain("Kicks: 0 landed");
    expect(head(scene, 2000)).toContain("Kicks: 1 landed");
    expect(head(scene, 5999)).not.toContain("missed");
    expect(render(kicks, source({ kicks: scene }), 6000).calls.join()).toContain("fillText(Kicks: 1 landed, 1 missed,");
  });
  it("never covers a cast bar", () => {
    const bar: Box = { x: 0, y: 30, w: 300, h: 40 };
    const bars = defineLayer({ id: "casts", sections: [], prepare: () => 0, draw: { over: (_, f) => f.solid(bar) } });
    const scene = { kicks: [1000, 1100, 1200, 1300].map((start_ms) => row({ event_ref: `c${start_ms}`, start_ms })) };
    const rects = (calls: string[]) =>
      calls.filter((c) => c.startsWith("fillRect(")).map((c) => c.slice(9, -1).split(",").map(Number)).map(([x, y, w, h]) => ({ x: x!, y: y!, w: w!, h: h! })); // prettier-ignore
    const free = rects(render(kicks, source(scene), 1500).calls);
    expect(free.some((r) => overlaps(r, bar))).toBe(true); // the list would sit there
    const moved = rects(render(kicks, source(scene), 1500, {}, [bars]).calls);
    expect(moved.length).toBe(free.length);
    expect(moved.filter((r) => overlaps(r, bar))).toEqual([]);
  });
  it("rings the kicker as the kick lands, still when motion is reduced", () => {
    const src = source({ kicks: [barless()] });
    const flash = (ms: number, reducedMotion: boolean) => render(kicks, src, ms, { reducedMotion });
    expect(flash(2900, false).texts).toEqual(["Kick: Spell 5"]);
    expect(flash(2900, false).calls.join()).toContain(",21,"); // grown from 11 px
    expect(flash(2900, true).calls.join()).toContain(",15,");
    expect(flash(3500, false).texts).toEqual([]);
  });
  it("leaves the words to the cast's bar while it shows", () => {
    const src = source({ casts: barCasts, kicks: [row({ ...stopped, kickers: [kicker(1), kicker(2)] })] });
    const bars = defineLayer({ id: "casts", sections: [], prepare: () => 0, draw: { over: () => undefined } });
    // The bar names the first kicker; the second is named only on the floor.
    expect(render(kicks, src, 2500, {}, [bars]).texts.filter((t) => t.startsWith("Kick: "))).toEqual(["Kick: Spell 5"]);
    expect(render(kicks, src, 2500).texts.filter((t) => t.startsWith("Kick: "))).toEqual(["Kick: Spell 5", "Kick: Spell 5"]);
  });
  it("is one row on a floor as small as the pop-up's", () => {
    const scene = { kicks: [1000, 1100, 1200].map((start_ms) => row({ event_ref: `c${start_ms}`, start_ms })) };
    const shown = (width: number) => words(render(kicks, source(scene), 1500, { view: makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, width, 400) }).calls).filter((w) => w.startsWith("Spell 5"));
    expect(shown(446)).toHaveLength(1);
    expect(shown(800).length).toBeGreaterThan(1);
  });
  it("greys its switch out with why when the pull has none", () => {
    expect(layerNotes(source().scene, [kicks])).toEqual({ kicks: "None in this pull" });
    const gap = { gaps: [{ section: "kicks" as const, reason: "not_recorded" as const, partial: false }] };
    expect(layerNotes(source(gap).scene, [kicks])).toEqual({ kicks: "Not recorded for this pull" });
    expect(prepareKicks(source())).toBeNull();
  });
});
