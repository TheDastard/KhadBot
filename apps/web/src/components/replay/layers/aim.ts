// apps/web/src/components/replay/layers/aim.ts
//
// What a frontal's aim shows at a moment, from the scene's `aims` (docs/encounter/replay-aims.md).

import type { SceneData } from "./layer";

export type SceneAim = SceneData["aims"][number];

/**
 * `settled`: the direction it went off in (draw it solid), in radians, pointing along (cos, sin) in the positions'
 * (x, y). `preview`: the player it follows until then (draw it dashed), wherever they are at that moment.
 */
export type ShownAim = { kind: "settled"; heading: number } | { kind: "preview"; playerId: number };

/** Null while the log doesn't say yet: a frontal read from its caster's facing shows nothing until it is settled. */
export function aimAt(aim: SceneAim, ms: number): ShownAim | null {
  if (ms >= aim.settled_from_ms) return { kind: "settled", heading: aim.settled_heading };
  if (aim.preview_from_ms === null || aim.player_id === null || ms < aim.preview_from_ms) return null;
  return { kind: "preview", playerId: aim.player_id };
}
