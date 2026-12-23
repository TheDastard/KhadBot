// apps/web/src/components/timeline/healer-lanes.ts
//
// The Healer cooldowns channel's lanes: every raid defensive cast by a player known to be a healer (the payload's
// `caster_role`), one lane per healer and spell. `splitHealers` moves those casts out of the Raid defensives lane, which
// keeps every other one: casts by tanks and damage dealers, and by players whose role isn't known. One test decides
// (`isHealerCast`), so each raid cast is in exactly one of the two channels. The chart splits its model only while the
// channel is on; without it Raid defensives draws everyone's.

import {
  fitLabels,
  packLane,
  type CooldownMark,
  type HealerLane,
  type Marker,
  type TimelineModel,
} from "./markers";

/** Whether a cast is a raid defensive by a player known to be a healer. */
export function isHealerCast(c: Pick<CooldownMark, "group" | "casterRole">): boolean {
  return (c.group === "raid" || c.group === "healer") && c.casterRole === "healer";
}

/** The model with healers' raid casts in lanes of their own, laid out for a track zoomed `zoom` times, on copies. */
export function splitHealers(model: TimelineModel, durationMs: number, zoom = 1): TimelineModel {
  const raid = model.lanes["raid-defensives"].marks;
  if (!raid.some(isHealerCast)) return model;
  const lanes = new Map<string, HealerLane>();
  const others: CooldownMark[] = [];
  for (const m of raid) {
    if (!isHealerCast(m)) {
      others.push({ ...m });
      continue;
    }
    const key = `${m.caster}\n${m.spellId}`;
    const lane = lanes.get(key) ?? { key, caster: m.caster, spell: m.spell, marks: [] };
    lane.marks.push({ ...m, group: "healer" });
    lanes.set(key, lane);
  }
  // By name, a healer's lanes in the order they first cast them (the casts are in time order).
  const healers = [...lanes.values()].sort((a, b) => a.caster.localeCompare(b.caster));
  healers.forEach((lane, row) => {
    for (const m of lane.marks) m.row = row;
    fitLabels(lane.marks, durationMs, zoom);
  });
  const rest = packLane(others, durationMs, zoom);
  const copies = new Map<string, CooldownMark>([...others, ...healers.flatMap((l) => l.marks)].map((m) => [m.id, m]));
  return {
    ...model,
    ordered: model.ordered.map((m): Marker => copies.get(m.id) ?? m),
    cooldowns: model.cooldowns.map((m) => copies.get(m.id) ?? m),
    lanes: { ...model.lanes, "raid-defensives": rest },
    healers,
  };
}
