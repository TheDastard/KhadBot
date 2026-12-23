import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { isHealerCast, splitHealers } from "./healer-lanes";
import { buildTimeline, castsForWindow, channelOf, visibleMarkers, zoomModel, type TimelineModel } from "./markers";
import type { PullTimelineData } from "./queries";

const REPO = path.resolve(import.meta.dirname, "../../../../..");
const NIGHT = path.join(REPO, "tests/fixtures/encounter/example_night");
const REGISTRIES = path.join(REPO, "config/registries");

type Cast = PullTimelineData["cooldowns"][number];

const cast = (over: Partial<Cast> & Pick<Cast, "t_ms" | "spell_id" | "caster">): Cast => ({
  spell: `Spell ${over.spell_id}`,
  category: "defensive",
  target: "raid",
  role: null,
  end_ms: null,
  recipient: null,
  ref: `ev:T:1:cd:${over.spell_id}:${over.t_ms}`,
  ...over,
});

const timeline = (cooldowns: Cast[], duration_ms = 100_000): PullTimelineData => ({
  pull_key: "T:1",
  ref: "ev:T:1:pull",
  duration_ms,
  cutoff_ms: null,
  phases: [],
  deaths: [],
  mechanics: [],
  cooldowns,
  windows: [],
  burns: [],
  failures: [],
  dispels: [],
  damage_taken_per_s: [],
  healing_per_s: [],
});

/** The refs each of the two channels holds, the raid lane's hidden casts included. */
function rowsOf(model: TimelineModel) {
  return {
    healers: model.healers.flatMap((l) => l.marks.map((m) => m.ref)),
    others: model.lanes["raid-defensives"].marks.map((m) => m.ref),
  };
}

/** Every raid cast is in one of the two rows, once, and each marker says it is in the channel that draws it. */
function expectNothingLost(data: PullTimelineData, zoom = 1) {
  const model = splitHealers(zoomModel(buildTimeline(data), data.duration_ms, zoom), data.duration_ms, zoom);
  const { healers, others } = rowsOf(model);
  const raid = data.cooldowns.filter((c) => c.category === "defensive" && c.target === "raid").map((c) => c.ref);
  expect([...healers, ...others].sort()).toEqual([...raid].sort());
  for (const m of model.ordered) {
    if (healers.includes(m.ref)) expect(channelOf(m)).toBe("healer-cooldowns");
    if (others.includes(m.ref)) expect(channelOf(m)).toBe("raid-defensives");
  }
  expect(model.ordered).toHaveLength(data.cooldowns.length);
  return { model, healers, others };
}

describe("splitHealers", () => {
  const data = timeline([
    cast({ t_ms: 1_000, spell_id: 1, caster: "Zed", caster_role: "healer", end_ms: 9_000 }),
    cast({ t_ms: 2_000, spell_id: 2, caster: "War", caster_role: "damage" }),
    cast({ t_ms: 3_000, spell_id: 3, caster: "Zed", caster_role: "healer" }),
    cast({ t_ms: 4_000, spell_id: 4, caster: "Eve", caster_role: null }),
    cast({ t_ms: 5_000, spell_id: 5, caster: "Amy", caster_role: "healer" }),
    cast({ t_ms: 6_000, spell_id: 6, caster: "Amy", caster_role: "healer", target: "external", recipient: "War" }),
    cast({ t_ms: 60_000, spell_id: 1, caster: "Zed", caster_role: "healer" }),
    cast({ t_ms: 7_000, spell_id: 7, caster: "Tank", caster_role: "tank" }),
  ]);

  it("gives each healer and spell a lane, by name, and leaves every other raid cast", () => {
    const { model } = expectNothingLost(data);
    expect(model.healers.map((l) => [l.caster, l.spell, l.marks.map((m) => [m.tMs, m.row])])).toEqual([
      ["Amy", "Spell 5", [[5_000, 0]]],
      ["Zed", "Spell 1", [[1_000, 1], [60_000, 1]]],
      ["Zed", "Spell 3", [[3_000, 2]]],
    ]);
    expect(model.lanes["raid-defensives"].marks.map((m) => m.caster)).toEqual(["War", "Eve", "Tank"]);
    expect(model.lanes.externals.marks.map((m) => m.caster)).toEqual(["Amy"]);
  });

  it("never changes the model given, and returns it when no healer is known", () => {
    const model = buildTimeline(data);
    const before = JSON.stringify(model.ordered);
    splitHealers(model, 100_000);
    expect(JSON.stringify(model.ordered)).toBe(before);
    const unknown = buildTimeline(timeline(data.cooldowns.map((c) => ({ ...c, caster_role: null }))));
    expect(splitHealers(unknown, 100_000)).toBe(unknown);
  });

  it("draws every lane, however many, where the raid lane would hide casts past its rows", () => {
    const crowd = timeline(Array.from({ length: 9 }, (_, i) => cast({ t_ms: 10_000 + i, spell_id: 10 + i, caster: `H${i}`, caster_role: "healer" })));
    expect(buildTimeline(crowd).lanes["raid-defensives"].hidden).toBe(5);
    const { model } = expectNothingLost(crowd);
    const view = { channels: ["healer-cooldowns", "raid-defensives"] as const, offensiveByCaster: false, personalPlayers: [] };
    expect(visibleMarkers(model, view)).toHaveLength(9);
  });

  it("keeps a damage window linked to the healer's cast covering it", () => {
    const covered = timeline([cast({ t_ms: 1_000, spell_id: 1, caster: "Zed", caster_role: "healer" })]);
    covered.windows = [
      { t_ms: 5_000, end_ms: 5_000, window_id: "w", name: "W", occurrence: 1, covered: true, defensive_cooldowns_active: [1], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: "ev:T:1:win:w:1" },
    ];
    const model = splitHealers(buildTimeline(covered), 100_000);
    expect(castsForWindow(model, model.windows[0]!).map((c) => c.id)).toEqual(["ev:T:1:cd:1:1000"]);
  });

  it("loses nothing whatever the roles", () => {
    const roles = ["healer", "tank", "damage", null] as const;
    for (let seed = 0; seed < 60; seed++) {
      const casts = Array.from({ length: 12 }, (_, i) =>
        cast({
          t_ms: ((seed * 7919 + i * 4801) % 97) * 1_000,
          spell_id: 1 + ((seed + i * i) % 5),
          caster: `P${(seed * i) % 6}`,
          caster_role: roles[(seed + i * 3) % 4],
          ref: `ev:T:1:cd:${i}:1`,
        }),
      );
      expectNothingLost(timeline(casts), 1 + (seed % 3) * 4);
    }
  });
});

describe("on the example night", () => {
  // The registries' entries as text blocks: the web has no YAML reader, and these files keep one field a line.
  const blocks = (file: string) => readFileSync(path.join(REGISTRIES, file), "utf8").split(/^\s*- spell_id: /m).slice(1);
  const target = new Map(blocks("defensive_cooldowns.yaml").map((b) => [parseInt(b), /target: (\w+)/.exec(b)![1]!]));
  const healerSpecs = new Set(
    [...readFileSync(path.join(REGISTRIES, "spec_roles.yaml"), "utf8").matchAll(/^(\d+): .*role: healer/gm)].map((m) => +m[1]!),
  );
  // What the API does for a pull with no stored builds (api/caster_roles.py).
  const healerOnly = new Set(
    blocks("cooldown_specs.yaml")
      .map((b) => ({ spell: parseInt(b), specs: [...b.matchAll(/^\s+- (\d+)/gm)].map((m) => +m[1]!) }))
      .filter(({ specs }) => specs.length > 0 && specs.every((s) => healerSpecs.has(s)))
      .map(({ spell }) => spell),
  );
  type Night = {
    pull: { duration_ms: number };
    players: { name: string; role: string }[];
    records: { cooldowns: { ref: string; spell_id: number; spell_name: string; category: Cast["category"]; caster: string; t_ms: number }[] };
  };
  const files = readdirSync(NIGHT).filter((f) => f.endsWith(".json"));

  it("has 17 pulls, and healers in them", () => {
    expect(files).toHaveLength(17);
    expect(healerOnly.size).toBeGreaterThan(10);
  });

  it.each(files)("both rows add up to every raid cast on pull %s", (file) => {
    const night = JSON.parse(readFileSync(path.join(NIGHT, file), "utf8")) as Night;
    const shown = new Set(night.records.cooldowns.filter((c) => healerOnly.has(c.spell_id)).map((c) => c.caster));
    const data = timeline(
      night.records.cooldowns
        .filter((c) => c.category === "defensive")
        .map((c) => ({
          ...cast({ t_ms: c.t_ms, spell_id: c.spell_id, caster: c.caster, caster_role: shown.has(c.caster) ? "healer" : null }),
          spell: c.spell_name,
          ref: c.ref,
          target: target.get(c.spell_id) as Cast["target"],
        })),
      night.pull.duration_ms,
    );
    const { model } = expectNothingLost(data);
    expect(model.cooldowns.filter(isHealerCast).length).toBe(model.healers.reduce((n, l) => n + l.marks.length, 0));
    // The copy's own answer, from who did a tenth of the healing: nobody it calls a tank or a damage dealer has a lane.
    // Mainmoon swapped to Mistweaver for pulls 7 to 21 and stayed just under that tenth; their Life Cocoon and Chi-Ji
    // casts say what they were.
    const role = new Map(night.players.map((p) => [p.name, p.role]));
    for (const lane of model.healers.filter((l) => l.caster !== "Mainmoon")) {
      expect([lane.caster, role.get(lane.caster)]).toEqual([lane.caster, "healer"]);
    }
  });
});
