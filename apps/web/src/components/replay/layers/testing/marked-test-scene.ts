// apps/web/src/components/replay/layers/testing/marked-test-scene.ts
//
// For the tests of the marked and dispels layers: authored debuffs, who had them, and the dispels, on the units of
// utility-test-frame.ts. One yard is one css pixel.

import type { LayerSource, SceneData } from "../layer";
import { source, walker } from "./utility-test-frame";

type Debuff = SceneData["mechanics"]["debuffs"][string];
type Interval = LayerSource["positions"]["debuffs"][number]["intervals"][number];
type Dispel = SceneData["dispels"][number];

export const DURATION_MS = 60_000;

export function debuff(o: Partial<Debuff> = {}): Debuff {
  return {
    mechanic_id: "waves", name: "Waves", dispellable: false, lasts_ms: 6000, no_fixed_length: false,
    then: { effect: "wave", when: ["expiry"], label: "Waves", mark: null }, radius: null, stack_limit: null,
    tank_stacks: null, ...o,
  }; // prettier-ignore
}

/** A debuff on a player, with what the API says of its end. */
export function on(
  ability: number,
  start: number,
  end: number,
  outcome: Interval["outcome"] = "unknown",
  reapplied: number | null = null,
): Interval {
  return {
    ability_id: ability, mechanic_id: "waves", start_ms: start, end_ms: end, stacks: [{ t_ms: start, n: 1 }],
    reapplied_ms: reapplied, outcome,
  }; // prettier-ignore
}

/** One dispel, with how long each aura had been on; null when the log doesn't show it. */
export function dispel(t: number, auras: Array<[player: number, aura: number, on?: number]>, by: number | null = 9): Dispel {
  return {
    event_ref: `ev:${t}`, t_ms: t, ability_id: 77, by,
    removed: auras.map(([player_id, aura_id, on_ms = null]) => ({
      event_ref: `ev:${t}:${player_id}`, player_id, aura_id, mechanic_id: null, on_ms,
    })),
  }; // prettier-ignore
}

interface Made {
  debuffs: Record<string, Debuff>;
  /** Each player's intervals by actor ID. */
  held: Record<number, Interval[]>;
  dispels?: Dispel[];
  scene?: Partial<SceneData>;
  deaths?: Record<number, number[]>;
}

/** Players 1 to 8 stand 100 apart along x; 9, a dispeller, at 900. */
export function made({ debuffs, held, dispels = [], scene = {}, deaths = {} }: Made): LayerSource {
  const units = [1, 2, 3, 4, 5, 6, 7, 8, 9].map((id) => ({
    ...walker(String(id), "player", Array.from({ length: 300 }, () => [id * 100, 0] as const)),
    deaths: deaths[id] ?? [],
  }));
  const from = source({ mechanics: { debuffs, soaks: {}, frontals: {}, enemy_buffs: {} }, merges: [], dispels, ...scene }, units);
  return {
    ...from,
    positions: { debuffs: Object.entries(held).map(([id, intervals]) => ({ actor_id: Number(id), intervals })) } as LayerSource["positions"],
    timeline: { duration_ms: DURATION_MS } as LayerSource["timeline"],
  };
}
