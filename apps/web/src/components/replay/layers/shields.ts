// apps/web/src/components/replay/layers/shields.ts
//
// Shields and enrages on enemies, for as long as they hold.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const shields = defineLayer({ id: "shields", sections: ["shields"], prepare: () => null, draw: {} });
