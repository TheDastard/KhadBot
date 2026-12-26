// apps/web/src/components/replay/layers/dispels.ts
//
// Dispels: who removed what from whom.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const dispels = defineLayer({ id: "dispels", sections: ["dispels"], prepare: () => null, draw: {} });
