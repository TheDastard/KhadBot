// apps/web/src/components/replay/layers/lethal.ts
//
// Stacks close to a limit, worded by what reaching it does (wording.ts, `nextStack`): it kills, or it bursts.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const lethal = defineLayer({ id: "lethal", sections: ["lethal"], prepare: () => null, draw: {} });
