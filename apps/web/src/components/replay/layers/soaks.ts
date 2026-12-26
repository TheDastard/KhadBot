// apps/web/src/components/replay/layers/soaks.ts
//
// Soaks: who took each, and what was missed.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const soaks = defineLayer({ id: "soaks", sections: ["soaks", "vulnerable"], prepare: () => null, draw: {} });
