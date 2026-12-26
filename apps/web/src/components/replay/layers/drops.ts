// apps/web/src/components/replay/layers/drops.ts
//
// Where each debuff that leaves something behind ended; never how big it is.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const drops = defineLayer({ id: "drops", sections: ["drops"], prepare: () => null, draw: {} });
