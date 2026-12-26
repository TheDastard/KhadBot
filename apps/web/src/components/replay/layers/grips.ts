// apps/web/src/components/replay/layers/grips.ts
//
// Grips: from where a unit was pulled to where it landed.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const grips = defineLayer({ id: "grips", sections: ["grips"], prepare: () => null, draw: {} });
