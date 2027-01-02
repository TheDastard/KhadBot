import { describe, expect, it } from "vitest";

import {
  CAST_PAD,
  H_CAST_ROW,
  H_DEATH,
  H_PHASE,
  H_SERIES,
  H_SPAN_ROW,
  H_STRIP,
  H_TICKS,
  NOT_IN_PULL,
  NO_KNOWN_HEALERS,
  SPAN_PAD,
  channelHeight,
  channelNotes,
  channelPresent,
  layoutChannels,
} from "./channel-layout";
import { DEFAULT_ORDER, presetSettings, visibleChannels } from "../channels";
import { splitHealers } from "./healer-lanes";
import { buildTimeline } from "../marker-build";
import { MAX_CAST_ROWS } from "../marker-packing";
import { H_MECH_STRIP, layoutMechanics } from "./mechanics-channel";
import type { PullTimelineData } from "../queries";

const R = "ev:T:1";

function data(): PullTimelineData {
  return {
    pull_key: "T:1",
    ref: `${R}:pull`,
    duration_ms: 100_000,
    cutoff_ms: null,
    phases: [],
    deaths: [{ t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }],
    mechanics: [
      { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 2, failures: 2, failed_players: [], blame_state: null, ref: `${R}:mech:m` },
      { mechanic_id: "n", name: "Other", cluster: 1, t_ms: 40_000, end_ms: 41_000, hits: 1, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:n` },
    ],
    cooldowns: [
      { t_ms: 40_000, spell_id: 1, spell: "Spell", caster: "C", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:1:1` },
      { t_ms: 50_000, spell_id: 2, spell: "Reck", caster: "D", category: "offensive", target: "personal", role: null, end_ms: null, recipient: null, ref: `${R}:cd:2:1` },
    ],
    windows: [
      { t_ms: 50_000, end_ms: 55_000, window_id: "w", name: "Pulse", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:w:1` },
    ],
    burns: [],
    failures: [],
    dispels: [
      { event_ref: `${R}:event:101`, t_ms: 60_000, applied_ms: 58_000, aura_id: 9, aura: "Venom", player: "Aaa", dispeller: "C", spell_id: 3, spell: "Dispel" },
    ],
    damage_taken_per_s: [],
    tank_holds: [], taunts: [], healing_per_s: [],
  };
}

const view = { offensiveByCaster: false };

describe("layoutChannels", () => {
  const model = buildTimeline(data());

  it("draws the rows in the settings' order, under the phases", () => {
    const layout = layoutChannels(["deaths", "mechanics", "damage-windows"], model, view);
    expect(layout.rows.map((r) => [r.id, r.top, r.height])).toEqual([
      ["deaths", H_PHASE, H_DEATH],
      ["mechanics", H_PHASE + H_DEATH, H_MECH_STRIP],
      ["damage-windows", H_PHASE + H_DEATH + H_MECH_STRIP, H_SPAN_ROW + 2 * SPAN_PAD],
    ]);
    const reordered = layoutChannels(["damage-windows", "deaths", "mechanics"], model, view);
    expect(reordered.rows.map((r) => r.id)).toEqual(["damage-windows", "deaths", "mechanics"]);
    expect(reordered.total).toBe(layout.total);
  });

  it("follows the preset's channels", () => {
    const survival = layoutChannels(visibleChannels(presetSettings("survival")), model, view);
    // Survival: damage windows, healer cooldowns, raid defensives, externals, deaths, damage taken vs healing, dispels, mechanics; the
    // pull has no cast known to be a healer's, no externals and no damage taken or healing.
    expect(survival.rows.map((r) => r.id)).toEqual(["damage-windows", "raid-defensives", "deaths", "dispels", "mechanics"]);
  });

  it("leaves out a channel the pull has nothing for, and the locked one", () => {
    const layout = layoutChannels(DEFAULT_ORDER, model, view);
    const ids = layout.rows.map((r) => r.id);
    expect(ids).not.toContain("burn-windows");
    expect(ids).not.toContain("externals");
    expect(ids).not.toContain("taken-vs-healing");
    expect(ids).not.toContain("damage-done");
    expect(channelHeight("burn-windows", model, view)).toBe(0);
    expect(channelHeight("dispels", model, view)).toBe(H_CAST_ROW + 2 * CAST_PAD);
  });

  it("draws damage taken vs healing only when some second has either", () => {
    const zeros = data();
    zeros.damage_taken_per_s = new Array(100).fill(0);
    zeros.healing_per_s = new Array(100).fill(0);
    expect(channelPresent("taken-vs-healing", buildTimeline(zeros))).toBe(false);
    expect(channelNotes(buildTimeline(zeros))["taken-vs-healing"]).toBe(NOT_IN_PULL);
    const some = data();
    some.damage_taken_per_s = [0, 5, 0];
    some.healing_per_s = [0, 0, 0];
    const m = buildTimeline(some);
    expect(channelPresent("taken-vs-healing", m)).toBe(true);
    expect(channelHeight("taken-vs-healing", m, view)).toBe(H_SERIES);
    // No count: the menu shows the channel's own note ("Per second, 5 s average").
    expect(channelNotes(m)["taken-vs-healing"]).toBeUndefined();
  });

  it("grows the dispels channel to the cast cap and no further", () => {
    const crowded = data();
    crowded.dispels = Array.from({ length: 7 }, (_, i) => ({ ...crowded.dispels[0]!, t_ms: 60_000 + i * 10 }));
    const m = buildTimeline(crowded);
    expect(channelHeight("dispels", m, view)).toBe(MAX_CAST_ROWS * H_CAST_ROW + 2 * CAST_PAD);
    expect(m.dispelHidden).toBe(7 - MAX_CAST_ROWS);
  });

  it("sizes the Mechanics channel by its layout: the strip folded, every row open", () => {
    const options = { open: false, sourcesOpen: false, durationMs: 100_000, bins: 120 };
    const folded = layoutMechanics(model, undefined, options);
    expect(channelHeight("mechanics", model, { ...view, mechanics: folded })).toBe(H_MECH_STRIP);
    const open = layoutMechanics(model, undefined, { ...options, open: true });
    expect(open.height).toBeGreaterThan(H_MECH_STRIP);
    expect(channelHeight("mechanics", model, { ...view, mechanics: open })).toBe(open.height);
  });

  it("sizes the offensive channel as a strip or one row per caster, and adds personal rows at the bottom", () => {
    expect(channelHeight("offensives", model, view)).toBe(H_STRIP);
    expect(channelHeight("offensives", model, { offensiveByCaster: true })).toBe(24);
    const layout = layoutChannels(["raid-defensives"], model, view, 2);
    expect(layout.rows[0]!.height).toBe(H_CAST_ROW + 2 * CAST_PAD);
    expect(layout.personal).toBe(H_PHASE + H_CAST_ROW + 2 * CAST_PAD);
    expect(layout.ticks).toBe(layout.personal + 2 * 24);
    expect(layout.total).toBe(layout.ticks + H_TICKS);
  });

  it("grows a cast lane to its cap and no further", () => {
    const crowded = data();
    crowded.cooldowns = Array.from({ length: 8 }, (_, i) => ({
      ...crowded.cooldowns[0]!,
      t_ms: 40_000 + i * 10,
      spell_id: 10 + i,
      ref: `${R}:cd:${10 + i}:1`,
    }));
    const m = buildTimeline(crowded);
    expect(channelHeight("raid-defensives", m, view)).toBe(MAX_CAST_ROWS * H_CAST_ROW + 2 * CAST_PAD);
    expect(m.lanes["raid-defensives"].hidden).toBe(8 - MAX_CAST_ROWS);
  });
});

describe("Healer cooldowns", () => {
  /** The raid cast of `data`, with two of a healer's spells beside it when `others` is set. */
  const healed = (others: boolean) => {
    const d = data();
    const [raid] = d.cooldowns;
    const by = (spell_id: number, t_ms: number) => ({ ...raid!, caster: "Heals", caster_role: "healer" as const, spell_id, t_ms, ref: `${R}:cd:${spell_id}:1` });
    d.cooldowns = [...(others ? d.cooldowns : []), by(5, 41_000), by(6, 42_000)];
    return buildTimeline(d);
  };

  it("has a row per healer and spell, over the raid defensives left", () => {
    const layout = layoutChannels(["healer-cooldowns", "raid-defensives"], splitHealers(healed(true), 100_000), view);
    expect(layout.rows.map((r) => [r.id, r.height])).toEqual([
      ["healer-cooldowns", 2 * H_CAST_ROW + 2 * CAST_PAD],
      ["raid-defensives", H_CAST_ROW + 2 * CAST_PAD],
    ]);
    const alone = layoutChannels(["healer-cooldowns", "raid-defensives"], splitHealers(healed(false), 100_000), view);
    expect(alone.rows.map((r) => r.id)).toEqual(["healer-cooldowns"]);
  });

  it("counts what each of the two channels draws, on and off", () => {
    expect(channelNotes(healed(true))).toMatchObject({ "healer-cooldowns": "2 casts by 1 healer", "raid-defensives": "3 casts" });
    expect(channelNotes(healed(true), true)["raid-defensives"]).toBe("1 cast, not known to be healers'");
    expect(channelNotes(healed(false), true)["raid-defensives"]).toBe("Every cast is a healer's");
    expect(channelNotes(buildTimeline(data()), true)["healer-cooldowns"]).toBe(NO_KNOWN_HEALERS);
    const none = data();
    none.cooldowns = [];
    expect(channelNotes(buildTimeline(none), true)["healer-cooldowns"]).toBe(NOT_IN_PULL);
  });
});

describe("channelNotes", () => {
  it("counts each channel on this pull and says when the pull has none", () => {
    const notes = channelNotes(buildTimeline(data()));
    expect(notes.mechanics).toBe("2 failures · 2 mechanics");
    expect(notes.deaths).toBe("1 death");
    expect(notes.dispels).toBe("1 dispel");
    expect(notes["damage-windows"]).toBe("1 window · 1 missed");
    expect(notes["raid-defensives"]).toBe("1 cast");
    expect(notes.offensives).toBe("1 cast by 1 player");
    expect(notes["burn-windows"]).toBe(NOT_IN_PULL);
    expect(notes.externals).toBe(NOT_IN_PULL);
    expect(notes["taken-vs-healing"]).toBe(NOT_IN_PULL);
    // A locked channel keeps its own note (channels-menu.tsx).
    expect(notes["damage-done"]).toBeUndefined();
  });
});
