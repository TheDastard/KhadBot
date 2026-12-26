// apps/web/src/components/replay/layers/control.ts
//
// Crowd control on players and enemies, for as long as it holds.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const control = defineLayer({ id: "control", sections: ["control", "enemy_control"], prepare: () => null, draw: {} });
