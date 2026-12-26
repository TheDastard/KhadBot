// apps/web/src/components/replay/layers/bursts.ts
//
// Raid bursts: a pulse where each came from.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const bursts = defineLayer({ id: "bursts", sections: ["bursts"], prepare: () => null, draw: {} });
