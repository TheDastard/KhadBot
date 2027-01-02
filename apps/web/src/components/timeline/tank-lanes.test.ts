import { describe, expect, it } from "vitest";

import { channelHeight } from "./rows/channel-layout";
import { timelineModel } from "./marker-build";
import { visibleMarkers } from "./marker-links";
import type { PullTimelineData } from "./queries";
import { sliceView } from "./slice/slice-layout";
import { buildTankRows, H_TANK_ROW, tankHeight, withTankExtras, type TankExtras } from "./tank-lanes";

const hold = (player: string, start_ms: number, end_ms: number, swings: number, npc_id = 9, npc = "Boss") => ({
  npc_id, npc_instance: 1, npc, player_id: player.length, player, start_ms, end_ms, start: "taunt" as const, swings,
  ref: `ev:A:1:event:${start_ms}`,
});
const taunt = (player: string, t_ms: number) => ({
  t_ms, npc_id: 9, npc_instance: 1, npc: "Boss", player_id: player.length, player, ref: `ev:A:1:event:${t_ms + 1}`,
});
const cast = (caster: string, t_ms: number, target: "personal" | "external" | "raid", recipient: string | null = null) => ({
  t_ms, spell_id: 5, spell: "Ward", category: "defensive" as const, caster, ref: `ev:A:1:cd:5:${t_ms}`, target,
  role: null, end_ms: t_ms + 8_000, recipient, reached: null, caster_role: null,
});

const data: PullTimelineData = {
  pull_key: "A:1", ref: "ev:A:1:pull", duration_ms: 100_000, cutoff_ms: null, phases: [], deaths: [], mechanics: [],
  cooldowns: [cast("Ann", 10_000, "personal"), cast("Healer", 20_000, "external", "Bo"), cast("Healer", 30_000, "raid"), cast("Cy", 40_000, "personal")],
  windows: [], burns: [], failures: [], dispels: [], damage_taken_per_s: [], healing_per_s: [],
  tank_holds: [hold("Ann", 0, 30_000, 20), hold("Bo", 30_000, 60_000, 12), hold("Ann", 60_000, 100_000, 15), hold("Ann", 5_000, 9_000, 1, 8, "Add")],
  taunts: [taunt("Bo", 30_000), taunt("Ann", 60_000)],
};

const extras: TankExtras = {
  hits: [
    { ref: "ev:A:1:event:7", tMs: 25_000, mechanicId: "bite", name: "Bite", player: "Ann", stacks: 1, past: false, up: ["Ward"] },
    { ref: "ev:A:1:event:8", tMs: 70_000, mechanicId: "bite", name: "Bite", player: "Ann", stacks: 2, past: true, up: [] },
  ],
  holders: ["Ann", "Bo"],
};

describe("the Tanks row", () => {
  it("has a band per boss, the one swinging most first, with its taunts under it", () => {
    const rows = buildTankRows(data);
    expect(rows.map((r) => r.npc)).toEqual(["Boss", "Add"]);
    expect(rows[0]!.holds.map((h) => [h.player, h.tMs, h.endMs, h.tone])).toEqual([
      ["Ann", 0, 30_000, 0],
      ["Bo", 30_000, 60_000, 1],
      ["Ann", 60_000, 100_000, 0],
    ]);
    expect(rows[0]!.taunts.map((t) => [t.player, t.tMs, t.tone])).toEqual([["Bo", 30_000, 1], ["Ann", 60_000, 0]]);
    expect(rows[0]!.holds[0]!.label).toBe("Ann held Boss, 0:00.0 to 0:30.0, 20 swings");
  });

  it("in a slice that asks, draws the swap hits and each holder's personals and externals, every one reachable by key", () => {
    const base = timelineModel(data);
    const model = withTankExtras(base, extras);
    expect(model.tankHits.map((r) => [r.name, r.marks.map((m) => m.past)])).toEqual([["Bite", [false, true]]]);
    expect(model.tankDefensives.map((r) => [r.player, r.marks.map((m) => m.tMs)])).toEqual([["Ann", [10_000]], ["Bo", [20_000]]]);
    const keys = visibleMarkers(model, { channels: ["tanks"], offensiveByCaster: false, personalPlayers: [] });
    expect(keys.map((m) => m.lane)).toEqual(["hold", "hold", "cooldown", "cooldown", "hit", "hold", "hold", "hit"]);
    expect(tankHeight(model) - tankHeight(base)).toBe(3 * H_TANK_ROW);
    expect(channelHeight("tanks", model, { offensiveByCaster: false })).toBe(tankHeight(model));
  });

  it("is the slice's only row when the page asks for it, and isn't drawn without Threat data", () => {
    const view = sliceView(timelineModel(data), data.duration_ms, ["tanks"], undefined, undefined, false, extras);
    expect(view.layout.rows.map((r) => r.id)).toEqual(["tanks"]);
    expect(view.model.tankDefensives).toHaveLength(2);
    const bare = sliceView(timelineModel({ ...data, tank_holds: [], taunts: [] }), data.duration_ms, ["tanks"]);
    expect(bare.layout.rows).toEqual([]);
  });
});
