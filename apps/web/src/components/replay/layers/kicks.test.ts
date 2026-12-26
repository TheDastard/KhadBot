import { describe, expect, it } from "vitest";

import { makeView } from "../floor";
import { overlaps, type Box } from "../labels";

import { npcRef, render, source, words } from "./extras.testing";
import { layerNotes } from "./index";
import { kickNote, kickRowsAt, kicks, prepareKicks } from "./kicks";
import { defineLayer, type SceneData } from "./layer";

type Cast = SceneData["casts"][number];
type Kick = SceneData["kicks"][number];

const cast = (o: Partial<Cast>) =>
  ({ event_ref: "c1", caster: npcRef(9), ability_id: 5, must_kick: true, start_ms: 1000, end_ms: 4000, ended: "finished", length_ms: 3000, kick: null, ...o }) as Cast;
const kick = (o: Partial<Kick>) =>
  ({ event_ref: "k1", t_ms: 2000, caster: npcRef(9), ability_id: 5, outcome: "kicked", player_id: 1, ...o }) as Kick;
const stopped = cast({ event_ref: "c2", start_ms: 1000, end_ms: 2000, ended: "kicked", kick: { t_ms: 2000, player_id: 1, ability_id: 6 } });

const at = (scene: Partial<SceneData>, ms: number) =>
  kickRowsAt(prepareKicks(source(scene))!, ms, 8).map((r) => `${r.name} | ${kickNote(r, ms).text}`);

describe("the kick list", () => {
  it("runs a cast that must be kicked from its start, saying nothing of how it will end", () => {
    const scene = { casts: [stopped], kicks: [kick({})] };
    expect(at(scene, 999)).toEqual([]);
    expect(at(scene, 1500)).toEqual(["Spell 5 | 0.5 s"]);
    expect(at(scene, 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at(scene, 6999)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at(scene, 7000)).toEqual([]);
  });
  it("lists any other cast only from the moment it was kicked, and not at all if it wasn't", () => {
    const other = { casts: [{ ...stopped, must_kick: false }], kicks: [kick({})] };
    expect(at(other, 1500)).toEqual([]);
    expect(at(other, 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(prepareKicks(source({ casts: [cast({ must_kick: false })] }))).toBeNull();
  });
  it("tells a cast that went off from one whose caster died, and drops one with no ending without a word", () => {
    expect(at({ casts: [cast({})] }, 4000)).toEqual(["Spell 5 | Went off"]);
    expect(at({ casts: [cast({ ended: "caster_died", end_ms: 2500 })] }, 2500)).toEqual(["Spell 5 | Caster died"]);
    const open = { casts: [cast({ ended: "not_logged", end_ms: null })] };
    expect(at(open, 5999)).toEqual(["Spell 5 | 5.0 s"]);
    expect(at(open, 6000)).toEqual([]);
  });
  it("shows interrupts with no cast bar, casts that got through without one, and both kickers of one cast", () => {
    expect(at({ kicks: [kick({})] }, 2000)).toEqual(["Spell 5 | Kicked: U1"]);
    expect(at({ kicks: [kick({ outcome: "got_through", player_id: null })] }, 2000)).toEqual(["Spell 5 | Went off"]);
    const two = { casts: [stopped], kicks: [kick({}), kick({ event_ref: "k2", t_ms: 2010, player_id: 2 })] };
    expect(at(two, 2500)).toEqual(["Spell 5 | Kicked: U1, U2"]);
  });
  it("is newest first, numbers the casts of one spell, and keeps only as many as it is asked for", () => {
    const scene = { casts: [cast({}), cast({ event_ref: "c3", start_ms: 1200, end_ms: 4200 })] };
    expect(at(scene, 1500)).toEqual(["Spell 5 2 | 0.3 s", "Spell 5 | 0.5 s"]);
    expect(kickRowsAt(prepareKicks(source(scene))!, 1500, 1).map((r) => r.name)).toEqual(["Spell 5 2"]);
  });
  it("counts only what has happened", () => {
    const scene = { casts: [stopped, cast({ event_ref: "c3", start_ms: 3000, end_ms: 6000 })], kicks: [kick({})] };
    const head = (ms: number) => words(render(kicks, source(scene), ms).calls)[0];
    expect(head(1500)).toBe("Kicks: 0 landed");
    expect(head(2000)).toBe("Kicks: 1 landed");
    expect(render(kicks, source(scene), 6000).calls.join()).toContain("fillText(Kicks: 1 landed, 1 missed,");
  });
  it("never covers a cast bar", () => {
    const bar: Box = { x: 0, y: 30, w: 300, h: 40 };
    const bars = defineLayer({ id: "casts", sections: [], prepare: () => 0, draw: { over: (_, f) => f.solid(bar) } });
    const scene = { casts: [1000, 1100, 1200, 1300].map((start_ms) => cast({ event_ref: `c${start_ms}`, start_ms })) };
    const rects = (calls: string[]) =>
      calls.filter((c) => c.startsWith("fillRect(")).map((c) => c.slice(9, -1).split(",").map(Number)).map(([x, y, w, h]) => ({ x: x!, y: y!, w: w!, h: h! })); // prettier-ignore
    const free = rects(render(kicks, source(scene), 1500).calls);
    expect(free.some((r) => overlaps(r, bar))).toBe(true); // the list would sit there
    const moved = rects(render(kicks, source(scene), 1500, {}, [bars]).calls);
    expect(moved.length).toBe(free.length);
    expect(moved.filter((r) => overlaps(r, bar))).toEqual([]);
  });
  it("rings the kicker as the kick lands, still when motion is reduced", () => {
    const src = source({ kicks: [kick({})] });
    const flash = (ms: number, reducedMotion: boolean) => render(kicks, src, ms, { reducedMotion });
    expect(flash(2900, false).texts).toEqual(["Kick: Spell 5"]);
    expect(flash(2900, false).calls.join()).toContain(",21,"); // grown from 11 px
    expect(flash(2900, true).calls.join()).toContain(",15,");
    expect(flash(3500, false).texts).toEqual([]);
  });
  it("leaves the words to the cast's bar while it shows", () => {
    const src = source({ casts: [stopped], kicks: [kick({}), kick({ event_ref: "k2", player_id: 2 })] });
    const bars = defineLayer({ id: "casts", sections: [], prepare: () => 0, draw: { over: () => undefined } });
    // The bar names the first kicker; the second is named only on the floor.
    expect(render(kicks, src, 2500, {}, [bars]).texts.filter((t) => t.startsWith("Kick: "))).toEqual(["Kick: Spell 5"]);
    expect(render(kicks, src, 2500).texts.filter((t) => t.startsWith("Kick: "))).toEqual(["Kick: Spell 5", "Kick: Spell 5"]);
  });
  it("is one row on a floor as small as the pop-up's", () => {
    const scene = { casts: [1000, 1100, 1200].map((start_ms) => cast({ event_ref: `c${start_ms}`, start_ms })) };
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
