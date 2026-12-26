// apps/web/src/components/replay/layers/followed.ts
//
// The followed player's casts and targets.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const followed = defineLayer({ id: "followed", sections: [], follows: true, prepare: () => null, draw: {} });
