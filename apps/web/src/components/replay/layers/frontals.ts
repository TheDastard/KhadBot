// apps/web/src/components/replay/layers/frontals.ts
//
// Frontals: where each one aims, dashed while it still follows its target and solid once settled (aim.ts), and a cone
// where its size is sourced.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const frontals = defineLayer({ id: "frontals", sections: ["aims"], prepare: () => null, draw: {} });
