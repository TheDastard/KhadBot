import { describe, expect, it } from "vitest";

import { captionFor, type CaptionPart } from "./caption";
import type { PullTimelineData } from "./moments/marks";
import { buildRefIndex, eventSelection, resolveSelection, type EventRecord } from "./selection";

const place = { x: 0, y: 0, uimap_id: 1 };
const timeline = {
  mechanics: [
    {
      ref: "m", mechanic_id: "waves", name: "Caustic Waves", cluster: 1, t_ms: 1000, end_ms: 2000, hits: 14, failures: 2,
      failed_players: ["Ann", "Bob"], place, blame_state: null,
      failed_hits: [{ event_ref: "h", t_ms: 1000, target: "Ann", player: "Bob", place, blamed_place: place, distance_yd: 3.25 }],
    },
    { ref: "m", mechanic_id: "waves", name: "Caustic Waves", cluster: 2, t_ms: 9000, end_ms: 9000, hits: 1, failures: 0, failed_players: [], failed_hits: [], place, blame_state: null },
    { ref: "m", mechanic_id: "waves", name: "Caustic Waves", cluster: 3, t_ms: 19000, end_ms: 9000, hits: 9, failures: 9, failed_players: ["A", "B", "C", "D", "E"], failed_hits: [], place, blame_state: null },
  ],
  failures: [
    { ref: "f", failure: 1, mechanic_id: "Totem", event_ref: "x", t_ms: 100, player: "Ann", target: null, place: null },
    { ref: "f", failure: 2, mechanic_id: "Totem", event_ref: "y", t_ms: 5000, player: null, target: "Bob", place },
  ],
  deaths: [{ ref: "d", t_ms: 5300, name: "Ann", place }],
  dispels: [{ event_ref: "s", t_ms: 1, aura: "Froth", aura_id: 1, spell: "Cleanse", spell_id: 2, player: "Ann", dispeller: "Bob", applied_ms: 0 }],
  cooldowns: [
    { ref: "c", t_ms: 10, end_ms: 19_410, spell: "Divine Hymn", spell_id: 1, caster: "Bob", recipient: null, category: "defensive", target: "raid", role: null },
    { ref: "e", t_ms: 10, end_ms: null, spell: "Pain Suppression", spell_id: 1, caster: "Bob", recipient: "Ann", category: "defensive", target: "external", role: null },
  ],
  windows: [{ ref: "w", t_ms: 50, end_ms: 60, window_id: "i", name: "Imbibe", occurrence: 2, covered: false }],
  burns: [{ ref: "b", start_ms: 0, end_ms: 20_000, burn_id: "h", name: "Heart", occurrence: 1 }],
} as unknown as PullTimelineData;

const index = buildRefIndex(timeline);
const words = (parts: CaptionPart[]) => parts.map((p) => (typeof p === "string" ? p : `[${p.player}]`)).join("");
const line = (ref: string, c: number | null = null, f: number | null = null, tMs?: number) => {
  const s = resolveSelection(index, ref, c, null, f)!;
  return words(captionFor(tMs ?? s.tMs, s, timeline));
};

describe("captionFor", () => {
  it.each([
    ["d", null, null, "[Ann] dies."],
    ["m", 1, null, "Caustic Waves: 14 hits. Failed by [Ann] and [Bob]."],
    ["m", 2, null, "Caustic Waves: 1 hit."],
    ["m", 3, null, "Caustic Waves: 9 hits. Failed by [A], [B], [C] and 2 more."],
    ["h", null, null, "Caustic Waves hits [Ann], charged to [Bob]. Measured by the rule: 3.3 yd."],
    ["f", null, 1, "Totem: a failure, charged to [Ann]."],
    ["f", null, 2, "Totem: an enemy cast counted as a failure, on [Bob]."],
    ["s", null, null, "[Bob] dispels Froth from [Ann]."],
    ["c", null, null, "[Bob] casts Divine Hymn. It lasted 19.4 s."],
    ["e", null, null, "[Bob] casts Pain Suppression on [Ann]."],
    ["w", null, null, "Imbibe #2 starts, not covered."],
    ["b", null, null, "Heart #1 starts. It lasted 20.0 s."],
  ] as const)("%s at %s, %s: %s", (ref, c, f, expected) => expect(line(ref, c, f)).toBe(expected));

  it("says how far another moment of the record is from it", () => {
    expect(line("d", null, null, 4900)).toBe("0.4 s before: [Ann] dies.");
    expect(line("d", null, null, 6300)).toBe("1.0 s after: [Ann] dies.");
  });

  it("words an event from its record, and a moment without one by its time alone", () => {
    const event = { ref: "z", t_ms: 7, type: "damage", ability: "Bolt", source: "Boss", target: "Ann" } as EventRecord;
    expect(words(captionFor(7, eventSelection(event), timeline, event))).toBe("Bolt (damage): [Boss] to [Ann].");
    expect(words(captionFor(113_100, null, timeline))).toBe("The pull at 1:53.1.");
  });
});
